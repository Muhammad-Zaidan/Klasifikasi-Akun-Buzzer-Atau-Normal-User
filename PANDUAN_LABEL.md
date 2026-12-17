# Panduan melabeli akun (TikTok dan Instagram)

Isi `data/akun_berlabel.csv`, satu baris per akun. Folder `data/` tidak ikut ke GitHub. Biarkan begitu, karena isinya dugaan tentang orang sungguhan.

| Kolom | Isi |
|---|---|
| `platform` | `tiktok` atau `instagram` |
| `username` | tanpa `@` |
| `label` | `1` = buzzer, `0` = normal. Kosongkan bila ragu; baris kosong tidak dipakai |
| `group` | nama tim/kampanye yang sama, mis. `kampanye_a`. Untuk akun normal, isi dengan username-nya |
| `bukti` | tautan atau alasan singkat |
| `penilai` | inisial yang melabeli |

Contoh (bukan akun sungguhan):

```csv
platform,username,label,group,bukti,penilai
tiktok,contoh_buzzer_01,1,kampanye_a,caption sama persis dengan 6 akun lain di hari yang sama,MZ
instagram,contoh_normal_01,0,contoh_normal_01,membahas topik yang sama dan membalas komentar,MZ
```

## Kapan diberi label 1

Harus ada **bukti koordinasi**, ditambah minimal satu ciri pendukung.

- Bukti koordinasi: caption atau video yang sama muncul di beberapa akun dalam waktu berdekatan, atau akun disebut dalam laporan cek fakta, berita, atau laporan transparansi platform.
- Ciri pendukung: hampir semua posting mendorong satu isu, akun baru aktif menjelang kampanye, atau identitasnya tidak jelas.

**Bukan bukti:** pandangan politiknya, sering posting, follower sedikit, atau username berangka. Jangan memilih label dari skor aplikasi ini, karena model hanya akan belajar dari kesalahannya sendiri.

## Kapan diberi label 0

Akun yang jelas pemiliknya dan tidak menunjukkan koordinasi. Campurkan:

- pengguna biasa yang membahas **topik yang sama** dengan buzzernya (paling penting);
- media, merek, lembaga, dan tokoh publik, karena jenis inilah yang salah ditandai saat pengujian.

## Aturan kerja

1. Dua orang melabeli terpisah. Pakai hanya akun yang labelnya sama.
2. Hanya akun publik. Lewati akun privat dan akun yang tampaknya milik anak di bawah umur.
3. Usahakan buzzer berasal dari banyak tim berbeda, bukan satu tim besar.
4. Seimbangkan TikTok dan Instagram di kedua label. Kalau buzzernya hanya dari TikTok, model akan belajar mengenali platformnya.

## Jumlah dan kredit

| Tahap | Akun | Kredit ScrapeCreators (±5 per akun) |
|---|---|---|
| Uji alur | 8 (4 buzzer, 4 normal) | ±40 |
| Model awal | 500 | ±2.500 |
| Lebih baik | 1.000 | ±5.000 |

Tahap uji alur hanya membuktikan prosesnya jalan. Hasilnya belum boleh dipakai untuk menilai akun.
