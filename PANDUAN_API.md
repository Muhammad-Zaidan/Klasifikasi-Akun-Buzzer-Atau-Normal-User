# Panduan mendapatkan API key

Web ini membaca data lewat **API resmi** tiap platform. Jika API resmi tidak tersedia atau gagal, web memakai **jasa scraping (ScrapeCreators)** sebagai cadangan. Isi key yang kamu punya ke file `.env`. Key yang kosong otomatis dilewati.

```bash
cp .env.example .env      # lalu buka .env dan isi key-nya
```

| Platform | Jalur resmi | Biaya | Batasan penting |
|---|---|---|---|
| YouTube | YouTube Data API v3 | Gratis (10.000 unit/hari) | Cukup untuk ratusan analisis per hari |
| X / Twitter | X API v2 | **Berbayar** untuk membaca tweet | Paket gratis tidak cukup |
| Instagram | Instagram Business Discovery | Gratis | **Hanya bisa membaca akun bisnis/kreator.** Akun pribadi → cadangan scraping |
| Threads | Threads API (profile discovery) | Gratis | Profil publik dengan ≥ 100 follower; izin perlu persetujuan Meta |
| TikTok | (API resmi hanya untuk peneliti) | – | Lewat cadangan scraping |
| Semua | ScrapeCreators (cadangan) | Berbayar per kredit | Bertentangan dengan ketentuan layanan sebagian platform; bisa berhenti berfungsi sewaktu-waktu |

> Saran urutan: mulai dari **YouTube** (gratis, paling mudah) dan **ScrapeCreators** (satu key untuk TikTok + cadangan semua platform). Tambahkan yang lain kemudian.

---

## 1. YouTube Data API v3 (gratis)

1. Buka <https://console.cloud.google.com/> dan login.
2. Buat project baru (menu atas → **New Project**).
3. Menu **APIs & Services → Library**, cari **YouTube Data API v3**, klik **Enable**.
4. Menu **APIs & Services → Credentials → Create credentials → API key**.
5. (Disarankan) Klik key tersebut → **API restrictions → Restrict key → YouTube Data API v3**.
6. Isi di `.env`:
   ```
   YOUTUBE_API_KEY=AIza...
   ```

Satu analisis memakai sekitar 3–9 unit kuota (1 untuk channel, 1 per 50 video untuk daftar, 1 per 50 video untuk statistik).

Key dikirim lewat header `X-goog-api-key`, bukan di URL, sehingga tidak ikut tercatat di log server. Jika key dibatasi per *HTTP referrer* atau per alamat IP di Google Cloud, sesuaikan batasannya dengan server tempat web dijalankan. Pembatasan per API (langkah 5) tetap disarankan.

## 2. X / Twitter API v2 (berbayar)

1. Buka <https://developer.x.com/> dan daftar akun developer.
2. Buat **Project** dan **App** di Developer Portal.
3. Pilih paket yang mengizinkan **membaca tweet pengguna** dan **pencarian tweet** (cek harga terbaru di halaman *Products/Pricing* X, karena sering berubah).
4. Di halaman App → **Keys and tokens** → salin **Bearer Token**.
5. Isi di `.env`:
   ```
   X_BEARER_TOKEN=AAAA...
   X_COORDINATION_CHECK=1
   ```

`X_COORDINATION_CHECK=1` mengaktifkan fitur terkuat: mencari teks yang sama persis di akun lain (maksimal 5 pencarian per analisis, data 7 hari terakhir). Matikan (`0`) jika ingin menghemat kuota.

## 3. Instagram Business Discovery (gratis, khusus akun bisnis/kreator)

Kamu butuh **akun Instagram profesional (bisnis/kreator) milikmu sendiri** yang tersambung ke **Facebook Page**. Akun itu dipakai sebagai "pintu" untuk membaca akun bisnis/kreator lain.

1. Ubah akun Instagram-mu menjadi akun profesional (Pengaturan → Jenis akun) dan sambungkan ke Facebook Page.
2. Buka <https://developers.facebook.com/> → **My Apps → Create App** (pilih jenis *Business*).
3. Tambahkan produk **Instagram** (*Instagram API with Facebook Login*).
4. Buka **Graph API Explorer** (<https://developers.facebook.com/tools/explorer/>), pilih app-mu, lalu minta izin: `instagram_basic`, `pages_show_list`, `pages_read_engagement`, `business_management`. Klik **Generate Access Token**.
5. Ubah token menjadi *long-lived* (berlaku ±60 hari) lewat **Access Token Debugger → Extend Access Token**.
6. Cari `IG_USER_ID`: di Graph API Explorer jalankan
   `me/accounts?fields=name,instagram_business_account`
   lalu salin angka `instagram_business_account.id`.
7. Isi di `.env`:
   ```
   IG_ACCESS_TOKEN=EAAG...
   IG_USER_ID=1784...
   ```

Catatan:
- Token long-lived kedaluwarsa ±60 hari. Ulangi langkah 4–5 bila muncul pesan "token tidak valid atau kedaluwarsa".
- Instagram tidak memberikan tanggal pembuatan akun, jadi fitur "umur akun" ditandai *tidak tersedia*.
- Untuk akun **pribadi**, web otomatis beralih ke ScrapeCreators (jika key-nya diisi).

## 4. Threads API (gratis, perlu persetujuan izin)

1. Di <https://developers.facebook.com/> buat app baru dengan use case **Access the Threads API**.
2. Tambahkan izin `threads_basic` dan `threads_profile_discovery`.
   - Selama app masih *development mode*, izin hanya berlaku untuk akun yang terdaftar sebagai tester.
   - Untuk membaca profil publik mana pun, `threads_profile_discovery` perlu lolos **App Review** Meta.
3. Buat user access token (lewat alur OAuth Threads atau *User Token Generator* di dashboard app), lalu tukar menjadi long-lived token (±60 hari).
4. Isi di `.env`:
   ```
   THREADS_ACCESS_TOKEN=THAA...
   ```

Threads API tidak memberikan tanggal pembuatan akun, jumlah following, maupun like per posting. Fitur-fitur itu ditandai *tidak tersedia* dan model menyesuaikan.

## 5. ScrapeCreators (cadangan berbayar: TikTok + semua platform)

1. Daftar di <https://scrapecreators.com/> dan beli kredit.
2. Salin API key dari dashboard.
3. Isi di `.env`:
   ```
   SCRAPECREATORS_API_KEY=...
   ```

Satu analisis memakai sekitar 2–5 kredit (1 profil + 1–4 halaman posting).

Batasan data scraping per platform (dari dokumentasi ScrapeCreators):

| Platform | Yang didapat | Dampak pada analisis |
|---|---|---|
| TikTok | Video terbaru (diurutkan `latest`), beberapa halaman | Lengkap, kecuali jumlah repost |
| Instagram | Posting terbaru, beberapa halaman | Tanggal pembuatan akun tidak tersedia |
| X | **Hanya ±100 tweet terpopuler**, bukan yang terbaru | Frekuensi posting, jarak antar-posting, burst, dan rasio retweet **tidak dinilai**; tingkat keyakinan diturunkan. Pakai X API resmi untuk hasil terbaik |
| Threads | Hanya ±20–30 posting terakhir | Keyakinan lebih rendah karena sampel kecil |
| YouTube | Video terbaru, beberapa halaman | Waktu unggah tepat jika tersedia; jika hanya "2 minggu lalu", analisis jam aktif dimatikan |

Posting yang disematkan (*pinned*) tidak ikut dihitung karena biasanya jauh lebih lama dan merusak statistik jarak antar-posting.

Arti pesan kesalahan yang mungkin muncul:

- **Akun privat**: postingan tidak bisa dibaca dari sumber mana pun. Web langsung berhenti, tanpa membuang kredit ke sumber lain.
- **Akun dibatasi usia / dibatasi / tidak tersedia** (Instagram): akun ada, tetapi tidak bisa dibaca tanpa login.
- **Kredit habis**: isi ulang kredit di dasbor ScrapeCreators.
- **SCRAPECREATORS_API_KEY ditolak**: periksa kembali key-nya.
- Gangguan sementara di server (HTTP 5xx, timeout, koneksi putus) dicoba ulang otomatis hingga 2 kali sebelum dilaporkan.

> ⚠️ Mengambil data dengan scraping bertentangan dengan ketentuan layanan sebagian platform (mis. Instagram, TikTok, X). Gunakan dengan pertimbangan sendiri, hanya untuk akun publik, dan perhatikan UU PDP.

---

## Setelah key diisi: cek koneksi

```bash
python -m buzzer_detector.check
```

Contoh keluaran:

```
  [OK ] YouTube      YouTube Data API             @youtube: 50 posting, data profil: follower, tgl dibuat, bio; ...
  [GAGAL] Instagram  Instagram Graph API          auth: Token Instagram Graph API tidak valid atau kedaluwarsa.
  [ - ] Threads      Threads API                  belum diisi
```

Setiap sumber dicek sendiri-sendiri (tanpa fallback), jadi terlihat jelas mana yang sudah berfungsi.

**Jika ada yang gagal atau "0 posting":**

```bash
python -m buzzer_detector.check --platform tiktok --save-raw
```

Respons mentah tersimpan di folder `debug_raw/` (token sudah disamarkan). Bentuk respons jasa scraping kadang berubah. Kirimkan isi folder itu untuk perbaikan cepat, atau sesuaikan jalur endpoint tanpa mengubah kode lewat `SCRAPECREATORS_ENDPOINTS` di `.env`.
