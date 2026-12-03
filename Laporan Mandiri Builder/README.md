# Laporan Mandiri Builder

Stase Magang Mandiri PPDS Sp.Ok FKUI (RSCM, mulai 30.11.2026).

1. **Laporan mingguan** (sekarang): satu slide planner 5 hari dari template Canva `Senin.pptx`.
2. **Laporan akhir magang mandiri** (nanti): docx dengan format seperti contoh laporan Citra Tanti
   (RSUP Fatmawati) dan Analia Levina (RSCM). Data mingguan yang sama dipakai untuk Lampiran Timeline.

> Repo ini **publik**. JSON mingguan, template, dan pptx hasil disimpan di
> `OneDrive/Documents/PPDS Okupasi/Stase Mandiri/Laporan Mingguan/`, tidak di-commit.

## Laporan mingguan

```
python -P "Laporan Mandiri Builder/build_mingguan.py" "<folder>/minggu_1.json"
```

Hasil tersimpan di samping JSON. Untuk minggu berikutnya: salin `minggu_1.json` menjadi `minggu_2.json`,
ganti `minggu`, `output`, tanggal, footer, dan isi `hari`.

| Kunci | Isi |
|---|---|
| `template` | Template asli (relatif ke JSON). Selalu pakai template asli, bukan hasil minggu lalu. |
| `output` | Nama file pptx hasil. |
| `minggu`, `judul`, `subjudul`, `nama` | Teks header. |
| `footer` | 3 teks pita bawah (kiri, tengah, kanan). |
| `hari` | Tepat 5 entri Senin–Jumat: `hari`, `tanggal`, `blok`. |
| `blok` | Daftar `{"label": "Individu" / "Komunitas" / "Orientasi" / null, "isi": ["kegiatan", ...]}`. `blok: []` = kartu kosong. |

Isi tiap hari ditulis sebagai satu kotak teks yang mengalir (label oranye, kegiatan tebal). Bila teks
terlalu panjang, font diperkecil otomatis sampai 62%; skrip mencetak catatan hari yang dikecilkan.
Font template (Inter) tidak terpasang di laptop ini, jadi PowerPoint memakai font pengganti.
