"""Cek koneksi setiap sumber data setelah API key diisi.

    python -m buzzer_detector.check                  # cek semua sumber yang sudah diisi key-nya
    python -m buzzer_detector.check --platform tiktok --username akun_tertentu
    python -m buzzer_detector.check --save-raw       # simpan respons mentah ke debug_raw/ untuk diagnosis

Tiap sumber dicek SENDIRI-SENDIRI (tanpa fallback), jadi terlihat jelas mana yang
berfungsi. Perintah ini memakai kuota/kredit API (beberapa permintaan per sumber).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

import httpx

from . import sources
from .analyzer import analyze
from .config import Settings
from .modeling import load_bundle
from .sources.base import SourceError

TEST_ACCOUNTS = {"x": "XDevelopers", "youtube": "@YouTube", "instagram": "instagram", "threads": "zuck",
                 "tiktok": "tiktok"}
RAW_DIR = Path(__file__).resolve().parent.parent / "debug_raw"


def _mask(url: str) -> str:
    return re.sub(r"(access_token|key)=[^&]+", r"\1=***", url)


async def main_async(args) -> int:
    settings = Settings()
    bundle = load_bundle(settings.model_path)
    hooks = {}
    if args.save_raw:
        RAW_DIR.mkdir(exist_ok=True)
        counter = {"n": 0}

        async def save(resp: httpx.Response):
            await resp.aread()
            counter["n"] += 1
            name = f"{counter['n']:02d}_{resp.request.url.host}_{resp.request.url.path.strip('/').replace('/', '_')[:60]}.json"
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:20000]
            (RAW_DIR / name).write_text(json.dumps({"url": _mask(str(resp.request.url)), "status": resp.status_code,
                                                    "body": body}, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
        hooks = {"response": [save]}

    ok_all = True
    async with httpx.AsyncClient(timeout=settings.http_timeout, event_hooks=hooks) as client:
        for pid, p in sources.PLATFORMS.items():
            if pid == "demo" or (args.platform and pid != args.platform):
                continue
            for src in p["sources"]:
                if not src.configured(settings):
                    print(f"  [ - ] {p['label']:<12} {src.label:<28} belum diisi")
                    continue
                user = args.username or TEST_ACCOUNTS[pid]
                try:
                    data = await src.fetch(user.lstrip("@") if pid != "youtube" else user, client, settings, 50)
                    r = analyze(data, bundle, settings.default_timezone)
                    pr = data.profile
                    got = [name for name, val in (("follower", pr.followers), ("following", pr.following),
                                                  ("tgl dibuat", pr.created_at), ("bio", pr.bio or None)) if val is not None]
                    likes = sum(1 for x in data.posts if x.likes is not None)
                    print(f"  [OK ] {p['label']:<12} {src.label:<28} @{pr.username}: {len(data.posts)} posting, "
                          f"data profil: {', '.join(got) or '-'}; like tersedia di {likes}/{len(data.posts)} posting; "
                          f"skor {r['score']['probability']:.2f}")
                    if not data.posts:
                        ok_all = False
                        print("        ! Tidak ada posting terbaca. Jalankan dengan --save-raw dan periksa debug_raw/.")
                    for n in data.notes:
                        print(f"        catatan: {n}")
                except SourceError as e:
                    ok_all = False
                    print(f"  [GAGAL] {p['label']:<10} {src.label:<28} {e.kind}: {e.message}")
                    if e.detail:
                        print(f"        detail: {str(e.detail)[:300]}")
                except Exception as e:  # noqa: BLE001 - laporkan apa pun yang tak terduga
                    ok_all = False
                    print(f"  [ERROR] {p['label']:<10} {src.label:<28} {type(e).__name__}: {e}")
    if args.save_raw:
        print(f"\nRespons mentah disimpan di {RAW_DIR}/ (token disamarkan).")
    return 0 if ok_all else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--platform", choices=[p for p in sources.PLATFORMS if p != "demo"])
    ap.add_argument("--username", help="akun yang dipakai untuk tes (default: akun publik resmi platform)")
    ap.add_argument("--save-raw", action="store_true", help="simpan respons mentah ke debug_raw/")
    raise SystemExit(asyncio.run(main_async(ap.parse_args())))


if __name__ == "__main__":
    main()
