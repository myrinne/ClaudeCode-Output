"""
ANALISA HEP B — susun Excel hasil crosscheck respons vaksin Hepatitis B dari
JSON per-NRM hasil cek_hepb.py. Tidak menyentuh EHR sama sekali.

Aturan (disetujui dr. Vidya, 2026-12-01):
- "Naik" = Anti-HBs >= 10 mIU/mL.
- Vaksinasi hanya dari TAHUN di Excel (tanggal per dosis tidak dicari di EHR,
  keputusan dr. Vidya 2026-12-01). Hasil pasca-vaksin = MCU di tahun vaksin itu
  atau tahun berikutnya; di luar itu -> tidak dapat disimpulkan (titer bisa
  sudah turun pada responder).
- Seri: 3 dosis = 1 seri. Total >=6 dosis tanpa pernah >=10 -> gagal 2 seri.
- HBsAg reaktif dipisah: masalah infeksi, bukan respons vaksin.

Cara pakai:
    python analisa_hepb.py               # baca JSON di folder default, tulis Excel
    python analisa_hepb.py --data <folder> --hasil <file.xlsx>
"""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from cek_hepb import MANDIRI, OUT_DEFAULT
from fase0_buka_pasien import BULAN_ID

AMBANG = 10.0
HASIL_DEFAULT = OUT_DEFAULT / "Hasil Crosscheck Hep B No 200-300.xlsx"

KAT_HBSAG = "HBsAg reaktif (infeksi, bukan soal vaksin)"
KAT_RESPONDER = "Responder (pernah >=10 pasca-vaksin)"
KAT_NR2 = "Curiga non-responder - gagal >=2 seri"
KAT_NR1 = "Curiga non-responder - gagal 1 seri"
KAT_SERI_KURANG = "Anti-HBs tetap <10, seri belum lengkap (<3 dosis tercatat)"
KAT_TDS = "Tidak dapat disimpulkan"
KAT_TANPA_VAKSIN = "Tidak ada riwayat vaksin di data"
KAT_GAGAL = "Gagal dibaca dari EHR"

WARNA = {KAT_HBSAG: "F4B183", KAT_RESPONDER: "C6EFCE", KAT_NR2: "FF9999", KAT_NR1: "FFC7CE",
         KAT_SERI_KURANG: "FFEB9C", KAT_TDS: "D9D9D9", KAT_TANPA_VAKSIN: "FFFFFF", KAT_GAGAL: "BFBFBF"}


def parse_tanggal(s):
    """Terima '2026-09-01', '2026-09-01 00:00:00', '28 Juli 2026', '8 Juli 2026 08:37'."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        return date(*map(int, m.groups()))
    m = re.match(r'(\d{1,2})\s+(\w+)\s+(\d{4})', s)
    if m and m.group(2).lower() in BULAN_ID:
        return date(int(m.group(3)), BULAN_ID[m.group(2).lower()], int(m.group(1)))
    return None


def angka_antihbs(hasil):
    """'< 2.0' -> (2.0, '<'); '>1000' -> (1000, '>'); '15.3' -> (15.3, ''); else (None, '')."""
    if hasil is None:
        return None, ""
    s = str(hasil).replace(",", ".").strip()
    m = re.search(r'([<>]=?)?\s*(\d+(?:\.\d+)?)', s)
    if not m:
        return None, ""
    return float(m.group(2)), (m.group(1) or "")


def status_hbsag(hasil):
    s = str(hasil or "").lower()
    if s.strip() in ("", "*", "-"):  # '*' = spesimen tidak sesuai (pemeriksaan batal)
        return None
    if "non" in s or "negatif" in s:
        return "non-reaktif"
    if "reaktif" in s or "positif" in s:
        return "REAKTIF"
    return "tidak terbaca"


def jumlah_dosis(v):
    m = re.search(r'(\d+)', str(v or ""))
    return int(m.group(1)) if m else 0


def kumpulkan_lab(d):
    """List hasil {tanggal, jenis, teks, nilai, sumber} terurut, tanpa duplikat."""
    hasil, sudah = [], set()
    for e in d.get("mcu", []):
        tgl_kunj = parse_tanggal(e.get("tanggal_kunjungan"))
        for h in e.get("hbs", []):
            jenis = "HBsAg" if "hbsag" in h["nama_test"].lower().replace(" ", "") else "Anti-HBs"
            tgl = parse_tanggal(h.get("tanggal_lab")) or tgl_kunj
            kunci = (tgl, jenis, h["hasil"])
            if kunci in sudah:
                continue
            sudah.add(kunci)
            hasil.append({"tanggal": tgl, "jenis": jenis, "teks": h["hasil"],
                          "sumber": f"EHR MCU {e.get('tanggal_kunjungan')}",
                          "panel": h.get("panel", "")})
    # Hasil terbaru di Excel dr. Vidya -- dipakai kalau EHR belum punya tanggal itu
    tgl_x = parse_tanggal(d.get("excel_tgl_lab"))
    for jenis, teks in (("Anti-HBs", d.get("excel_antihbs")), ("HBsAg", d.get("excel_hbsag"))):
        if teks is None or "belum" in str(teks).lower():
            continue
        if any(r["jenis"] == jenis and r["tanggal"] == tgl_x for r in hasil):
            continue
        hasil.append({"tanggal": tgl_x, "jenis": jenis, "teks": teks, "sumber": "Excel (terbaru)", "panel": ""})
    for r in hasil:
        if r["jenis"] == "Anti-HBs":
            r["nilai"], r["tanda"] = angka_antihbs(r["teks"])
        else:
            r["nilai"], r["tanda"] = None, ""
    hasil.sort(key=lambda r: (r["tanggal"] or date.min, r["jenis"]))
    return hasil


def fmt_ahbs(r):
    return f"{r['tanggal'] or '?'}: {r['teks']}"


def analisa(d):
    lab = kumpulkan_lab(d)
    ahbs = [r for r in lab if r["jenis"] == "Anti-HBs" and r["nilai"] is not None]
    hbsag = [r for r in lab if r["jenis"] == "HBsAg"]
    vaksin = {int(t): jumlah_dosis(v) for t, v in (d.get("vaksin_per_tahun") or {}).items()}
    vaksin = {t: n for t, n in vaksin.items() if n}
    total = sum(vaksin.values())
    catatan = []

    per_vaksin = []
    for th in sorted(vaksin):
        sebelum = [r for r in ahbs if r["tanggal"] and r["tanggal"].year < th]
        pasca = [r for r in ahbs if r["tanggal"] and th <= r["tanggal"].year <= th + 1]
        naik = any(r["nilai"] >= AMBANG and r["tanda"] != "<" for r in pasca)
        per_vaksin.append({
            "tahun": th, "dosis": vaksin[th],
            "sebelum": fmt_ahbs(sebelum[-1]) if sebelum else "-",
            "pasca": "; ".join(fmt_ahbs(r) for r in pasca) or "tidak ada MCU/anti-HBs",
            "naik": ("YA (>=10)" if naik else "TIDAK (<10)") if pasca else "tidak dapat dinilai",
        })

    pos = lambda r: r["nilai"] >= AMBANG and r["tanda"] != "<"

    if d.get("status") != "ok":
        kat = KAT_GAGAL
        catatan.append(d.get("detail", ""))
    elif any(r["teks"] and status_hbsag(r["teks"]) == "REAKTIF" for r in hbsag):
        kat = KAT_HBSAG
    elif not vaksin:
        kat = KAT_TANPA_VAKSIN
        if any(pos(r) for r in ahbs):
            catatan.append("Pernah anti-HBs >=10 walau tidak ada riwayat vaksin di data")
    else:
        th_awal, th_akhir = min(vaksin), max(vaksin)
        pasca_semua = [r for r in ahbs if r["tanggal"] and r["tanggal"].year >= th_awal]
        if any(pos(r) for r in ahbs if r["tanggal"] and r["tanggal"].year < th_awal):
            catatan.append("Sudah >=10 SEBELUM vaksinasi tercatat")
        if any(pos(r) for r in pasca_semua):
            kat = KAT_RESPONDER
            pertama = next(r for r in pasca_semua if pos(r))
            if pertama["tanggal"].year == th_awal:
                catatan.append("Hasil >=10 pertama di tahun yang sama dgn vaksin pertama "
                               "(urutan vaksin vs MCU tidak pasti)")
            if ahbs and not pos(ahbs[-1]):
                catatan.append(f"Titer terakhir turun lagi <10 ({fmt_ahbs(ahbs[-1])})")
        else:
            # Hasil dalam jendela vaksin terakhir: tahun itu / tahun berikutnya.
            jendela = [r for r in ahbs if r["tanggal"] and th_akhir <= r["tanggal"].year <= th_akhir + 1]
            if not jendela:
                kat = KAT_TDS
                catatan.append("Tidak ada anti-HBs dalam jendela pasca vaksin terakhir "
                               f"({th_akhir}-{th_akhir + 1})")
            elif all(r["tanggal"].year == th_akhir for r in jendela):
                # Satu-satunya hasil dalam jendela ada di tahun yang sama dgn
                # vaksin terakhir -> bisa saja diperiksa SEBELUM dosis itu.
                catatan.append(f"Hasil dalam jendela hanya di {th_akhir} (tahun yang sama dgn vaksin "
                               "terakhir) -- bisa jadi diperiksa sebelum dosis; cek manual")
                kat = KAT_NR2 if total >= 6 else KAT_NR1 if total >= 3 else KAT_SERI_KURANG
            elif total >= 6:
                kat = KAT_NR2
            elif total >= 3:
                kat = KAT_NR1
            else:
                kat = KAT_SERI_KURANG

    if any(status_hbsag(r["teks"]) == "tidak terbaca" for r in hbsag):
        catatan.append("Ada HBsAg yang tidak terbaca reaktif/non-reaktif -- cek manual")
    mcu_tanpa_form = [e["tanggal_kunjungan"] for e in d.get("mcu", []) if not e.get("form_ok")]
    if mcu_tanpa_form:
        # Biasanya sub-visit (mis. kunjungan vaksin) berlabel MCU Pegawai --
        # dr. Vidya tidak perlu rinciannya, cukup jumlah.
        catatan.append(f"{len(mcu_tanpa_form)} kunjungan berlabel MCU tanpa form MCU (dilewati)")

    rek, kode, dasar, kunci = rekomendasi(kat, ahbs, hbsag, vaksin, total, pos)
    return {"lab": lab, "per_vaksin": per_vaksin, "kategori": kat, "catatan": catatan,
            "total_dosis": total, "vaksin": vaksin,
            "rekomendasi": rek, "kode": kode, "dasar": dasar, "kunci": kunci,
            "maks_pasca": max((r["nilai"] for r in ahbs
                               if vaksin and r["tanggal"] and r["tanggal"].year >= min(vaksin)), default=None)}


# Warna penanda hasil kunci (dr. Vidya 2026-12-08: "highlight hasil yang menunjukkan
# mengapa rekomendasi 3x / 1x / non-responder").
HIJAU, MERAH, ORANYE = "00843A", "C00000", "C65911"

ATURAN_REKOMENDASI = [
    ("HBsAg reaktif", "Tidak divaksin dulu: ulang HBsAg, rujuk Sp.PD-KGEH",
     "HBsAg reaktif = sudah terpapar virus Hepatitis B; vaksin tidak bermanfaat (aturan MCU RSCM)."),
    ("Responder (pernah >=10 pasca-vaksin)", "Booster 1x",
     "Pernah anti-HBs >=10 setelah vaksin = sudah terbukti responder. Titer boleh turun <10 (non-reaktif), "
     "tetapi memori imun tetap: saat terpajan anti-HBs naik cepat (respons anamnestik). ACIP/CDC tidak "
     "mewajibkan booster rutin pada nakes imunokompeten (kecuali hemodialisis/imunokompromais); "
     "Booster 1x tetap diberikan sesuai program RSCM (keputusan dr. Vidya 2026-12-08)."),
    ("Tanpa riwayat vaksin, pernah anti-HBs >=10", "Booster 1x",
     "Kekebalan pernah terbentuk (vaksin lama tidak tercatat / infeksi lampau) -> cukup booster."),
    ("Tanpa riwayat vaksin, anti-HBs selalu <10", "Vaksinasi 3x (0-1-6 bulan)",
     "Belum pernah terbukti kebal dan tidak ada riwayat vaksin -> seri primer lengkap."),
    ("Seri belum lengkap (<3 dosis tercatat)",
     "Booster 1x dulu, cek anti-HBs 1-2 bln; bila <10 lengkapi seri",
     "Keputusan dr. Vidya 2026-12-08: booster 1x dulu. Bila setelahnya anti-HBs >=10 = responder; bila <10, "
     "lengkapi sisa dosis (ACIP: seri yang terputus dilanjutkan, tidak diulang dari awal)."),
    ("Curiga non-responder - gagal 1 seri", "Ulang 1 seri (3x), cek anti-HBs 1-2 bln setelah dosis ke-3",
     ">=3 dosis tetapi anti-HBs pasca-vaksin <10 -> beri seri kedua sebelum dinyatakan non-responder."),
    ("Curiga non-responder - gagal >=2 seri", "Non-responder: hentikan vaksinasi; cek HBsAg + anti-HBc; "
     "edukasi PEP (HBIG) bila terpajan",
     ">=6 dosis (2 seri) dan anti-HBs pasca-vaksin tidak pernah >=10 -> non-responder (ACIP)."),
    ("Tidak dapat disimpulkan", "Booster 1x (challenge dose), cek anti-HBs 1-2 bln; bila <10 lanjut 2 dosis",
     "Pernah vaksin tetapi tidak ada MCU di tahun vaksin/tahun berikutnya: anti-HBs <10 sekarang belum bisa "
     "membedakan titer yang turun (responder) dari non-respons. Satu dosis lalu cek ulang memisahkan keduanya."),
]


def rekomendasi(kat, ahbs, hbsag, vaksin, total, pos):
    """Return (rekomendasi, kode 3x/1x/.., dasar dengan nilai kunci, kunci {id(hasil): warna})."""
    kunci = {}
    daftar = lambda rs: ", ".join(f"{r['tanggal'] or '?'}: {r['teks']}" for r in rs)
    pasca = [r for r in ahbs if vaksin and r["tanggal"] and r["tanggal"].year >= min(vaksin)]
    if kat == KAT_GAGAL:
        return "-", "-", "Data EHR gagal dibaca", kunci
    if kat == KAT_HBSAG:
        reaktif = [r for r in hbsag if status_hbsag(r["teks"]) == "REAKTIF"]
        for r in reaktif:
            kunci[id(r)] = MERAH
        lain = [r for r in hbsag if status_hbsag(r["teks"]) == "non-reaktif"]
        ekor = f"; {len(lain)} hasil lain non-reaktif -> konfirmasi ulang" if lain else ""
        return (ATURAN_REKOMENDASI[0][1], "Rujuk", f"HBsAg REAKTIF ({daftar(reaktif)}){ekor}", kunci)
    if kat == KAT_TANPA_VAKSIN:
        positif = [r for r in ahbs if pos(r)]
        if positif:
            for r in positif:
                kunci[id(r)] = HIJAU
            return (ATURAN_REKOMENDASI[2][1], "1x",
                    f"Tanpa riwayat vaksin di data, tetapi pernah anti-HBs >=10 ({daftar(positif)})", kunci)
        if not ahbs:
            return ATURAN_REKOMENDASI[3][1], "3x", "Tanpa riwayat vaksin; anti-HBs belum pernah diperiksa", kunci
        kunci[id(ahbs[-1])] = MERAH
        return (ATURAN_REKOMENDASI[3][1], "3x",
                f"Tanpa riwayat vaksin; anti-HBs selalu <10 (terakhir {daftar(ahbs[-1:])})", kunci)
    if kat == KAT_RESPONDER:
        positif = [r for r in pasca if pos(r)]
        for r in positif:
            kunci[id(r)] = HIJAU
        akhir = f"; titer terakhir {daftar(ahbs[-1:])}" if ahbs and not pos(ahbs[-1]) else ""
        return (ATURAN_REKOMENDASI[1][1], "1x",
                f"Pernah >=10 setelah vaksin ({daftar(positif)}) -> responder{akhir}", kunci)
    for r in pasca:
        kunci[id(r)] = ORANYE if kat == KAT_TDS else MERAH
    if kat == KAT_SERI_KURANG:
        return (ATURAN_REKOMENDASI[4][1], "1x",
                f"Baru {total} dosis tercatat; anti-HBs pasca-vaksin <10 ({daftar(pasca) or '-'})", kunci)
    if kat == KAT_NR1:
        return (ATURAN_REKOMENDASI[5][1], "3x",
                f"{total} dosis (1 seri); anti-HBs pasca-vaksin tidak pernah >=10 ({daftar(pasca)})", kunci)
    if kat == KAT_NR2:
        return (ATURAN_REKOMENDASI[6][1], "Stop",
                f"{total} dosis (>=2 seri); anti-HBs pasca-vaksin tidak pernah >=10 ({daftar(pasca)})", kunci)
    # KAT_TDS
    if not pasca and ahbs:
        kunci[id(ahbs[-1])] = ORANYE
    return (ATURAN_REKOMENDASI[7][1], "1x",
            f"{total} dosis, tidak ada MCU di tahun vaksin/tahun berikutnya; anti-HBs "
            f"{daftar(pasca or ahbs[-1:]) or 'belum ada'} (<10)", kunci)


# ---------------------------------------------------------------------------
# Tampilan untuk orang awam (dr. Vidya 2026-12-18: "intinya rekomendasi final
# saja, tidak usah ada rekomendasi excel sebelumnya, mudah dimengerti orang awam").
# ---------------------------------------------------------------------------
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

# status, warna, rekomendasi (bahasa awam)
AWAM = {
    "hbsag": ("Perlu pemeriksaan lanjut", "F4B183",
              "Jangan divaksin dulu. Ulang tes HBsAg dan periksa ke dokter spesialis penyakit dalam "
              "(konsultan hati)."),
    "responder": ("Sudah kebal", "C6EFCE", "Suntik booster 1 kali."),
    "pernah_kebal": ("Pernah kebal", "C6EFCE", "Suntik booster 1 kali."),
    "belum_kebal": ("Belum kebal", "FFEB9C", "Vaksin lengkap 3 kali: bulan ke-0, ke-1, dan ke-6."),
    "seri_kurang": ("Vaksin belum lengkap", "FFEB9C",
                    "Suntik booster 1 kali, lalu cek antibodi (anti-HBs) 1-2 bulan kemudian. "
                    "Bila masih di bawah 10, lengkapi sisa suntikan."),
    "tds": ("Belum dapat dipastikan", "DDEBF7",
            "Suntik booster 1 kali, lalu cek antibodi (anti-HBs) 1-2 bulan kemudian. "
            "Bila masih di bawah 10, tambah 2 suntikan lagi."),
    "nr1": ("Belum merespons vaksin", "FFC7CE",
            "Ulang vaksin 3 kali (1 seri), lalu cek antibodi (anti-HBs) 1-2 bulan setelah suntikan ketiga."),
    "nr2": ("Tidak merespons vaksin (non-responder)", "FF9999",
            "Hentikan vaksin. Periksa HBsAg dan anti-HBc. Bila tertusuk jarum atau terkena darah pasien, "
            "segera lapor agar diberi HBIG (antibodi siap pakai)."),
    "gagal": ("Data tidak terbaca", "BFBFBF", "Cek manual di rekam medis."),
}
URUTAN_STATUS = ["responder", "pernah_kebal", "seri_kurang", "tds", "belum_kebal", "nr1", "nr2", "hbsag", "gagal"]


def tgl_awam(t):
    return f"{t.day} {BLN[t.month - 1]} {t.year}" if t else "tanggal ?"


def kali(n):
    return f"{n} kali"


def versi_awam(h):
    """Return (kunci AWAM, penjelasan bahasa awam) untuk satu pegawai."""
    kat, total = h["kategori"], h["total_dosis"]
    if kat == KAT_GAGAL:
        return "gagal", "Data pegawai ini tidak berhasil dibaca dari rekam medis elektronik."
    if kat == KAT_HBSAG:
        return "hbsag", ("Ada hasil tes HBsAg yang reaktif (positif), artinya kemungkinan pernah/sedang terinfeksi "
                         "virus Hepatitis B. Vaksin tidak bermanfaat bila sudah terinfeksi, jadi hasil ini perlu "
                         "dipastikan dulu (hasil HBsAg lainnya negatif).")
    if kat == KAT_TANPA_VAKSIN:
        if h["kode"] == "1x":
            return "pernah_kebal", ("Tidak ada catatan vaksin, tetapi antibodi pernah mencapai 10 atau lebih "
                                    "(mungkin dari vaksin lama yang tidak tercatat). Cukup diperkuat dengan booster.")
        if not any(r["jenis"] == "Anti-HBs" and r["nilai"] is not None for r in h["lab"]):
            return "belum_kebal", "Tidak ada catatan vaksin dan antibodi (anti-HBs) belum pernah diperiksa."
        return "belum_kebal", ("Tidak ada catatan vaksin dan antibodi belum pernah mencapai batas kebal (10). "
                               "Perlu vaksin dari awal.")
    if kat == KAT_RESPONDER:
        return "responder", ("Setelah vaksin, antibodi pernah mencapai 10 atau lebih: tubuh sudah merespons vaksin. "
                             "Walau angkanya sekarang bisa turun, tubuh tetap \"ingat\" dan akan membuat antibodi "
                             "dengan cepat bila terpapar. Booster 1 kali diberikan sesuai program rumah sakit.")
    if kat == KAT_SERI_KURANG:
        return "seri_kurang", (f"Baru {kali(total)} suntik (seharusnya 3 kali) dan antibodi setelah vaksin belum "
                               "mencapai 10.")
    if kat == KAT_NR1:
        return "nr1", (f"Sudah {kali(total)} suntik (1 seri lengkap), tetapi antibodi tidak pernah mencapai 10. "
                       "Perlu 1 seri lagi sebelum dinyatakan tidak merespons vaksin.")
    if kat == KAT_NR2:
        return "nr2", (f"Sudah {kali(total)} suntik (2 seri atau lebih) dan antibodi tidak pernah mencapai 10. "
                       "Vaksin tambahan tidak akan membantu; perlindungan bila terpapar memakai HBIG.")
    return "tds", (f"Sudah {kali(total)} suntik, tetapi tidak ada pemeriksaan antibodi di tahun vaksin atau "
                   "tahun sesudahnya, jadi belum diketahui apakah tubuh sempat merespons. Booster 1 kali lalu "
                   "cek ulang akan menjawabnya.")


def catatan_awam(h, manual):
    """Catatan teknis analisa -> kalimat awam; catatan teknis kecil dibuang."""
    out = []
    for c in h["catatan"]:
        if c.startswith("Titer terakhir turun"):
            out.append("Antibodi terakhir sudah turun di bawah 10 (wajar pada orang yang sudah kebal).")
        elif c.startswith("Sudah >=10 SEBELUM"):
            out.append("Antibodi sudah 10 atau lebih sebelum vaksin yang tercatat.")
        elif c.startswith("Hasil >=10 pertama di tahun yang sama"):
            out.append("Vaksin dan pemeriksaan ada di tahun yang sama; urutannya tidak pasti.")
        elif c.startswith("Hasil dalam jendela hanya"):
            out.append("Perlu dicek manual: satu-satunya hasil setelah vaksin ada di tahun yang sama dengan "
                       "vaksin, mungkin diperiksa sebelum disuntik.")
        elif c.startswith("Ada HBsAg yang tidak terbaca"):
            out.append("Ada hasil HBsAg yang tidak jelas; perlu dicek manual.")
    if manual:
        out.append(f"Catatan dr. Vidya: {manual}")
    return "\n".join(out)


def riwayat_vaksin_awam(vaksin):
    return "\n".join(f"{t}: {kali(n)}" for t, n in sorted(vaksin.items())) or "Tidak ada catatan"


def hasil_awam(r):
    if r["jenis"] != "Anti-HBs":
        s = status_hbsag(r["teks"])
        arti = {"REAKTIF": "REAKTIF / positif", "non-reaktif": "negatif"}.get(s, "tidak jelas")
        return f"{tgl_awam(r['tanggal'])}: {arti}"
    if r["nilai"] is None:
        return f"{tgl_awam(r['tanggal'])}: {r['teks']} (tidak terbaca)"
    arti = "cukup, 10 atau lebih" if r["nilai"] >= AMBANG and r["tanda"] != "<" else "di bawah 10"
    # Hanya angka: teks lab seperti "14.9 REAKTIF" mudah dikira HBsAg positif oleh orang awam.
    angka = f"{r['nilai']:g}".replace(".", ",")
    return f"{tgl_awam(r['tanggal'])}: {r['tanda']}{angka} ({arti})"


def riwayat_kaya(rs, kunci):
    """Riwayat hasil sebagai rich text: hasil penentu tebal berwarna, sisanya biasa."""
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    if not rs:
        return "Belum pernah diperiksa"
    bagian = []
    for i, r in enumerate(rs):
        teks = hasil_awam(r) + ("\n" if i < len(rs) - 1 else "")
        warna = kunci.get(id(r))
        bagian.append(TextBlock(InlineFont(b=True, color=warna), teks) if warna else teks)
    return CellRichText(*bagian) if any(not isinstance(b, str) for b in bagian) else "".join(bagian)


def tulis_sheet(ws, header, baris, lebar, beku="A2"):
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for b in baris:
        ws.append(b)
    for i, w in enumerate(lebar, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = beku
    ws.auto_filter.ref = ws.dimensions


def baca_catatan_manual(folder):
    """catatan_manual.json di folder data: {"107": "teks"} -- catatan tangan dr. Vidya
    yang harus ikut saat Excel dibuat ulang. Disimpan di OneDrive (data pasien)."""
    p = Path(folder) / "catatan_manual.json"
    return {int(k): v for k, v in json.loads(p.read_text(encoding="utf-8")).items()} if p.exists() else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(OUT_DEFAULT))
    ap.add_argument("--hasil", default=str(HASIL_DEFAULT))
    ap.add_argument("--dari", type=int, default=200, help="No pegawai pertama yang dimasukkan")
    ap.add_argument("--sampai", type=int, default=300, help="No pegawai terakhir yang dimasukkan")
    a = ap.parse_args()

    data = [json.loads(p.read_text(encoding="utf-8")) for p in Path(a.data).glob("*.json")
            if p.name != "catatan_manual.json"]
    data = [d for d in data if a.dari <= d["no"] <= a.sampai]
    data.sort(key=lambda d: d["no"])
    manual = baca_catatan_manual(a.data)
    hasil = [(d, analisa(d)) for d in data]

    wb = Workbook()
    ws = wb.active
    ws.title = "Rekomendasi Final"
    baris, status_per_baris = [], []
    for d, h in hasil:
        st, penjelasan = versi_awam(h)
        status_per_baris.append(st)
        baris.append([
            d["no"], d["nama"], d["nrm"], AWAM[st][0], AWAM[st][2], penjelasan,
            riwayat_vaksin_awam(h["vaksin"]),
            riwayat_kaya([r for r in h["lab"] if r["jenis"] == "Anti-HBs"], h["kunci"]),
            riwayat_kaya([r for r in h["lab"] if r["jenis"] == "HBsAg"], h["kunci"]),
            catatan_awam(h, manual.get(d["no"])),
        ])
    tulis_sheet(ws, ["No", "Nama", "No. RM", "Status", "Rekomendasi (yang perlu dilakukan)", "Penjelasan",
                     "Riwayat vaksin Hep B", "Hasil antibodi Anti-HBs\n(hasil penentu ditebalkan berwarna)",
                     "Hasil HBsAg", "Catatan"],
                baris, [6, 28, 12, 20, 40, 55, 14, 34, 24, 34], beku="D2")
    ws.row_dimensions[1].height = 32
    for row, st in zip(ws.iter_rows(min_row=2), status_per_baris):
        isi = PatternFill("solid", fgColor=AWAM[st][1])
        for c in (row[3], row[4]):
            c.fill = isi
            c.font = Font(bold=True)

    # Rekap jumlah per status
    from collections import Counter
    rekap = Counter(status_per_baris)
    wsR = wb.create_sheet("Rekap", 1)
    tulis_sheet(wsR, ["Status", "Rekomendasi", "Jumlah orang"],
                [[AWAM[k][0], AWAM[k][2], rekap[k]] for k in URUTAN_STATUS if rekap.get(k)], [36, 70, 14])
    for row in wsR.iter_rows(min_row=2):
        st = next(k for k in URUTAN_STATUS if AWAM[k][0] == row[0].value)
        row[0].fill = PatternFill("solid", fgColor=AWAM[st][1])
        row[0].font = Font(bold=True)
    wsR.append(["Total", "", len(hasil)])
    wsR.cell(wsR.max_row, 1).font = Font(bold=True)
    wsR.cell(wsR.max_row, 3).font = Font(bold=True)

    # Cara membaca (glosarium awam)
    wsC = wb.create_sheet("Cara Membaca", 2)
    wsC.column_dimensions["A"].width = 30
    wsC.column_dimensions["B"].width = 100
    isi = [
        ("CARA MEMBACA HASIL", None),
        ("Hepatitis B", "Penyakit hati karena virus yang menular lewat darah dan cairan tubuh. Petugas kesehatan "
                        "berisiko tertular, misalnya karena tertusuk jarum."),
        ("Anti-HBs", "Antibodi (zat kekebalan) terhadap Hepatitis B. Angka 10 atau lebih (mIU/mL) berarti tubuh "
                     "sudah membentuk kekebalan. Di bawah 10 berarti belum terbukti kebal."),
        ("HBsAg", "Tes untuk mencari virus Hepatitis B di darah. Negatif (non-reaktif) = tidak ditemukan virus. "
                  "Reaktif (positif) = kemungkinan terinfeksi, perlu diperiksa dokter."),
        ("Anti-HBc", "Tes tanda pernah terinfeksi Hepatitis B (dipakai pada yang tidak merespons vaksin)."),
        ("1 seri vaksin", "3 kali suntik: bulan ke-0, ke-1, dan ke-6."),
        ("Booster", "1 kali suntik tambahan untuk memperkuat kekebalan."),
        ("Non-responder", "Orang yang sudah divaksin 2 seri (6 kali suntik) tetapi antibodinya tetap di bawah 10. "
                          "Vaksin tambahan tidak membantu; bila terpapar darah, diberi HBIG."),
        ("HBIG", "Suntikan antibodi siap pakai untuk perlindungan segera setelah terpapar (mis. tertusuk jarum)."),
        ("", ""),
        ("ARTI WARNA HASIL ANTI-HBs", None),
        ("Hijau tebal", "Hasil 10 atau lebih yang membuktikan tubuh merespons vaksin."),
        ("Merah tebal", "Hasil setelah vaksin yang masih di bawah 10 (bukti belum merespons), atau HBsAg reaktif."),
        ("Oranye tebal", "Hasil di bawah 10 yang diperiksa terlalu lama setelah vaksin, jadi belum bisa disimpulkan."),
        ("", ""),
        ("ARTI STATUS", None),
    ] + [(AWAM[k][0], AWAM[k][2]) for k in URUTAN_STATUS if k != "gagal"] + [
        ("", ""),
        ("DASAR (untuk tenaga kesehatan)", None),
        ("Sumber data", "Tahun vaksin dari Excel program vaksinasi; hasil lab dari rekam medis elektronik MCU "
                        "pegawai RSCM (hanya dibaca, tidak diubah)."),
        ("Cara menilai", "Respons dinilai dari anti-HBs pada MCU di tahun vaksin atau tahun berikutnya; ambang "
                         ">=10 mIU/mL; 1 seri = 3 dosis."),
        ("Rujukan", "ACIP/CDC: Immunization of Health-Care Personnel (MMWR 2013;62 RR-10) dan Prevention of "
                    "Hepatitis B Virus Infection in the United States (MMWR 2018;67 RR-1)."),
    ]
    warna_teks = {"Hijau tebal": HIJAU, "Merah tebal": MERAH, "Oranye tebal": ORANYE}
    warna_status = {AWAM[k][0]: AWAM[k][1] for k in AWAM}
    for kiri, kanan in isi:
        wsC.append([kiri, kanan])
        r = wsC.max_row
        a_, b_ = wsC.cell(r, 1), wsC.cell(r, 2)
        b_.alignment = Alignment(wrap_text=True, vertical="top")
        a_.alignment = Alignment(wrap_text=True, vertical="top")
        if kanan is None:
            a_.font = Font(bold=True, size=12, color="1F4E78")
        elif kiri in warna_teks:
            a_.font = Font(bold=True, color=warna_teks[kiri])
        elif kiri in warna_status:
            a_.fill = PatternFill("solid", fgColor=warna_status[kiri])
            a_.font = Font(bold=True)
        elif kiri:
            a_.font = Font(bold=True)

    # Data lengkap lab (rujukan, bila ingin melihat semua hasil)
    ws3 = wb.create_sheet("Data Lengkap Lab")
    baris = [[d["no"], d["nama"], d["nrm"], tgl_awam(r["tanggal"]), r["jenis"], r["teks"], r["sumber"]]
             for d, h in hasil for r in h["lab"]]
    tulis_sheet(ws3, ["No", "Nama", "No. RM", "Tanggal", "Pemeriksaan", "Hasil", "Sumber"],
                baris, [6, 30, 12, 14, 12, 18, 30])

    wb.save(a.hasil)
    print(f"{len(hasil)} pegawai -> {a.hasil}")
    for k in URUTAN_STATUS:
        if rekap.get(k):
            print(f"  {rekap[k]:3d}  {AWAM[k][0]}")


if __name__ == "__main__":
    main()
