"""Model data bersama untuk semua sumber (platform) dan utilitas HTTP."""

from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx


class SourceError(Exception):
    """Kesalahan yang bisa dijelaskan ke pengguna.

    kind:
      not_configured  sumber belum diberi API key
      not_found       akun tidak ada
      private         akun dikunci / privat
      unsupported     sumber ini tidak bisa membaca akun tersebut (mis. bukan akun bisnis IG)
      auth            API key salah / kedaluwarsa / tidak punya izin
      rate_limited    kuota habis / terlalu banyak permintaan
      upstream        server platform bermasalah / respons tidak dikenali
      invalid         input tidak valid
    """

    def __init__(self, message: str, kind: str = "upstream", detail: str | None = None,
                 status: int | None = None):
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.detail = detail
        self.status = status  # kode HTTP asal, jika ada

    def to_dict(self) -> dict:
        return {"message": self.message, "kind": self.kind, "detail": self.detail}


@dataclass
class Post:
    id: str
    created_at: datetime  # selalu timezone-aware (UTC)
    text: str = ""
    is_repost: bool = False
    likes: float | None = None
    replies: float | None = None
    reposts: float | None = None
    views: float | None = None
    url: str | None = None
    pinned: bool = False


@dataclass
class Profile:
    platform: str
    username: str
    display_name: str = ""
    user_id: str = ""
    created_at: datetime | None = None
    followers: int | None = None
    following: int | None = None
    post_count: int | None = None
    bio: str = ""
    avatar_url: str = ""
    has_profile_photo: bool | None = None
    verified: bool | None = None
    url: str = ""


@dataclass
class Capabilities:
    """Data apa yang benar-benar disediakan sumber. Data yang tidak tersedia
    dianggap "tidak diketahui" oleh model, bukan nol."""

    followers: bool = True
    following: bool = True
    created_at: bool = True
    likes: bool = True
    reposts: bool = True          # platform punya konsep repost & sumber menandainya
    chronological: bool = True    # False jika sumber hanya memberi posting terpopuler, bukan terbaru
    profile_photo: bool = True
    hashtag_signal: bool = True   # di IG/TikTok/YouTube hashtag banyak itu wajar
    precise_time: bool = True     # False jika waktu posting hanya perkiraan ("2 minggu lalu")


@dataclass
class AccountData:
    profile: Profile
    posts: list[Post]
    source_id: str
    source_label: str
    official: bool
    capabilities: Capabilities = field(default_factory=Capabilities)
    notes: list[str] = field(default_factory=list)
    coordination: dict | None = None  # hasil cek teks serupa di akun lain, jika didukung

    def profile_dict(self) -> dict:
        d = asdict(self.profile)
        d["created_at"] = self.profile.created_at.isoformat() if self.profile.created_at else None
        return d


# ----------------------------------------------------------------------------
# Utilitas
# ----------------------------------------------------------------------------

def parse_time(value: Any) -> datetime | None:
    """Terima unix detik/milidetik (angka atau string) atau ISO 8601 dalam
    berbagai variasi; kembalikan datetime UTC. Epoch 0 (1970) berarti "tidak diketahui" -> None."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{9,13}(\.\d+)?", value.strip())):
        v = float(value)
        if v > 1e12:  # milidetik
            v /= 1000
        if v <= 0:
            return None
        try:
            return datetime.fromtimestamp(v, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)  # +0000 -> +00:00
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            raw = re.sub(r"^(joined|bergabung( pada)?)\s+", "", value.strip(), flags=re.I)
            for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y",
                        "%d %b %Y", "%d %B %Y"):
                try:
                    dt = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt if dt.timestamp() > 0 else None
    return None


_COUNT_TEXT = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*([KMB])?(?:\s+[A-Za-z][A-Za-z ]*)?\s*$", re.I)
_SUFFIX = {"k": 1e3, "m": 1e6, "b": 1e9}


def to_int(value: Any) -> int | None:
    """Angka, string angka, {"count": n}, atau teks seperti "9,221 videos" / "2.75M subscribers"."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        return to_int(value["count"]) if "count" in value else None
    if isinstance(value, (int, float)):
        return int(value) if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        m = _COUNT_TEXT.match(value)
        if not m:
            return None
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            return None
        if m.group(2):
            n *= _SUFFIX[m.group(2).lower()]
        return int(round(n))
    return None


def _error_message(payload: Any) -> str:
    if isinstance(payload, dict):
        err = payload.get("error") or payload.get("errors") or payload.get("message") or payload.get("detail")
        if isinstance(err, list) and err:
            err = err[0]
        if isinstance(err, dict):
            return str(err.get("message") or err.get("detail") or err.get("title") or err)[:500]
        if err:
            # Mis. {"error": "not_found", "message": "Profile is private"}: simpan keduanya.
            extra = payload.get("message") or payload.get("detail")
            if isinstance(extra, str) and extra and extra != err:
                return f"{err}: {extra}"[:500]
            return str(err)[:500]
    return str(payload)[:300]


RETRY_STATUS = {500, 502, 503, 504}
MAX_RETRIES = 2
RETRY_BASE_DELAY = 0.8
MAX_RETRY_AFTER = 5.0


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    service: str = "API",
) -> Any:
    """GET + coba ulang singkat untuk gangguan sementara + petakan status HTTP ke SourceError."""
    attempt = 0
    while True:
        delay = RETRY_BASE_DELAY * (2 ** attempt)
        try:
            resp = await client.get(url, params=params, headers=headers)
        except httpx.TimeoutException as e:
            if attempt < MAX_RETRIES:
                attempt += 1
                await asyncio.sleep(delay)
                continue
            raise SourceError(f"{service} tidak merespons (timeout).", "upstream", _safe(e)) from e
        except httpx.HTTPError as e:
            if attempt < MAX_RETRIES and isinstance(e, (httpx.ConnectError, httpx.RemoteProtocolError,
                                                        httpx.ReadError)):
                attempt += 1
                await asyncio.sleep(delay)
                continue
            raise SourceError(f"Gagal menghubungi {service}.", "upstream", _safe(e)) from e
        if attempt < MAX_RETRIES and resp.status_code in RETRY_STATUS:
            attempt += 1
            await asyncio.sleep(delay)
            continue
        if attempt < MAX_RETRIES and resp.status_code == 429:
            wait = _retry_after(resp)
            if wait is not None and 0 <= wait <= MAX_RETRY_AFTER:
                attempt += 1
                await asyncio.sleep(wait)
                continue
        break

    try:
        payload = resp.json()
    except ValueError:
        payload = resp.text

    status = resp.status_code
    if status < 400:
        return payload
    msg = _error_message(payload)
    if status in (401, 403):
        lower = msg.lower()
        if "quota" in lower or "rate" in lower:
            raise SourceError(f"Kuota {service} habis.", "rate_limited", msg, status)
        raise SourceError(f"API key {service} ditolak atau tidak punya izin.", "auth", msg, status)
    if status == 404:
        raise SourceError("Akun tidak ditemukan.", "not_found", msg, status)
    if status == 429:
        raise SourceError(f"Terlalu banyak permintaan ke {service}. Coba lagi nanti.", "rate_limited", msg, status)
    if status == 402:
        raise SourceError(f"Saldo/kredit {service} habis.", "rate_limited", msg, status)
    if status >= 500:
        raise SourceError(f"Server {service} sedang bermasalah.", "upstream", msg, status)
    raise SourceError(f"{service} menolak permintaan (HTTP {status}).", "upstream", msg, status)


_SECRET_PARAM = re.compile(r"(access_token|key|token|api_key)=[^&\s'\"]+", re.I)


def _safe(e: Exception) -> str:
    """Pesan kesalahan jaringan tanpa token yang mungkin ikut di URL."""
    return _SECRET_PARAM.sub(r"\1=***", str(e))[:300]
