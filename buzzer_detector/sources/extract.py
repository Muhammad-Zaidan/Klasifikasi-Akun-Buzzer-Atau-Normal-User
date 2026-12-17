"""Pembaca JSON yang toleran terhadap perbedaan nama field antar penyedia data.

Respons jasa scraping berubah-ubah dan tiap platform memakai nama berbeda
(followerCount, follower_count, edge_followed_by.count, ...). Daripada
bergantung pada satu jalur tetap, fungsi di sini mencari field berdasarkan
daftar alias, dari yang paling dangkal.
"""

from __future__ import annotations

import re
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .base import parse_time, to_int


def norm_key(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def _aliases(names) -> set[str]:
    return {norm_key(n) for n in names}


FOLLOWERS = _aliases(["followerCount", "followers_count", "followers", "subscriberCount", "subscribers",
                      "edge_followed_by", "fans", "follower_count", "subscriberCountText"])
FOLLOWING = _aliases(["followingCount", "follows_count", "friends_count", "following", "edge_follow",
                      "following_count"])
CREATED = _aliases(["createTime", "created_at", "created", "joined", "join_date", "joinedDate",
                    "joinedDateText", "publishedAt", "account_created"])
BIO = _aliases(["signature", "biography", "bio", "description", "raw_description"])
AVATAR = _aliases(["avatarLarger", "avatarMedium", "avatarThumb", "profile_pic_url_hd", "profile_pic_url",
                   "profile_image_url_https", "profile_image_url", "profile_picture_url", "avatar", "thumbnail"])
USERNAME = _aliases(["uniqueId", "username", "screen_name", "handle", "customUrl"])
NAME = _aliases(["nickname", "full_name", "fullName", "name", "title"])
VERIFIED = _aliases(["verified", "is_verified", "isVerified", "is_blue_verified"])
POST_COUNT = _aliases(["videoCount", "media_count", "statuses_count", "tweet_count", "post_count",
                       "edge_owner_to_timeline_media", "videosCount", "videoCountText"])
PRIVATE = _aliases(["isPrivate", "is_private", "privateAccount", "protected", "secret"])
# ID numerik "asli" (rest_id/pk) diutamakan di atas "id" (di X berupa ID GraphQL base64).
USER_ID_PREFERRED = _aliases(["rest_id", "pk", "user_id", "userId", "channelId", "channel_id", "uid"])
USER_ID = USER_ID_PREFERRED | _aliases(["id"])

# Waktu tepat diutamakan; teks relatif ("9 days ago") hanya dipakai jika tidak ada yang lain.
POST_TIME_EXACT = _aliases(["createTime", "create_time", "taken_at", "taken_at_timestamp", "timestamp",
                            "created_at", "publishedAt", "publishedTime", "published_time", "publish_time",
                            "publishDate", "upload_date", "published", "date"])
POST_TIME_RELATIVE = _aliases(["publishedTimeText", "timeText", "relative_time", "time_ago"])
POST_TIME = POST_TIME_EXACT | POST_TIME_RELATIVE
POST_TEXT = _aliases(["desc", "full_text", "text", "caption", "title", "content", "description"])
POST_ID = _aliases(["id", "aweme_id", "pk", "rest_id", "videoId", "video_id", "code", "post_id", "id_str"])
LIKES = _aliases(["digg_count", "diggCount", "like_count", "likeCount", "favorite_count", "likes",
                  "edge_liked_by", "edge_media_preview_like"])
COMMENTS = _aliases(["comment_count", "commentCount", "comments_count", "reply_count", "replyCount",
                     "direct_reply_count", "edge_media_to_comment", "comments"])
SHARES = _aliases(["share_count", "shareCount", "retweet_count", "repost_count", "reshare_count", "reposts"])
VIEWS = _aliases(["play_count", "playCount", "view_count", "viewCount", "viewCountInt", "video_view_count",
                  "views", "impression_count", "viewCountText"])
URL = _aliases(["share_url", "permalink", "url", "link"])
REPOST_MARKERS = _aliases(["retweeted_status", "retweeted_status_result", "reposted_post", "repost_of"])
PINNED_FLAGS = _aliases(["is_top", "is_pinned", "isPinned", "is_pinned_to_profile", "pinned"])
PINNED_LISTS = _aliases(["timeline_pinned_user_ids", "clips_tab_pinned_user_ids"])
# URL profil yang memuat handle, mis. "http://www.youtube.com/@ThePatMcAfeeShow".
PROFILE_LINK = _aliases(["channel", "channelUrl", "channel_url", "vanityUrl", "vanityChannelUrl",
                         "canonicalChannelUrl", "profile_url"])
CURSOR = _aliases(["max_cursor", "next_max_id", "cursor", "next_cursor", "end_cursor", "continuationToken",
                   "nextPageToken", "pagination_token", "next_token"])
HAS_MORE = _aliases(["has_more", "hasMore", "more_available", "has_next_page"])

# Kunci yang menandai daftar posting: jangan dimasuki saat mencari data profil.
POST_CONTAINERS = _aliases(["aweme_list", "itemList", "items", "posts", "tweets", "videos", "media", "edges",
                            "threads", "data_list", "timeline"])


def find_first(obj: Any, aliases: set[str], accept: Callable[[Any], Any], max_depth: int = 6,
               skip: set[str] | None = None) -> Any:
    """BFS: kembalikan accept(value) pertama yang bukan None untuk kunci yang cocok alias."""
    queue = deque([(obj, 0)])
    while queue:
        node, depth = queue.popleft()
        if isinstance(node, dict):
            for k, v in node.items():
                if norm_key(k) in aliases:
                    out = accept(v)
                    if out is not None:
                        return out
            if depth < max_depth:
                for k, v in node.items():
                    if skip and norm_key(k) in skip:
                        continue
                    if isinstance(v, (dict, list)):
                        queue.append((v, depth + 1))
        elif isinstance(node, list) and depth < max_depth:
            for v in node[:3]:  # cukup beberapa elemen pertama
                if isinstance(v, (dict, list)):
                    queue.append((v, depth + 1))
    return None


def as_count(v):
    n = to_int(v)
    return n if n is not None and n >= 0 else None


def as_text(v):
    return v if isinstance(v, str) else None


def as_nonempty_text(v):
    return v if isinstance(v, str) and v.strip() else None


def as_bool(v):
    return v if isinstance(v, bool) else None


_URL_KEYS = ("url_list", "urls", "url", "sources", "thumbnails", "image", "candidates", "src")


def as_url(v, _depth: int = 0):
    """URL gambar dari string, {"url": ...}, {"url_list": [...]}, atau struktur bertingkat seperti
    {"image": {"sources": [{"url": ...}, ...]}}. Dari daftar, ambil yang terakhir (biasanya terbesar)."""
    if _depth > 5:
        return None
    if isinstance(v, str):
        return v if v.startswith("http") else None
    if isinstance(v, dict):
        for k in _URL_KEYS:
            if k in v:
                out = as_url(v[k], _depth + 1)
                if out:
                    return out
        return None
    if isinstance(v, list):
        for item in reversed(v[:20]):
            out = as_url(item, _depth + 1)
            if out:
                return out
    return None


_HANDLE_IN_URL = re.compile(r"^https?://(?:www\.|m\.)?[a-z.]+/@([A-Za-z0-9._\-]{1,64})/?$", re.I)


def as_handle_from_url(v):
    if isinstance(v, str):
        m = _HANDLE_IN_URL.match(v.strip())
        if m:
            return m.group(1)
    return None


_REL = re.compile(r"(\d+)\s*(second|minute|hour|day|week|month|year|detik|menit|jam|hari|minggu|bulan|tahun)",
                  re.I)
_REL_UNITS = {"second": 1 / 86400, "detik": 1 / 86400, "minute": 1 / 1440, "menit": 1 / 1440, "hour": 1 / 24,
              "jam": 1 / 24, "day": 1, "hari": 1, "week": 7, "minggu": 7, "month": 30, "bulan": 30,
              "year": 365, "tahun": 365}


def as_time(v):
    """Kembalikan (datetime, presisi_tepat: bool)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v <= 0:
        return None
    t = parse_time(v)
    if t and t.year >= 2004:
        return (t, True)
    if isinstance(v, str):
        m = _REL.search(v)
        if m and ("ago" in v.lower() or "lalu" in v.lower()):
            days = int(m.group(1)) * _REL_UNITS[m.group(2).lower()]
            return (datetime.now(timezone.utc) - timedelta(days=days), False)
    return None


def post_time(item: dict):
    """(datetime, presisi) untuk satu posting; waktu ISO diutamakan di atas teks relatif."""
    exact = find_first(item, POST_TIME_EXACT, as_time, max_depth=3)
    relative = find_first(item, POST_TIME_RELATIVE, as_time, max_depth=3)
    if exact and relative:
        # ScrapeCreators menghitung publishedTime dari teks "3 years ago", jadi ISO-nya pun perkiraan.
        return exact[0], exact[1] and relative[1]
    return exact or relative


def _truthy_flag(v):
    if isinstance(v, bool):
        return True if v else None
    if isinstance(v, (int, float)) and v == 1:
        return True
    return None


def is_pinned(item: dict) -> bool:
    if find_first(item, PINNED_FLAGS, _truthy_flag, max_depth=3):
        return True
    return bool(find_first(item, PINNED_LISTS, lambda v: True if isinstance(v, list) and v else None,
                           max_depth=1))


def find_post_list(obj: Any, max_depth: int = 10) -> list[dict]:
    """Cari daftar dict yang paling banyak elemennya punya stempel waktu."""
    best, best_score = [], 0
    stack = [(obj, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, list):
            dicts = [x for x in node if isinstance(x, dict)]
            if dicts:
                score = sum(1 for d in dicts[:50] if find_first(d, POST_TIME, as_time, max_depth=3) is not None)
                if score > best_score:
                    best, best_score = dicts, score
            if depth < max_depth:
                stack.extend((x, depth + 1) for x in node if isinstance(x, (dict, list)))
        elif isinstance(node, dict) and depth < max_depth:
            stack.extend((v, depth + 1) for v in node.values() if isinstance(v, (dict, list)))
    return best


def has_repost_marker(item: dict) -> bool:
    if find_first(item, REPOST_MARKERS, lambda v: True if v else None, max_depth=3):
        return True
    text = find_first(item, POST_TEXT, as_nonempty_text, max_depth=3) or ""
    if text.startswith("RT @"):
        return True
    mt = item.get("media_type") or item.get("type")
    return isinstance(mt, str) and mt.upper() in ("REPOST_FACADE", "REPOST", "RETWEET")
