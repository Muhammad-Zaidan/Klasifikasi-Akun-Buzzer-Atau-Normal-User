"""Analisis dari file yang diunggah (CSV/JSON), untuk platform tanpa API key
atau data hasil ekspor sendiri."""

from __future__ import annotations

import io
import json
import re
from datetime import datetime

import pandas as pd

from . import extract as ex
from .base import AccountData, Capabilities, Post, Profile, SourceError, parse_time, to_int
from .scrapecreators import parse_posts

TRUE = {"1", "true", "yes", "ya", "y", "t"}


def _local_to_utc(value, tz: str) -> datetime | None:
    """Waktu tanpa zona waktu dianggap waktu lokal `tz`."""
    t = parse_time(value)
    if t is None:
        return None
    raw = str(value).strip()
    numeric = re.fullmatch(r"\d{9,13}(\.\d+)?", raw)
    has_tz = raw.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$", raw)
    if not numeric and not has_tz:
        t = pd.Timestamp(t.replace(tzinfo=None)).tz_localize(tz).tz_convert("UTC").to_pydatetime()
    return t


def parse_upload(content: bytes, filename: str, tz: str) -> list[Post]:
    name = (filename or "").lower()
    text = content.decode("utf-8-sig", errors="replace")
    posts: list[Post] = []
    if name.endswith(".json") or text.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(text)
        except ValueError as e:
            raise SourceError("File JSON tidak valid.", "invalid", str(e)) from e
        if isinstance(data, list) and data and isinstance(data[0], dict) and "created_at" in data[0]:
            rows = data
        else:  # format bebas (mis. respons API mentah): cari daftar posting otomatis
            posts, _ = parse_posts(data if isinstance(data, dict) else {"items": data})
            if not posts:
                raise SourceError("Tidak menemukan daftar posting di file JSON.", "invalid")
            return posts
        df = pd.DataFrame(rows)
    else:
        try:
            df = pd.read_csv(io.StringIO(text))
        except Exception as e:  # noqa: BLE001
            raise SourceError("File CSV tidak bisa dibaca.", "invalid", str(e)) from e

    df.columns = [ex.norm_key(c) for c in df.columns]
    time_col = next((c for c in ("createdat", "timestamp", "date", "waktu", "tanggal", "time") if c in df.columns), None)
    if time_col is None:
        raise SourceError("File harus punya kolom waktu posting (created_at).", "invalid")
    for i, row in df.iterrows():
        t = _local_to_utc(row[time_col], tz)
        if t is None:
            continue
        posts.append(Post(
            id=str(row.get("postid", row.get("id", i))), created_at=t,
            text="" if pd.isna(row.get("text", "")) else str(row.get("text", "")),
            is_repost=str(row.get("isrepost", "")).strip().lower() in TRUE,
            likes=to_int(row.get("likes")) if "likes" in df.columns and not pd.isna(row.get("likes")) else None,
            replies=to_int(row.get("replies")) if "replies" in df.columns and not pd.isna(row.get("replies")) else None,
            reposts=to_int(row.get("reposts")) if "reposts" in df.columns and not pd.isna(row.get("reposts")) else None,
        ))
    if not posts:
        raise SourceError("Tidak ada baris dengan waktu posting yang valid.", "invalid")
    return posts


def build(platform: str, username: str, form: dict, content: bytes, filename: str, tz: str) -> AccountData:
    posts = parse_upload(content, filename, tz) if content else []
    followers = to_int(form.get("followers"))
    following = to_int(form.get("following"))
    created = _local_to_utc(form.get("created_at"), tz) if form.get("created_at") else None
    photo = form.get("has_profile_photo")
    profile = Profile(
        platform=platform or "lainnya", username=username or "akun", display_name=username or "",
        created_at=created, followers=followers, following=following, post_count=len(posts),
        bio=form.get("bio", "") or "", has_profile_photo=None if photo in (None, "") else str(photo).lower() in TRUE,
    )
    caps = Capabilities(
        followers=followers is not None, following=following is not None, created_at=created is not None,
        likes=any(p.likes is not None for p in posts), reposts=any(p.is_repost for p in posts) or platform in ("x", "threads"),
        profile_photo=profile.has_profile_photo is not None, hashtag_signal=platform not in ("instagram", "tiktok", "youtube"),
    )
    return AccountData(profile=profile, posts=posts, source_id="upload", source_label="File unggahan",
                       official=False, capabilities=caps)
