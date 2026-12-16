"""Web pendeteksi buzzer.

Jalankan:  uvicorn web.app:app --reload   (dari folder buzzer-detector)
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from buzzer_detector import sources  # noqa: E402
from buzzer_detector.analyzer import analyze  # noqa: E402
from buzzer_detector.config import Settings  # noqa: E402
from buzzer_detector.inputs import parse_account_input  # noqa: E402
from buzzer_detector.modeling import load_bundle  # noqa: E402
from buzzer_detector.sources import demo, upload  # noqa: E402
from buzzer_detector.sources.base import SourceError  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
HTTP_STATUS = {"invalid": 400, "not_found": 404, "private": 403, "unsupported": 422, "not_configured": 503,
               "rate_limited": 429, "auth": 502, "upstream": 502, "internal": 500}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
CACHE_MAX = 500            # jumlah hasil analisis yang disimpan di memori
ANALYZE_TIMEOUT = 90.0     # batas total satu analisis (semua sumber + model), detik
MAX_OUTBOUND = 8           # analisis ke API luar yang boleh berjalan bersamaan
MAX_TRACKED_IPS = 10_000

log = logging.getLogger("buzzer_detector.web")
# httpx mencatat URL lengkap (yang bisa memuat access_token) pada level INFO: jangan tampilkan.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class TTLCache:
    """Cache LRU berbatas dengan masa berlaku."""

    def __init__(self, maxsize: int, ttl: float):
        self.maxsize, self.ttl = maxsize, ttl
        self.data: OrderedDict = OrderedDict()

    def get(self, key):
        item = self.data.get(key)
        if item is None:
            return None
        if time.monotonic() - item[0] >= self.ttl:
            del self.data[key]
            return None
        self.data.move_to_end(key)
        return item[1]

    def set(self, key, value) -> None:
        self.data[key] = (time.monotonic(), value)
        self.data.move_to_end(key)
        while len(self.data) > self.maxsize:
            self.data.popitem(last=False)

    def __len__(self) -> int:
        return len(self.data)


class KeyLocks:
    """Kunci per akun yang dihapus begitu tidak dipakai, agar tidak menumpuk di memori."""

    def __init__(self):
        self.locks: dict = {}

    @asynccontextmanager
    async def hold(self, key):
        entry = self.locks.setdefault(key, [asyncio.Lock(), 0])
        entry[1] += 1
        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1
            if entry[1] == 0:
                self.locks.pop(key, None)


class State:
    settings: Settings
    bundle: dict
    client: httpx.AsyncClient
    cache: TTLCache
    locks: KeyLocks
    hits: dict[str, deque]
    outbound: asyncio.Semaphore


state = State()


def init_state(settings: Settings) -> None:
    state.settings = settings
    state.cache = TTLCache(CACHE_MAX, settings.cache_ttl)
    state.locks = KeyLocks()
    state.hits = {}
    state.outbound = asyncio.Semaphore(MAX_OUTBOUND)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_state(Settings())
    state.bundle = await asyncio.to_thread(load_bundle, state.settings.model_path)
    state.client = httpx.AsyncClient(
        timeout=state.settings.http_timeout, follow_redirects=True,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
        headers={"User-Agent": "buzzer-detector/1.0"})
    yield
    await state.client.aclose()


app = FastAPI(title="Buzzer Detector", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    # Semua aset dari server sendiri; gambar profil/thumbnail dari CDN platform (https).
    "Content-Security-Policy": ("default-src 'self'; img-src 'self' https: data:; style-src 'self'; "
                                "script-src 'self'; connect-src 'self'; object-src 'none'; "
                                "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"),
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:]) or "input"
    return JSONResponse(status_code=400, content={"error": {
        "message": f"Input tidak valid ({field}).", "kind": "invalid", "detail": first.get("msg")}, "attempts": []})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.exception("Kesalahan tak terduga pada %s", request.url.path)
    return JSONResponse(status_code=500, content={"error": {
        "message": "Terjadi kesalahan di server. Coba lagi; jika berulang, laporkan ke pengelola.",
        "kind": "internal", "detail": None}, "attempts": []})


def error_response(e: SourceError, attempts: list | None = None) -> JSONResponse:
    return JSONResponse(status_code=HTTP_STATUS.get(e.kind, 502),
                        content={"error": e.to_dict(), "attempts": attempts or getattr(e, "attempts", [])})


def check_tz(tz: str | None) -> str:
    tz = tz or state.settings.default_timezone
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise SourceError(f"Zona waktu '{tz}' tidak dikenal.", "invalid") from err
    return tz


def rate_limited(request: Request) -> bool:
    """Batasi permintaan analisis per IP (melindungi kuota API berbayar)."""
    limit = state.settings.rate_limit_per_min
    if limit <= 0:
        return False
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    if len(state.hits) > MAX_TRACKED_IPS:  # buang IP yang sudah tidak aktif
        for k in [k for k, q in state.hits.items() if not q or now - q[-1] > 60]:
            del state.hits[k]
    q = state.hits.setdefault(ip, deque())
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


async def _run_analysis(platform: str, handle: str, tz: str) -> dict:
    async with state.outbound:
        data, attempts = await sources.fetch_account(platform, handle, state.settings, state.client)
    try:
        result = await asyncio.to_thread(analyze, data, state.bundle, tz)
    except Exception as e:
        log.exception("Analisis gagal untuk %s/%s", platform, handle)
        err = SourceError("Data akun berhasil diambil tetapi gagal dianalisis.", "internal", type(e).__name__)
        err.attempts = attempts  # type: ignore[attr-defined]
        raise err from e
    result["platform_label"] = sources.PLATFORMS[platform]["label"]
    result["attempts"] = attempts
    return result


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/platforms")
async def platforms():
    solo = state.bundle["solo"]
    return {
        "platforms": sources.platform_status(state.settings),
        "demo_accounts": [{"username": k, "description": v} for k, v in demo.DEMO_ACCOUNTS.items()],
        "default_timezone": state.settings.default_timezone,
        "model": {"data_kind": state.bundle.get("data_kind", "labeled"), "metrics": solo.get("metrics", {})},
    }


@app.get("/api/analyze")
async def analyze_account(request: Request, username: str = Query(..., max_length=300),
                          platform: str = Query("auto"), tz: str | None = None, refresh: bool = False):
    try:
        tz = check_tz(tz)
        try:
            detected, handle = parse_account_input(username)
        except ValueError as e:
            raise SourceError(str(e), "invalid") from e
        if platform == "auto":
            if not detected:
                raise SourceError("Pilih platform, atau tempel link profil lengkap.", "invalid")
            platform = detected
        if platform not in sources.PLATFORMS:
            raise SourceError(f"Platform '{platform}' tidak dikenal.", "invalid")
    except SourceError as e:
        return error_response(e)

    key = (platform, handle.lower(), tz)
    cached = None if refresh else state.cache.get(key)
    if cached is not None:
        return {**cached, "cached": True}
    if platform != "demo" and rate_limited(request):
        return error_response(SourceError("Terlalu banyak permintaan. Tunggu sebentar lalu coba lagi.", "rate_limited"))

    async with state.locks.hold(key):  # permintaan ganda untuk akun yang sama cukup sekali ke API
        cached = None if refresh else state.cache.get(key)
        if cached is not None:
            return {**cached, "cached": True}
        try:
            result = await asyncio.wait_for(_run_analysis(platform, handle, tz), ANALYZE_TIMEOUT)
        except SourceError as e:
            return error_response(e)
        except asyncio.TimeoutError:
            return error_response(SourceError(
                "Sumber data terlalu lama merespons. Coba lagi beberapa saat lagi.", "upstream", "timeout"))
        state.cache.set(key, result)
        return {**result, "cached": False}


@app.post("/api/analyze-upload")
async def analyze_upload(
    file: UploadFile | None = File(None), platform: str = Form("lainnya"), username: str = Form("akun"),
    followers: str = Form(""), following: str = Form(""), created_at: str = Form(""), bio: str = Form(""),
    has_profile_photo: str = Form(""), tz: str | None = Form(None),
):
    try:
        tz = check_tz(tz)
        content = b""
        if file is not None:
            content = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise SourceError("File terlalu besar (maks. 10 MB).", "invalid")
        if not content:
            raise SourceError("Unggah file CSV/JSON berisi daftar posting.", "invalid")
        form = {"followers": followers, "following": following, "created_at": created_at, "bio": bio,
                "has_profile_photo": has_profile_photo}
        data = await asyncio.to_thread(upload.build, platform, username.lstrip("@")[:64], form, content,
                                       file.filename if file else "", tz)
    except SourceError as e:
        return error_response(e)
    try:
        result = await asyncio.to_thread(analyze, data, state.bundle, tz)
    except Exception:
        log.exception("Analisis unggahan gagal")
        return error_response(SourceError("File terbaca tetapi gagal dianalisis. Periksa isi kolomnya.", "invalid"))
    result["platform_label"] = sources.PLATFORMS.get(platform, {}).get("label", platform.title())
    result["attempts"] = [{"source": "File unggahan", "status": "ok", "message": f"{len(data.posts)} posting"}]
    return result
