"""Generator data SINTETIS untuk mencoba pipeline end-to-end.

PENTING: data ini buatan, bukan data asli. Akurasi model pada data ini
TIDAK mencerminkan akurasi di dunia nyata. Pakai ini hanya untuk memastikan
kode berjalan, lalu ganti dengan data berlabel asli (lihat README).

Yang disimulasikan:
- Pengguna real   : jadwal posting mengikuti ritme harian, topik beragam,
                    sebagian ikut hashtag trending secara organik, sebagian
                    "aktivis" yang sangat aktif dan kadang copas teks viral.
- Buzzer          : bekerja dalam tim; tiap tim punya kampanye (hashtag +
                    template kalimat) dan "jam tayang". Sebagian buzzer
                    menyamar (akun lama/beli, banyak posting pengisi).

Contoh:
    python generate_synthetic.py --out data/ --real 1500 --buzzer 500
"""

from __future__ import annotations

import argparse
import random
import string
from pathlib import Path

import numpy as np
import pandas as pd

START = pd.Timestamp("2026-10-01 00:00")
DAYS = 30
REF_DATE = START + pd.Timedelta(days=DAYS)

FIRST_NAMES = ["budi", "siti", "agus", "dewi", "rina", "andi", "putri", "eko", "wahyu", "nur",
               "fajar", "indah", "rizky", "ayu", "dimas", "sari", "yoga", "lestari", "bayu", "fitri",
               "hendra", "maya", "arif", "tika", "reza", "nadia", "galih", "intan", "joko", "citra"]
LAST_NAMES = ["santoso", "wijaya", "pratama", "saputra", "hidayat", "lubis", "nasution", "siregar",
              "kusuma", "setiawan", "rahman", "putra", "halim", "gunawan", "susanto", "utami"]

TOPICS = {
    "bola": ["timnas", "main", "gol", "pelatih", "liga", "stadion", "skor", "kiper", "babak", "menang", "kalah"],
    "kuliner": ["bakso", "seblak", "kopi", "enak", "warung", "pedas", "murah", "antri", "sate", "martabak"],
    "kerja": ["kantor", "lembur", "meeting", "gaji", "bos", "deadline", "macet", "senin", "cuti", "wfh"],
    "kuliah": ["skripsi", "dosen", "revisi", "kampus", "tugas", "ujian", "sidang", "kelas", "nilai"],
    "hiburan": ["film", "drakor", "konser", "lagu", "series", "nonton", "album", "episode", "artis"],
    "politik": ["pemerintah", "kebijakan", "dpr", "rakyat", "pajak", "harga", "subsidi", "pemilu", "demo", "menteri"],
    "keluarga": ["anak", "ibu", "rumah", "sekolah", "libur", "mudik", "masak", "bayi", "ayah"],
}
FILLER = ["aku", "kamu", "sih", "banget", "deh", "kok", "ya", "nih", "tadi", "lagi", "jadi", "udah",
          "belum", "pengen", "gak", "bisa", "sama", "yang", "itu", "ini", "mau", "kayak", "emang",
          "padahal", "terus", "baru", "akhirnya", "semoga", "capek", "seru", "parah", "asli"]
TRENDING = ["timnasday", "seninlagi", "hargaberasnaik", "konserjkt", "banjirjakarta", "gajian"]
VIRAL_TEXTS = [
    "tolong disebar info penting untuk warga soal jadwal pemadaman listrik minggu ini",
    "kalau kamu baca ini semoga harimu menyenangkan dan semua urusan dilancarkan",
    "pengumuman lowongan kerja terbaru silakan cek tautan dan bagikan ke teman",
]
# Peristiwa organik: banyak orang asli memposting hashtag yang sama serentak
# (pertandingan bola, banjir, konser). Ini membuat sinyal "serentak" tidak
# eksklusif milik buzzer, sama seperti di dunia nyata.
EVENTS = [("timnasday", "bola", 3, 19), ("timnasday", "bola", 10, 19), ("timnasday", "bola", 24, 20),
          ("banjirjakarta", "keluarga", 7, 6), ("konserjkt", "hiburan", 13, 20), ("gajian", "kerja", 24, 9),
          ("hargaberasnaik", "politik", 16, 11), ("sidangskripsi", "kuliah", 19, 13), ("debatcapres", "politik", 21, 20)]
CAMPAIGN_PHRASES = [
    "program ini terbukti membawa manfaat nyata bagi rakyat kecil",
    "jangan percaya hoaks yang menyerang kebijakan ini",
    "kinerja beliau sudah sangat baik dan patut didukung",
    "mari bersama kawal pembangunan demi indonesia maju",
    "kritik tanpa data hanya bikin gaduh suasana",
    "fakta di lapangan menunjukkan ekonomi makin membaik",
    "yang menolak program ini pasti tidak paham manfaatnya",
    "dukung terus kebijakan pro rakyat ini sampai tuntas",
    "jangan mau diadu domba oleh pihak yang tidak bertanggung jawab",
    "data resmi membuktikan angka kemiskinan terus turun",
]
CAMPAIGN_OPENERS = ["", "", "", "betul sekali", "setuju", "faktanya", "ingat", "sobat", "warganet"]
EMOJI_WORDS = ["", "", "mantap", "keren", "top", "hebat", "luar biasa", "salut"]


def rng_choice(rng: random.Random, seq, k=None):
    return rng.choice(seq) if k is None else [rng.choice(seq) for _ in range(k)]


def make_username(rng: random.Random, digit_heavy: bool) -> str:
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    style = rng.random()
    if digit_heavy:
        base = first + rng.choice(["", last[:rng.randint(2, 5)]])
        return base + "".join(rng_choice(rng, string.digits, rng.randint(4, 8)))
    if style < 0.4:
        name = f"{first}{last}"
    elif style < 0.7:
        name = f"{first}_{last[:rng.randint(3, len(last))]}"
    else:
        name = f"{first}{rng.choice(['', '_', '.'])}{rng.choice(['official', 'xx', 'id', 'aja', last])}"
    if rng.random() < 0.25:
        name += "".join(rng_choice(rng, string.digits, rng.randint(1, 3)))
    return name


def organic_text(rng: random.Random, topics: list[str]) -> str:
    topic = rng.choice(topics)
    n = rng.randint(5, 18)
    words = [rng.choice(TOPICS[topic]) if rng.random() < 0.45 else rng.choice(FILLER) for _ in range(n)]
    return " ".join(words)


def circadian_time(rng: random.Random, day: int, np_rng: np.random.Generator) -> pd.Timestamp:
    # Distribusi jam aktif manusia: pagi, siang, malam; sedikit dini hari.
    weights = np.array([1, .5, .3, .2, .3, 1, 3, 5, 5, 4, 4, 4, 6, 5, 4, 4, 4, 5, 6, 8, 9, 9, 7, 4], float)
    hour = np_rng.choice(24, p=weights / weights.sum())
    return START + pd.Timedelta(days=day, hours=int(hour), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))


def gen_real_users(n: int, rng: random.Random, np_rng: np.random.Generator, start_id: int,
                   activist_p: float = 0.12):
    accounts, posts = [], []
    for i in range(n):
        aid = f"a{start_id + i}"
        activist = rng.random() < activist_p
        topics = rng.sample(list(TOPICS), k=rng.randint(1, 4))
        if activist and "politik" not in topics:
            topics.append("politik")
        followers = int(np_rng.lognormal(5.2 if not activist else 6.5, 1.6))
        following = int(np_rng.lognormal(5.6, 1.0))
        accounts.append({
            "account_id": aid,
            "username": make_username(rng, digit_heavy=rng.random() < 0.06),
            "created_at": REF_DATE - pd.Timedelta(days=rng.randint(10, 365) if rng.random() < 0.15 else rng.randint(20, 4500)),
            "followers_count": followers,
            "following_count": following,
            "bio": organic_text(rng, topics) if rng.random() < 0.7 else "",
            "has_profile_photo": rng.random() < 0.9,
            "label": 0,
            "group": f"real_{i}",
        })
        rate = float(np_rng.lognormal(0.2 if not activist else 1.8, 0.9))  # posting/hari
        reply_factor = rng.uniform(0.02, 0.3)
        n_posts = max(1, int(np_rng.poisson(rate * DAYS)))
        n_posts = min(n_posts, 600)
        repost_p = np_rng.beta(2, 5) if not activist else np_rng.beta(3, 4)
        tag_p = float(np_rng.beta(1.2, 6) if not activist else np_rng.beta(3, 3))
        for j in range(n_posts):
            ts = circadian_time(rng, rng.randrange(DAYS), np_rng)
            is_repost = rng.random() < repost_p
            r = rng.random()
            if r < 0.01:
                text = rng.choice(VIRAL_TEXTS)
            elif activist and r < 0.04:
                # aktivis kadang ikut menyebar slogan kampanye (organik, bukan terjadwal)
                text = rng.choice(CAMPAIGN_PHRASES)
            else:
                text = organic_text(rng, topics)
            if rng.random() < tag_p:
                text += " #" + rng.choice(TRENDING + ["dukungprogram", "tolakkebijakan"] * activist)
            if rng.random() < 0.15:
                text = "@" + make_username(rng, False) + " " + text
            if rng.random() < 0.05:
                text += " https://t.co/" + "".join(rng_choice(rng, string.ascii_letters, 8))
            likes = int(np_rng.poisson(max(followers, 1) ** 0.6 * 0.3))
            posts.append({
                "account_id": aid, "post_id": f"{aid}_{j}", "created_at": ts, "text": text,
                "is_repost": is_repost, "likes": likes,
                "replies": int(np_rng.poisson(likes * reply_factor + 0.1)),
                "reposts": int(np_rng.poisson(likes * 0.1)),
            })
        # Ikut peristiwa organik sesuai minat.
        for tag, topic, day, hour in EVENTS:
            if (topic in topics and rng.random() < 0.5) or rng.random() < 0.05:
                for _ in range(rng.randint(1, 4)):
                    ts = START + pd.Timedelta(days=day, hours=hour, minutes=rng.uniform(0, 150))
                    text = organic_text(rng, [topic]) + " #" + tag
                    likes = int(np_rng.poisson(max(followers, 1) ** 0.6 * 0.3))
                    posts.append({"account_id": aid, "post_id": f"{aid}_e{len(posts)}", "created_at": ts,
                                  "text": text, "is_repost": rng.random() < repost_p, "likes": likes,
                                  "replies": int(np_rng.poisson(likes * reply_factor + 0.1)),
                                  "reposts": int(np_rng.poisson(likes * 0.1))})
    return accounts, posts


def gen_buzzers(n: int, rng: random.Random, np_rng: np.random.Generator, start_id: int,
                stealth_team_p: float = 0.3, stealth_p: float = 0.15):
    accounts, posts = [], []
    made, team_idx = 0, 0
    while made < n:
        size = min(rng.randint(8, 40), n - made)
        team = f"team_{team_idx}"
        hashtags = [f"{rng.choice(['dukung', 'kawal', 'bangga', 'lanjutkan', 'stop'])}"
                    f"{rng.choice(['program', 'kebijakan', 'pembangunan', 'hoaks', 'indonesiamaju'])}"
                    f"{rng.randint(1, 99)}" for _ in range(rng.randint(1, 3))]
        templates = rng.sample(CAMPAIGN_PHRASES, k=rng.randint(3, 6))
        # Jam tayang: beberapa slot per hari selama kampanye aktif.
        active_days = sorted(rng.sample(range(DAYS), k=rng.randint(6, 20)))
        slots = [START + pd.Timedelta(days=d, hours=rng.choice([7, 9, 12, 16, 19, 20, 21]), minutes=rng.randint(0, 59))
                 for d in active_days for _ in range(rng.randint(1, 3))]
        # Tim yang lebih "rapi": jeda antar anggota lebih acak & lebih banyak pengisi.
        stealthy_team = rng.random() < stealth_team_p

        for k in range(size):
            aid = f"a{start_id + made}"
            bought = rng.random() < 0.3  # akun lama yang dibeli / dialihfungsikan
            stealth = stealthy_team or rng.random() < stealth_p
            accounts.append({
                "account_id": aid,
                "username": make_username(rng, digit_heavy=rng.random() < (0.25 if bought else 0.6)),
                "created_at": REF_DATE - pd.Timedelta(days=rng.randint(300, 3000) if bought else rng.randint(5, 240)),
                "followers_count": int(np_rng.lognormal(5.2 if bought else 4.0, 1.4)),
                "following_count": int(np_rng.lognormal(6.0, 1.0)),
                "bio": organic_text(rng, ["politik"]) if rng.random() < (0.6 if stealth else 0.3) else "",
                "has_profile_photo": rng.random() < (0.9 if stealth else 0.65),
                "label": 1,
                "group": team,
            })
            j = 0
            participation = rng.uniform(0.3, 0.9)
            reply_factor = rng.uniform(0.01, 0.2)
            topics = rng.sample(list(TOPICS), k=rng.randint(1, 3))
            for slot in slots:
                if rng.random() > participation:
                    continue
                jitter = rng.uniform(-30, 30) if stealth else rng.uniform(-8, 8)
                ts = slot + pd.Timedelta(minutes=jitter)
                parts = [rng.choice(CAMPAIGN_OPENERS), rng.choice(templates), rng.choice(EMOJI_WORDS)]
                if stealth and rng.random() < 0.5:
                    # parafrase ringan supaya tidak identik
                    parts.insert(2, " ".join(rng_choice(rng, FILLER, rng.randint(1, 3))))
                text = " ".join(x for x in parts if x)
                if stealth and rng.random() < 0.5:
                    # sebagian kata diganti/diacak
                    w = text.split()
                    for _ in range(rng.randint(1, 3)):
                        w[rng.randrange(len(w))] = rng.choice(FILLER)
                    text = " ".join(w)
                if rng.random() < 0.75:
                    text += " " + " ".join("#" + h for h in rng.sample(hashtags, k=rng.randint(1, len(hashtags))))
                if rng.random() < 0.15:
                    text += " https://t.co/" + "".join(rng_choice(rng, string.ascii_letters, 8))
                if rng.random() < 0.3:
                    text = "@" + make_username(rng, False) + " " + text
                likes = int(np_rng.poisson(rng.uniform(2, 15)))  # saling like dalam tim
                posts.append({"account_id": aid, "post_id": f"{aid}_{j}", "created_at": ts, "text": text,
                              "is_repost": rng.random() < (0.3 if stealth else 0.55), "likes": likes,
                              "replies": int(np_rng.poisson(likes * reply_factor + 0.1)),
                              "reposts": int(np_rng.poisson(likes * 0.3))})
                j += 1
            # Posting pengisi agar terlihat seperti manusia biasa.
            n_filler = int(np_rng.poisson(rng.uniform(20, 80) if stealth else 8))
            for _ in range(n_filler):
                ts = circadian_time(rng, rng.randrange(DAYS), np_rng)
                text = organic_text(rng, topics)
                if rng.random() < 0.15:
                    text += " #" + rng.choice(TRENDING)
                posts.append({"account_id": aid, "post_id": f"{aid}_{j}", "created_at": ts, "text": text,
                              "is_repost": rng.random() < 0.4, "likes": int(np_rng.poisson(2)),
                              "replies": int(np_rng.poisson(0.2)), "reposts": int(np_rng.poisson(0.3))})
                j += 1
            made += 1
        team_idx += 1
    return accounts, posts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data", help="folder output")
    ap.add_argument("--real", type=int, default=1500)
    ap.add_argument("--buzzer", type=int, default=500)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--label-noise", type=float, default=0.03, help="porsi label yang sengaja dibalik")
    args = ap.parse_args()

    rng, np_rng = random.Random(args.seed), np.random.default_rng(args.seed)
    ra, rp = gen_real_users(args.real, rng, np_rng, 0)
    ba, bp = gen_buzzers(args.buzzer, rng, np_rng, args.real)

    accounts = pd.DataFrame(ra + ba).sample(frac=1, random_state=args.seed)
    # Label di dunia nyata tidak sempurna: balik sebagian kecil label.
    flip = np_rng.random(len(accounts)) < args.label_noise
    accounts.loc[flip, "label"] = 1 - accounts.loc[flip, "label"]
    posts = pd.DataFrame(rp + bp).sort_values("created_at")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    accounts.to_csv(out / "accounts.csv", index=False)
    posts.to_csv(out / "posts.csv", index=False)
    print(f"Tersimpan: {len(accounts)} akun ({args.buzzer} buzzer), {len(posts)} posting -> {out}/")


if __name__ == "__main__":
    main()
