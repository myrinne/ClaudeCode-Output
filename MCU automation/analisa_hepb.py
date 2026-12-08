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


def sama_dengan_excel(kode, rek_excel):
    """Bandingkan kode rekomendasi crosscheck dengan kolom Rekomendasi Excel input."""
    x = str(rek_excel or "").lower()
    excel = "1x" if ("booster" in x or "1x" in x) else "3x" if "3x" in x else None
    if excel is None or kode == "-":
        return "-"
    return "Ya" if kode == excel else "TIDAK"


def riwayat_kaya(rs, kunci):
    """Riwayat hasil sebagai rich text: hasil kunci tebal berwarna, sisanya biasa."""
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    if not rs:
        return "-"
    bagian = []
    for i, r in enumerate(rs):
        teks = fmt_ahbs(r) + ("\n" if i < len(rs) - 1 else "")
        warna = kunci.get(id(r))
        bagian.append(TextBlock(InlineFont(b=True, color=warna), teks) if warna else teks)
    return CellRichText(*bagian) if any(not isinstance(b, str) for b in bagian) else "".join(bagian)


def tulis_sheet(ws, header, baris, lebar):
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for b in baris:
        ws.append(b)
    for i, w in enumerate(lebar, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(OUT_DEFAULT))
    ap.add_argument("--hasil", default=str(HASIL_DEFAULT))
    ap.add_argument("--dari", type=int, default=200, help="No pegawai pertama yang dimasukkan")
    ap.add_argument("--sampai", type=int, default=300, help="No pegawai terakhir yang dimasukkan")
    a = ap.parse_args()

    data = [json.loads(p.read_text(encoding="utf-8")) for p in Path(a.data).glob("*.json")]
    data = [d for d in data if a.dari <= d["no"] <= a.sampai]
    data.sort(key=lambda d: d["no"])
    hasil = [(d, analisa(d)) for d in data]

    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan"
    baris = []
    for d, h in hasil:
        ahbs_tl = riwayat_kaya([r for r in h["lab"] if r["jenis"] == "Anti-HBs"], h["kunci"])
        hbsag_tl = riwayat_kaya([r for r in h["lab"] if r["jenis"] == "HBsAg"], h["kunci"])
        baris.append([
            d["no"], d["nama"], d["nrm"],
            ", ".join(f"{t}: {n}x" for t, n in sorted(h["vaksin"].items())) or "-",
            h["total_dosis"] or 0,
            ahbs_tl, hbsag_tl, h["maks_pasca"], h["kategori"],
            h["rekomendasi"], h["dasar"], d.get("rekomendasi_excel"),
            sama_dengan_excel(h["kode"], d.get("rekomendasi_excel")),
            "\n".join(h["catatan"]),
        ])
    tulis_sheet(ws, ["No", "Nama", "MRN", "Vaksin per tahun (Excel)", "Total dosis",
                     "Riwayat Anti-HBs (tanggal: hasil) - hasil kunci berwarna",
                     "Riwayat HBsAg", "Anti-HBs tertinggi pasca-vaksin", "Kategori",
                     "Rekomendasi (crosscheck)", "Dasar rekomendasi (hasil kunci)",
                     "Rekomendasi (Excel)", "Sesuai Excel?", "Catatan"],
                baris, [6, 28, 12, 20, 7, 30, 24, 10, 30, 34, 48, 12, 9, 40])
    for row in ws.iter_rows(min_row=2):
        warna = WARNA.get(row[8].value)
        if warna:
            row[8].fill = PatternFill("solid", fgColor=warna)
            row[9].fill = PatternFill("solid", fgColor=warna)
        if row[12].value == "TIDAK":
            row[12].fill = PatternFill("solid", fgColor="F8CBAD")
            row[12].font = Font(bold=True)

    wsA = wb.create_sheet("Aturan Rekomendasi", 1)
    tulis_sheet(wsA, ["Kondisi", "Rekomendasi", "Alasan"],
                [list(a) for a in ATURAN_REKOMENDASI], [38, 48, 90])
    wsA.append([])
    wsA.append(["Penanda warna di kolom Riwayat Anti-HBs / HBsAg:"])
    for teks, warna in (("Hijau tebal = hasil >=10 yang membuktikan respons", HIJAU),
                        ("Merah tebal = hasil pasca-vaksin <10 (bukti tidak merespons) atau HBsAg reaktif", MERAH),
                        ("Oranye tebal = hasil <10 di luar jendela pasca-vaksin (belum bisa disimpulkan)", ORANYE)):
        wsA.append([teks])
        wsA.cell(wsA.max_row, 1).font = Font(bold=True, color=warna)
    wsA.append([])
    wsA.append(["'Rekomendasi (Excel)' berasal dari Excel input, bukan dari crosscheck. "
                "'Sesuai Excel?' = TIDAK menandai baris yang rekomendasinya berbeda."])
    wsA.append(["Rujukan: ACIP/CDC, Immunization of Health-Care Personnel (MMWR 2013;62 RR-10) dan "
                "rekomendasi vaksinasi Hepatitis B ACIP 2018 (MMWR 2018;67 RR-1). Tahun vaksin dari Excel; "
                "jendela pasca-vaksin = tahun vaksin / tahun berikutnya; ambang respons anti-HBs >=10 mIU/mL."])

    ws2 = wb.create_sheet("Per Vaksinasi")
    baris = [[d["no"], d["nama"], d["nrm"], v["tahun"], v["dosis"],
              v["sebelum"], v["pasca"], v["naik"]]
             for d, h in hasil for v in h["per_vaksin"]]
    tulis_sheet(ws2, ["No", "Nama", "MRN", "Tahun vaksin", "Dosis",
                      "Anti-HBs terakhir sebelum", "Anti-HBs tahun itu / tahun berikutnya",
                      "Naik >=10?"], baris, [6, 30, 12, 10, 7, 22, 45, 16])

    ws3 = wb.create_sheet("Semua Hasil Lab")
    baris = [[d["no"], d["nama"], d["nrm"], str(r["tanggal"] or "?"), r["jenis"], r["teks"],
              r["sumber"], r["panel"]] for d, h in hasil for r in h["lab"]]
    tulis_sheet(ws3, ["No", "Nama", "MRN", "Tanggal", "Pemeriksaan", "Hasil", "Sumber", "Panel EHR"],
                baris, [6, 30, 12, 12, 10, 18, 26, 50])

    ws4 = wb.create_sheet("Rekap")
    from collections import Counter
    rekap = Counter(h["kategori"] for _, h in hasil)
    tulis_sheet(ws4, ["Kategori", "Jumlah"], [[k, rekap.get(k, 0)] for k in WARNA], [55, 10])
    ws4.append(["Total", len(hasil)])
    ws4.append([])
    ws4.append([f"Dibuat {datetime.now():%Y-%m-%d %H:%M}. Ambang naik = Anti-HBs >=10 mIU/mL. "
                "Pasca-vaksin = MCU tahun vaksin / tahun berikutnya (tahun vaksin dari Excel). "
                "1 seri = 3 dosis."])

    wb.save(a.hasil)
    print(f"{len(hasil)} pegawai -> {a.hasil}")
    for k in WARNA:
        if rekap.get(k):
            print(f"  {rekap[k]:3d}  {k}")


if __name__ == "__main__":
    main()
