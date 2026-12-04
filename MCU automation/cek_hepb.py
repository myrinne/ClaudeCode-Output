"""
CEK HEP B — baca riwayat Anti-HBs / HBsAg per pegawai dari EHR (READ-ONLY)
==========================================================================

Untuk crosscheck respons vaksin Hepatitis B (tugas stase industri dr. Vidya,
2026-12-01). TIDAK menulis, mengisi, atau meng-approve apa pun di EHR -- hanya
mencari pasien, membaca Daftar Kunjungan, membuka SETIAP kunjungan MCU Pegawai
(bukan cuma yang terbaru), dan membaca baris lab yang namanya mengandung "HBs".

Navigasi memakai fungsi yang sama dengan pipeline MCU (fase0_buka_pasien.py):
Chrome debug port 9222, sudah login EHR.

Hasil mentah: satu JSON per NRM di folder --out (default: folder Mandiri di
OneDrive, BUKAN repo ini -- repo publik, data pasien tidak boleh masuk git).
NRM yang sudah punya JSON dilewati (bisa dilanjutkan kalau terhenti). NRM yang
gagal dicatat di JSON-nya dengan status "gagal" dan TIDAK diulang otomatis;
jalankan lagi dengan --ulang <NRM> kalau dr. Vidya minta.

Cara pakai (dari dalam folder MCU automation):
    python cek_hepb.py --dari 200 --sampai 300            # semua No 200-300
    python cek_hepb.py --dari 200 --sampai 300 --maks 3   # uji coba 3 pegawai
    python cek_hepb.py --ulang 402-27-24                  # ulangi 1 NRM
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

import openpyxl
from playwright.async_api import async_playwright

from fase0_buka_pasien import (
    sambung, cari_pasien, parse_tanggal_id,
    URL_DAFTAR_KUNJUNGAN_LENGKAP,
)
from fase1_baca import buka_tab_kesimpulan

MANDIRI = Path(r"C:\Users\vidya\OneDrive\Documents\PPDS Okupasi\Bahan Kuliah"
               r"\Kuliah Prodi Semester 4-6 - Stase Industri\Mandiri")
OUT_DEFAULT = MANDIRI / "Crosscheck HepB - data EHR"
# Excel input & hasil dipindah dr. Vidya ke folder data (2026-12-04)
EXCEL_DEFAULT = OUT_DEFAULT / "Crosscheck Hep B 200-300.xlsx"

KOLOM_TAHUN_VAKSIN = {12: 2020, 13: 2021, 14: 2022, 15: 2023, 16: 2024, 17: 2025}


def baca_excel(path, dari, sampai):
    """Baris pegawai dengan kolom No di [dari, sampai]."""
    ws = openpyxl.load_workbook(path, data_only=True).active
    out = []
    for r in ws.iter_rows(min_row=3, values_only=True):
        no = r[0]
        if not isinstance(no, int) or not (dari <= no <= sampai):
            continue
        out.append({
            "no": no, "nama": r[1], "nip": str(r[2] or "").lstrip("'"),
            "nrm": str(r[3]).strip(),
            "vaksin_per_tahun": {th: r[ci] for ci, th in KOLOM_TAHUN_VAKSIN.items() if r[ci]},
            "excel_tgl_lab": str(r[7]) if r[7] is not None else None,
            "excel_antihbs": r[8], "excel_hbsag": r[9], "rekomendasi_excel": r[23],
        })
    return out


async def baca_semua_kunjungan(page):
    """Semua baris Daftar Kunjungan (show_more=100), termasuk non-MCU, dengan
    seluruh teks sel -- dipakai juga untuk mencari kunjungan vaksin."""
    await page.goto(URL_DAFTAR_KUNJUNGAN_LENGKAP)
    await page.wait_for_load_state("networkidle")
    return await page.evaluate('''() => {
        const out = [];
        for (const tr of document.querySelectorAll('tr')) {
            const tds = tr.querySelectorAll('td');
            if (tds.length < 6) continue;
            const a = tds[0].querySelector('a');
            if (!a) continue;
            const m = (a.getAttribute('href') || '').match(/adm_id=(\\d+)/);
            if (!m) continue;
            out.push({
                tanggal: a.textContent.trim(), adm_id: m[1],
                pembayaran: tds[2].textContent.trim(),
                unit_dept: tds[3].textContent.trim(),
                sel: Array.from(tds).map(td => td.textContent.trim().replace(/\\s+/g, ' ')),
            });
        }
        return out;
    }''')


async def baca_hbs_di_form(frame):
    """Semua baris lab bernama *HBs* di Ringkasan Lab form MCU yang terbuka,
    beserta judul/tanggal panel (div._divtanggal: 'KODE : tanggal : JUDUL')."""
    return await frame.evaluate('''() => {
        const root = document.querySelector('#ipx_FNDx0000000577') || document;
        const out = [];
        for (const tbl of root.querySelectorAll('table.labtbl')) {
            const rows = tbl.querySelectorAll('tr');
            if (!rows.length) continue;
            const header = Array.from(rows[0].querySelectorAll('td,th'))
                .map(c => c.textContent.trim().toLowerCase());
            const iNama = header.indexOf('nama test');
            if (iNama < 0) continue;
            const iHasil = header.indexOf('hasil'), iFlag = header.indexOf('flag'),
                  iSat = header.indexOf('satuan'), iRuj = header.indexOf('nilai rujukan'),
                  iCat = header.indexOf('catatan');
            const wrap = tbl.parentElement && tbl.parentElement.parentElement;
            const dt = wrap ? wrap.querySelector(':scope > div._divtanggal') : null;
            const panel = dt ? dt.textContent.trim().replace(/\\s+/g, ' ') : '';
            for (const tr of Array.from(rows).slice(1)) {
                const v = Array.from(tr.querySelectorAll('td,th')).map(c => c.textContent.trim());
                const nama = v[iNama] || '';
                if (!/hbs/i.test(nama)) continue;
                const g = i => (i >= 0 && i < v.length) ? v[i] : '';
                out.push({nama_test: nama, hasil: g(iHasil), flag: g(iFlag), satuan: g(iSat),
                          rujukan: g(iRuj), catatan: g(iCat), panel: panel});
            }
        }
        return out;
    }''')


async def render_form_cepat(page, mpi_pid, adm_id):
    """Seperti fase0.render_form_klinis, tapi sub-visit langsung dilewati.

    Kunjungan berlabel 'MCU Pegawai' yang sebenarnya sub-visit (mis. 'Vaksin
    Hepatitis B Bulan Ke 6') tidak pernah punya link 'Medical Check Up
    Pegawai'; form MCU asli punya link itu sejak detik pertama, lalu isi
    form-nya baru ter-render ~8 detik kemudian (dicek 2026-12-01, NRM
    394-17-01 adm 25 vs 26). Jadi: tunggu link itu maks 4 detik; kalau tidak
    ada -> sub-visit, lewati (dulu menunggu 20 detik penuh per sub-visit).
    Return (ok, label_kunjungan)."""
    url = (f"http://ehr.rscm.co.id/ehr/index.php?XP_formmedicalpegawai_menu=0"
           f"&patient_id={mpi_pid}&admission_id={adm_id}")
    await page.goto(url)
    await asyncio.sleep(1.5)
    if "FORMULIR MEDICAL CHECK UP" not in await page.inner_text("body"):
        return False, ["(bukan FORMULIR MEDICAL CHECK UP)"]

    async def label_xlnk():
        return await page.evaluate('''() => Array.from(document.querySelectorAll('span.xlnk'))
            .map(s => s.textContent.trim()).filter(Boolean)''')

    tab = None
    for _ in range(4):
        tab = await page.query_selector('span.xlnk:has-text("Medical Check Up Pegawai")')
        if tab:
            break
        await asyncio.sleep(1)
    if tab is None:
        label = [x for x in await label_xlnk() if x not in ("Medical Check Up", "Hospital Admission")]
        return False, label
    await tab.click()
    for _ in range(20):
        await asyncio.sleep(1)
        if "Tanda Vital" in await label_xlnk():
            return True, []
    return False, ["(form MCU tidak selesai ter-render dalam 20 detik)"]


def tanggal_panel(panel):
    """'LAB123 : 01-09-2026 08:00 : IMUNOSEROLOGI' -> '2026-09-01' kalau bisa."""
    m = re.search(r'(\d{1,2})[-/](\d{1,2})[-/](\d{4})', panel)
    if m:
        d, mo, y = map(int, m.groups())
        try:
            return datetime(y, mo, d).date().isoformat()
        except ValueError:
            pass
    m = re.search(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})', panel)
    if m:
        y, mo, d = map(int, m.groups())
        try:
            return datetime(y, mo, d).date().isoformat()
        except ValueError:
            pass
    m = re.search(r'(\d{1,2}\s+\w+\s+\d{4})', panel)
    if m:
        dt = parse_tanggal_id(m.group(1) + " 00:00")
        if dt:
            return dt.date().isoformat()
    return None


def tahun_vaksin(peg):
    return sorted(int(t) for t in (peg.get("vaksin_per_tahun") or {}))


async def proses_nrm(page, peg, pasca_vaksin=False):
    """pasca_vaksin (dr. Vidya 2026-12-03, demi kecepatan): pegawai tanpa
    vaksin di Excel tidak dibuka di EHR sama sekali; yang ada vaksinnya hanya
    dibuka MCU-nya dari tahun vaksin pertama s.d. tahun vaksin terakhir + 1."""
    hasil = {**peg, "waktu_baca": datetime.now().isoformat(timespec="seconds"),
             "status": None, "detail": "", "kunjungan": [], "mcu": [],
             "mode": "pasca_vaksin" if pasca_vaksin else "lengkap"}
    th = tahun_vaksin(peg)
    if pasca_vaksin and not th:
        hasil.update(status="ok", detail="Tanpa riwayat vaksin di Excel -- EHR tidak dibuka (mode pasca-vaksin).")
        return hasil
    mpi_pid, nama_ehr, err = await cari_pasien(page, peg["nrm"])
    if err:
        hasil.update(status="gagal", detail=err)
        return hasil
    hasil["nama_ehr"] = nama_ehr

    kunjungan = await baca_semua_kunjungan(page)
    hasil["kunjungan"] = kunjungan
    mcu = [k for k in kunjungan
           if k["pembayaran"] == "MCU Pegawai" and k["unit_dept"] == "Medical Check Up"]
    if not mcu:
        hasil.update(status="gagal", detail="Tidak ada kunjungan MCU Pegawai/Medical Check Up.")
        return hasil
    if pasca_vaksin:
        def tahun_kunj(k):
            dt = parse_tanggal_id(k["tanggal"])
            return dt.year if dt else None
        mcu = [k for k in mcu if tahun_kunj(k) is not None and th[0] <= tahun_kunj(k) <= th[-1] + 1]
        if not mcu:
            hasil.update(status="ok", detail=f"Tidak ada kunjungan MCU di {th[0]}-{th[-1] + 1}.")
            return hasil

    for k in mcu:
        entri = {"tanggal_kunjungan": k["tanggal"], "adm_id": k["adm_id"],
                 "form_ok": False, "hbs": []}
        ok, label = await render_form_cepat(page, mpi_pid, k["adm_id"])
        entri["form_ok"] = ok
        entri["label_kunjungan"] = label
        if ok:
            frame = await buka_tab_kesimpulan(page)
            entri["hbs"] = await baca_hbs_di_form(frame)
            for h in entri["hbs"]:
                h["tanggal_lab"] = tanggal_panel(h["panel"])
        hasil["mcu"].append(entri)

    hasil["status"] = "ok"
    n_hbs = sum(len(e["hbs"]) for e in hasil["mcu"])
    hasil["detail"] = f"{len(mcu)} kunjungan MCU dibuka, {n_hbs} baris HBs terbaca."
    return hasil


def nama_file(nrm):
    return re.sub(r'[^0-9A-Za-z-]', '_', nrm) + ".json"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--excel", default=str(EXCEL_DEFAULT))
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--dari", type=int, default=200)
    ap.add_argument("--sampai", type=int, default=300)
    ap.add_argument("--maks", type=int, default=None, help="batasi jumlah pegawai (uji coba)")
    ap.add_argument("--ulang", nargs="*", default=[], help="NRM yang dibaca ulang walau sudah ada JSON")
    ap.add_argument("--pasca-vaksin", action="store_true",
                    help="lebih cepat: lewati pegawai tanpa vaksin, buka MCU tahun vaksin s.d. +1 saja")
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pegawai = baca_excel(a.excel, a.dari, a.sampai)
    if a.ulang:
        pegawai = [p for p in pegawai if p["nrm"] in a.ulang]
    else:
        pegawai = [p for p in pegawai if not (out / nama_file(p["nrm"])).exists()]
    if a.maks:
        pegawai = pegawai[:a.maks]
    print(f"{len(pegawai)} pegawai akan dibaca -> {out}")

    async with async_playwright() as p:
        browser, page, err = await sambung(p)
        if err:
            print(err)
            return
        for i, peg in enumerate(pegawai, 1):
            print(f"[{i}/{len(pegawai)}] No {peg['no']} {peg['nrm']} ...", end=" ", flush=True)
            try:
                h = await proses_nrm(page, peg, a.pasca_vaksin)
            except Exception as e:
                h = {**peg, "status": "gagal", "detail": f"Exception: {e}", "mcu": [], "kunjungan": []}
            (out / nama_file(peg["nrm"])).write_text(
                json.dumps(h, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            print(f"{h['status']}: {h['detail']}")


if __name__ == "__main__":
    asyncio.run(main())
