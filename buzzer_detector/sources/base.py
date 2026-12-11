"""Model data bersama untuk semua sumber (platform) dan utilitas HTTP."""

from __future__ import annotations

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

    def __init__(self, message: str, kind: str = "upstream", detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.detail = detail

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
    berbagai variasi; kembalikan datetime UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{9,13}(\.\d+)?", value.strip())):
        v = float(value)
        if v > 1e12:  # milidetik
            v /= 1000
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
            for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(value.strip(), fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict) and "count" in value:
        return to_int(value["count"])
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _error_message(payload: Any) -> str:
    if isinstance(payload, dict):
        err = payload.get("error") or payload.get("errors") or payload.get("message") or payload.get("detail")
        if isinstance(err, list) and err:
            err = err[0]
        if isinstance(err, dict):
            return str(err.get("message") or err.get("detail") or err.get("title") or err)
        if err:
            return str(err)
    return str(payload)[:300]


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    service: str = "API",
) -> Any:
    """GET + petakan status HTTP ke SourceError yang jelas."""
    try:
        resp = await client.get(url, params=params, headers=headers)
    except httpx.TimeoutException as e:
        raise SourceError(f"{service} tidak merespons (timeout).", "upstream", str(e)) from e
    except httpx.HTTPError as e:
        raise SourceError(f"Gagal menghubungi {service}.", "upstream", str(e)) from e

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
            raise SourceError(f"Kuota {service} habis.", "rate_limited", msg)
        raise SourceError(f"API key {service} ditolak atau tidak punya izin.", "auth", msg)
    if status == 404:
        raise SourceError("Akun tidak ditemukan.", "not_found", msg)
    if status == 429:
        raise SourceError(f"Terlalu banyak permintaan ke {service}. Coba lagi nanti.", "rate_limited", msg)
    if status == 402:
        raise SourceError(f"Saldo/kredit {service} habis.", "rate_limited", msg)
    if status >= 500:
        raise SourceError(f"Server {service} sedang bermasalah.", "upstream", msg)
    raise SourceError(f"{service} menolak permintaan (HTTP {status}).", "upstream", msg)
