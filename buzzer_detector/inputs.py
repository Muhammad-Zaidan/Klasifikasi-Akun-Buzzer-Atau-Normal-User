"""Membaca input pengguna: username, @username, atau URL profil."""

from __future__ import annotations

import re
from urllib.parse import urlparse

HOSTS = {
    "instagram.com": "instagram", "tiktok.com": "tiktok", "x.com": "x", "twitter.com": "x",
    "youtube.com": "youtube", "youtu.be": "youtube", "threads.net": "threads", "threads.com": "threads",
}
USERNAME_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def parse_account_input(text: str) -> tuple[str | None, str]:
    """Kembalikan (platform terdeteksi atau None, username bersih)."""
    s = (text or "").strip()
    if not s:
        raise ValueError("Masukkan username atau link profil.")
    if re.match(r"^(https?://)?([\w-]+\.)*(instagram|tiktok|x|twitter|youtube|youtu|threads)\.(com|net|be)\b", s, re.I):
        url = urlparse(s if s.startswith("http") else "https://" + s)
        host = url.netloc.lower().split(":")[0]
        host = re.sub(r"^(www\.|m\.|mobile\.|vm\.)", "", host)
        platform = HOSTS.get(host)
        parts = [p for p in url.path.split("/") if p]
        if platform == "youtube" and parts and parts[0] in ("channel", "c", "user") and len(parts) > 1:
            handle = parts[1]
        elif parts:
            handle = parts[0]
        else:
            raise ValueError("Link tidak berisi nama akun.")
        if platform == "instagram" and handle in ("p", "reel", "stories"):
            raise ValueError("Itu link posting. Masukkan link profil atau username.")
        s = handle
    else:
        platform = None
    s = s.lstrip("@").strip()
    if not USERNAME_RE.match(s):
        raise ValueError("Username hanya boleh berisi huruf, angka, titik, garis bawah, atau tanda minus.")
    return platform, s
