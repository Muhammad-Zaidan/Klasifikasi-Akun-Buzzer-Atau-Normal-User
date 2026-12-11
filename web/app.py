"""Web pendeteksi buzzer.

Jalankan:  uvicorn web.app:app --reload   (dari folder buzzer-detector)
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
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
               "rate_limited": 429, "auth": 502, "upstream": 502}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class State:
    settings: Settings
    bundle: dict
    client: httpx.AsyncClient
    cache: dict[tuple, tuple[float, dict]] = {}
    locks: dict[tuple, asyncio.Lock] = defaultdict(asyncio.Lock)
    hits: dict[str, deque] = defaultdict(deque)


state = State()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.settings = Settings()
    state.bundle = await asyncio.to_thread(load_bundle, state.settings.model_path)
    state.client = httpx.AsyncClient(timeout=state.settings.http_timeout, follow_redirects=True,
                                     headers={"User-Agent": "buzzer-detector/1.0"})
    yield
    await state.client.aclose()


app = FastAPI(title="Buzzer Detector", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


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
    now, q = time.monotonic(), state.hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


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
    cached = state.cache.get(key)
    if cached and not refresh and time.time() - cached[0] < state.settings.cache_ttl:
        return {**cached[1], "cached": True}
    if platform != "demo" and rate_limited(request):
        return error_response(SourceError("Terlalu banyak permintaan. Tunggu sebentar lalu coba lagi.", "rate_limited"))

    async with state.locks[key]:  # permintaan ganda untuk akun yang sama cukup sekali ke API
        cached = state.cache.get(key)
        if cached and not refresh and time.time() - cached[0] < state.settings.cache_ttl:
            return {**cached[1], "cached": True}
        try:
            data, attempts = await sources.fetch_account(platform, handle, state.settings, state.client)
        except SourceError as e:
            return error_response(e)
        result = await asyncio.to_thread(analyze, data, state.bundle, tz)
        result["platform_label"] = sources.PLATFORMS[platform]["label"]
        result["attempts"] = attempts
        state.cache[key] = (time.time(), result)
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
    result = await asyncio.to_thread(analyze, data, state.bundle, tz)
    result["platform_label"] = sources.PLATFORMS.get(platform, {}).get("label", platform.title())
    result["attempts"] = [{"source": "File unggahan", "status": "ok", "message": f"{len(data.posts)} posting"}]
    return result
