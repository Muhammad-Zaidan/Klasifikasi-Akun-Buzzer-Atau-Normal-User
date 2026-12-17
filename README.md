# Klasifikasi-Akun-Buzzer-Atau-Normal-User

Web **Pola Posting** menampilkan data dan kebiasaan posting sebuah akun di Instagram, TikTok, X, YouTube, dan Threads, **tanpa skor atau vonis**. Modelnya (di bawah) masih eksperimen: dilatih dengan data sintetis dan salah menandai 7 dari 18 hasil uji akun resmi, jadi tidak dipakai di web.

Model machine learning untuk membedakan **akun buzzer** (akun yang dipakai berkelompok untuk menggiring opini) dari **pengguna real**, berdasarkan profil akun, pola posting, dan tanda-tanda koordinasi antar akun.

> ⚠️ **Alat bantu penyaringan, bukan vonis.** Model menghasilkan probabilitas dan alasan. Selalu tinjau manual sebelum menyebut sebuah akun buzzer: orang sungguhan yang sangat aktif soal politik bisa terlihat mirip.

## Web "Pola Posting"

Masukkan username atau link profil **Instagram, TikTok, X, YouTube, atau Threads**. Web mengambil profil dan hingga 200 posting terakhir, lalu menampilkan:

- **19 angka ringkasan** (umur akun, rasio follower, teks berulang, dominasi hashtag, jeda posting, jam aktif, interaksi, …) tanpa penilaian
- **Grafik kebiasaan**: jam aktif, jeda antar posting, peta hari × jam, aktivitas harian, hashtag terbanyak, teks yang diulang
- **Teks identik di akun lain** (lewat X API)
- Mode **Semua platform** (satu username dicek di semua platform sekaligus), tab **Unggah data** (CSV/JSON), dan **akun demo** untuk mencoba tanpa API key

### Menjalankan

```bash
pip install -r requirements.txt
cp .env.example .env              # isi API key (lihat PANDUAN_API.md); boleh kosong untuk mode demo
uvicorn web.app:app --port 8000   # buka http://localhost:8000
```

Web tidak memakai model. Untuk pelatihan, `predict.py`, dan `buzzer_detector.check`, pasang `requirements-train.txt`; tanpa `model.joblib`, model dilatih otomatis dari data sintetis (±1 menit).

Dengan Docker:

```bash
docker build -t cek-buzzer .
docker run --env-file .env -p 8000:8000 cek-buzzer
```

Image yang sama bisa dideploy ke Render, Railway, Fly.io, atau VPS mana pun. Variabel `PORT` dibaca otomatis.

### Sumber data

API resmi dicoba duluan; jika belum diisi atau tidak bisa membaca akun tersebut (mis. akun Instagram pribadi), web otomatis beralih ke ScrapeCreators. Lihat **[PANDUAN_API.md](PANDUAN_API.md)** untuk cara mendapatkan setiap key.

Setelah key diisi, cek semuanya sekaligus:

```bash
pip install -r requirements-train.txt
python -m buzzer_detector.check            # [OK]/[GAGAL] per sumber
python -m buzzer_detector.check --save-raw # simpan respons mentah ke debug_raw/ untuk diagnosis
```

### Data yang berbeda per platform

Tiap platform memberi data yang berbeda (Instagram dan Threads tidak memberi tanggal pembuatan akun; YouTube tidak punya "following"; di Instagram/TikTok hashtag banyak itu wajar). Data yang tidak ada ditandai **tidak tersedia** dan diperlakukan sebagai *tidak diketahui* oleh model, bukan nol. Model satu-akun dilatih dengan sebagian fitur sengaja dihilangkan, jadi tetap berfungsi dalam kondisi ini.

Dua batasan sumber scraping yang perlu diketahui: untuk **X** hanya tersedia ±100 tweet *terpopuler* (bukan terbaru), jadi frekuensi dan jarak antar-posting tidak dinilai; untuk **Threads** hanya ±20–30 posting terakhir. Keduanya diberi catatan di hasil dan tingkat keyakinannya diturunkan. Rinciannya ada di [PANDUAN_API.md](PANDUAN_API.md#5-scrapecreators-cadangan-berbayar-tiktok--semua-platform).

### Keandalan

- Gangguan sementara (HTTP 5xx, timeout, koneksi putus, 429 dengan jeda singkat) dicoba ulang otomatis.
- Jika satu sumber gagal, termasuk karena bentuk respons berubah, web beralih ke sumber berikutnya. Akun privat atau akun yang pasti tidak ada langsung dilaporkan tanpa membuang kuota.
- Satu analisis dibatasi 90 detik. Ambang "perlu ditinjau" dipilih lewat validasi silang 5-lipat dan dijaga agar paling banyak ±10% pengguna asli ikut tertandai. Hasil disimpan di cache (maks. 500 akun, `CACHE_TTL` detik), dan permintaan per IP dibatasi (`RATE_LIMIT_PER_MIN`).
- Semua kesalahan dikembalikan sebagai JSON dengan pesan berbahasa Indonesia. Token tidak pernah ikut tercatat di log.
- Header keamanan (CSP, `nosniff`, `X-Frame-Options`) aktif. Model sintetis lama dilatih ulang otomatis jika format modelnya berubah, dan berkas model ditulis secara atomik.

### Pengujian

```bash
pip install -r requirements-dev.txt
pytest
```

Tes mencakup:

- setiap adaptor platform dengan contoh respons API (sukses, akun tidak ada, akun privat, token kedaluwarsa, kuota habis, timeout);
- **contoh respons resmi ScrapeCreators** untuk kelima platform (`tests/fixtures/scrapecreators/`);
- uji acak dengan JSON yang dirusak, untuk memastikan parser tidak pernah crash;
- coba-ulang, logika fallback antar sumber, batas waktu, cache, header keamanan, penganalisis, dan endpoint web.

GitHub Actions menjalankan semua tes di Python 3.11–3.13 setiap kali ada push.

## Cara kerja model

Setiap akun diubah menjadi 28 fitur dalam tiga kelompok:

| Kelompok | Contoh fitur | Kenapa |
|---|---|---|
| **Profil** | umur akun, rasio follower/following, angka di username, bio, foto profil | Buzzer sering pakai akun baru, mengikuti banyak akun, username acak |
| **Perilaku** | posting/hari, rasio repost, hashtag per posting, keteraturan jeda, sebaran jam aktif, keberagaman kosakata | Buzzer bekerja per "jam tayang" dan mengulang pesan yang sama |
| **Koordinasi** | porsi posting yang teksnya mirip dengan banyak akun lain di jam yang sama; hashtag yang sama diposting serentak; jumlah "rekan" akun | **Sinyal terkuat.** Satu akun bisa terlihat normal, tapi satu tim yang memposting template sama secara serentak sulit disamarkan |

Teks dibandingkan per potongan 4 kata (*shingle*), jadi template yang diberi kata pembuka atau penutup berbeda tetap terdeteksi mirip.

Tiga model dibandingkan (Logistic Regression, Random Forest, Gradient Boosting), lalu yang PR-AUC-nya terbaik disimpan.

## Mulai cepat (pakai data sintetis)

```bash
pip install -r requirements-train.txt
python generate_synthetic.py --out data
python train.py --accounts data/accounts.csv --posts data/posts.csv --model model.joblib --data-kind synthetic
python predict.py --model model.joblib --accounts data/accounts.csv --posts data/posts.csv --out hasil.csv
```

`hasil.csv` berisi `buzzer_probability`, `kategori` (*kemungkinan besar buzzer / mencurigakan - perlu ditinjau / kemungkinan real*), dan `alasan_utama`, misalnya:

```
ekosa55000693  1.0  kemungkinan besar buzzer  teks mirip dengan banyak akun lain di jam yang sama; terhubung dengan banyak akun berteks serupa; sering mengulang teks sendiri
```

### Hasil di data sintetis

Dengan 2.000 akun (500 buzzer dalam 22 tim, 3% label sengaja dibuat salah), dan data uji berisi **tim buzzer yang tidak pernah dilihat saat training**:

| Model | ROC-AUC | PR-AUC |
|---|---|---|
| Logistic Regression | 0.966 | 0.961 |
| Random Forest | 0.965 | 0.965 |
| Gradient Boosting | 0.962 | 0.968 |

Di dataset baru (seed berbeda): ROC-AUC 0.948, 6 dari 600 akun real salah ditandai, 20 dari 200 buzzer lolos (kebanyakan buzzer "penyamar" yang posting kampanyenya sedikit).

**Angka ini tidak berlaku untuk data asli.** Data sintetis dibuat dengan asumsi saya sendiri tentang perilaku buzzer, jadi model tentu pandai mengenali asumsi itu. Gunanya hanya untuk memastikan pipeline berjalan.

## Memakai data asli

### 1. Format data

`accounts.csv`

| kolom | isi |
|---|---|
| `account_id` | ID unik |
| `username` | |
| `created_at` | tanggal akun dibuat |
| `followers_count`, `following_count` | |
| `bio` | boleh kosong |
| `has_profile_photo` | True/False |
| `label` | **1 = buzzer, 0 = real** (wajib untuk training) |
| `group` | opsional, ID jaringan/tim buzzer. Sangat disarankan, lihat di bawah |

`posts.csv`

| kolom | isi |
|---|---|
| `account_id`, `post_id` | |
| `created_at` | waktu posting (pakai zona waktu yang sama untuk semua) |
| `text` | isi posting, termasuk hashtag dan mention |
| `is_repost` | True/False |
| `likes`, `replies`, `reposts` | |

Kolom bisa diisi dari platform mana pun (X/Twitter, Instagram, TikTok, Facebook), selama dipetakan ke format ini. Ambil data sesuai ketentuan platform dan aturan privasi yang berlaku (mis. UU PDP).

### 2. Mendapatkan label

Ini bagian tersulit sekaligus paling menentukan. Beberapa sumber:

- **Dataset publik**: dataset bot/akun terkoordinasi dari riset akademik, atau arsip operasi informasi yang dirilis platform (mis. *transparency report*).
- **Pelabelan manual**: 2–3 orang menilai tiap akun dengan panduan yang sama, lalu pakai hasil yang disepakati. Mulai dari ±500–1.000 akun.
- **Mulai dari kasus jelas**: kumpulkan akun yang memposting template identik dalam satu kampanye yang sudah terdokumentasi (berita, laporan cek fakta), lalu cari pembanding akun real dari topik yang sama.

Penting: akun real di data training sebaiknya **membahas topik yang sama** dengan buzzernya. Kalau akun real hanya membahas kuliner sementara buzzer membahas politik, model akan belajar "politik = buzzer", bukan pola buzzer yang sebenarnya.

### 3. Kenapa kolom `group` penting

Tanpa `group`, akun dari satu tim buzzer bisa terbagi ke data latih dan data uji. Model lalu cukup menghafal template tim itu, sehingga skornya terlihat jauh lebih bagus daripada kenyataannya. Dengan `group`, `train.py` memastikan tim di data uji benar-benar baru.

### 4. Catatan saat prediksi

Fitur koordinasi dihitung terhadap **semua posting di file yang diberikan**. Hasil paling bermakna jika `posts.csv` berisi banyak akun dari topik dan rentang waktu yang sama (mis. semua akun yang memakai satu hashtag selama seminggu). Satu akun saja tanpa konteks hanya bisa dinilai dari profil dan perilakunya.

## Keterbatasan

- Buzzer terus beradaptasi (parafrase dengan AI, akun lama yang dibeli, jeda acak). Model perlu dilatih ulang berkala dengan data baru.
- Aktivis, fans, dan relawan organik bisa memposting serentak saat ada peristiwa besar. Pakai kategori *perlu ditinjau* dan tinjauan manusia.
- Ambang batas default memaksimalkan F1. Jika salah tuduh lebih merugikan daripada buzzer lolos, naikkan ambangnya.

## Struktur

```
web/app.py                        server web (FastAPI) + API JSON
web/static/                       tampilan (HTML/CSS/JS tanpa build step)
buzzer_detector/sources/          adaptor platform: X, YouTube, Instagram, Threads (API resmi),
                                  ScrapeCreators (cadangan), demo, unggah file
buzzer_detector/analyzer.py       analisis satu akun: skor, indikator, statistik grafik
buzzer_detector/features.py       ekstraksi fitur (profil, perilaku, koordinasi)
buzzer_detector/modeling.py       pelatihan model "full" (banyak akun) dan "solo" (satu akun)
buzzer_detector/check.py          cek koneksi API key
generate_synthetic.py             generator data contoh
train.py                          training dari data berlabel (+ --data-kind labeled)
predict.py                        skor banyak akun sekaligus dari CSV
tests/                            pytest (+ fixtures/ contoh respons resmi)
.github/workflows/tests.yml       CI
```
