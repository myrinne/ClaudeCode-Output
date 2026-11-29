"""Olah data Tewameter TM 300 (CK-MPA) menjadi satu workbook Excel.

Sumber: file per ulangan yang ditulis otomatis oleh CK-MPA setiap kali Save,
    C:\\ProgramData\\CK electronic\\MPA\\Data\\TM-<PersonalNo>-<yymmdd>-<ulangan>.xls
(salinan berawalan "_" identik dan diabaikan).

Aturan analisis (keputusan Vidya, 2026-11-29):
  1. Detik dengan TEWA <= 0 atau kosong dianggap artefak (tidak valid).
  2. Dari detik valid yang berurutan, pilih jendela 30 detik dengan SD TEWA
     terendah (jendela paling stabil). Detik di luar jendela dibuang, baik di
     awal maupun di akhir.
  3. Di dalam jendela, hitung rerata per blok 5 detik (6 blok); TEWL ulangan =
     rerata 6 rerata blok.
  4. Bila tidak ada 30 detik valid berurutan, pakai segmen valid terpanjang
     dan beri tanda kuning "n<30".
  5. TEWL subjek = rerata TEWL semua ulangan (biasanya 3).

Pemakaian:
  python olah_tewl.py                       # baca folder CK default
  python olah_tewl.py --map daftar.xlsx     # nama sheet dari daftar Personal No.
  python olah_tewl.py --src <folder> --out <folder>

File --map: .xlsx atau .csv; kolom 1 = Personal No., kolom 2 = nama/kode subjek
(baris pertama boleh judul kolom). Tanpa --map, sheet memakai Personal No.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import shutil
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import openpyxl
import xlrd
import xlrd.compdoc as _cd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

WINDOW = 30
BLOCK = 5
DEFAULT_SRC = Path(r"C:\ProgramData\CK electronic\MPA\Data")
DEFAULT_OUT = Path(r"C:\Users\vidya\OneDrive\Documents\PPDS Okupasi\Usulan Thesis\Data TEWL")
NAME_RE = re.compile(r"^TM-(\d+)-(\d{6})-(\d+)\.xls$", re.I)


# CK-MPA writes OLE files whose declared stream size is smaller than the real
# chain, which makes stock xlrd raise CompDocError. Follow the sector chain
# instead; the BIFF parser stops at the EOF record anyway.
def _locate_stream(self, mem, base, sat, sec_size, start_sid, expected_stream_size, qname, seen_id):
    out, sid, guard = [], start_sid, 0
    while sid >= 0 and guard < len(sat):
        start = base + sid * sec_size
        out.append(mem[start:start + sec_size])
        sid = sat[sid]
        guard += 1
    data = b"".join(out)
    return data, 0, len(data)


_cd.CompDoc._locate_stream = _locate_stream


def read_run(path: Path) -> dict:
    sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
    header = [str(h).strip().upper() for h in sh.row_values(0)]
    rows = []
    for r in range(1, sh.nrows):
        vals = sh.row_values(r)
        if all(v in ("", None) for v in vals):
            continue
        rows.append(dict(zip(header, vals)))
    return {"header": header, "rows": rows}


def analyse(tewa: list) -> dict:
    """Return window selection and block means for one run."""
    n = len(tewa)
    valid = [isinstance(v, (int, float)) and v > 0 for v in tewa]
    # contiguous valid segments as (start, end_exclusive)
    segs, i = [], 0
    while i < n:
        if valid[i]:
            j = i
            while j < n and valid[j]:
                j += 1
            segs.append((i, j))
            i = j
        else:
            i += 1
    best = None
    for a, b in segs:
        for s in range(a, b - WINDOW + 1):
            w = tewa[s:s + WINDOW]
            sd = st.stdev(w)
            if best is None or sd < best[2] - 1e-12:
                best = (s, s + WINDOW, sd)
    flag = ""
    if best is None:
        if not segs:
            return {"start": None, "end": None, "n": 0, "sd": None, "blocks": [], "tewl": None,
                    "flag": "tidak ada detik valid", "n_total": n, "n_invalid": n}
        a, b = max(segs, key=lambda x: x[1] - x[0])
        sd = st.stdev(tewa[a:b]) if b - a > 1 else 0.0
        best = (a, b, sd)
        flag = f"n<30 ({b - a} detik)"
    s, e, sd = best
    w = tewa[s:e]
    blocks = [w[k:k + BLOCK] for k in range(0, len(w), BLOCK)]
    bmeans = [st.mean(b) for b in blocks]
    return {"start": s, "end": e, "n": e - s, "sd": sd, "blocks": bmeans,
            "block_sizes": [len(b) for b in blocks], "tewl": st.mean(bmeans), "flag": flag,
            "n_total": n, "n_invalid": valid.count(False)}


def load_map(path: Path | None) -> dict:
    if not path:
        return {}
    m = {}
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        ws = openpyxl.load_workbook(path, data_only=True).active
        rows = ws.iter_rows(values_only=True)
    else:
        rows = csv.reader(path.open(encoding="utf-8-sig"))
    for row in rows:
        if not row or row[0] in (None, ""):
            continue
        key = str(row[0]).strip().split(".")[0]
        if key.isdigit() and len(row) > 1 and row[1] not in (None, ""):
            m[key] = str(row[1]).strip()
    return m


def sheet_title(label: str, used: set) -> str:
    t = re.sub(r"[\[\]:*?/\\]", "-", label)[:31] or "subjek"
    base, k = t, 2
    while t.lower() in used:
        suf = f" ({k})"
        t = base[:31 - len(suf)] + suf
        k += 1
    used.add(t.lower())
    return t


THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
F_HEAD = PatternFill("solid", fgColor="1F4E79")
F_WIN = PatternFill("solid", fgColor="E2EFDA")
F_BAD = PatternFill("solid", fgColor="F8CBAD")
F_FLAG = PatternFill("solid", fgColor="FFF2CC")
F_SUB = PatternFill("solid", fgColor="DDEBF7")
WHITE_B = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)


def head(ws, row, col, text, width=None):
    c = ws.cell(row, col, text)
    c.fill, c.font, c.border = F_HEAD, WHITE_B, BOX
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    if width:
        ws.column_dimensions[get_column_letter(col)].width = width
    return c


def write_subject(ws, pno, label, date, runs):
    """runs: list of (run_no, filename, tewa list, analysis)."""
    ws["A1"] = f"TEWL Tewameter TM 300 - {label}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = f"Personal No. {pno} | tanggal ukur {date} | jendela {WINDOW} detik paling stabil, rerata per {BLOCK} detik"
    ws["A3"] = "Hijau = detik yang dipakai; merah = artefak (TEWA <= 0); tanpa warna = dibuang."
    ws["A3"].font = Font(italic=True, color="595959")

    # --- per-second table ---
    top = 5
    head(ws, top, 1, "Detik", 7)
    maxlen = max(len(r[2]) for r in runs)
    for j, (rn, _f, _t, _a) in enumerate(runs):
        head(ws, top, 2 + j, f"Ulangan {rn}\nTEWA (g/h/m²)", 14)
    ws.row_dimensions[top].height = 30
    for i in range(maxlen):
        c = ws.cell(top + 1 + i, 1, i + 1)
        c.border, c.alignment = BOX, Alignment(horizontal="center")
        for j, (_rn, _f, tewa, a) in enumerate(runs):
            if i >= len(tewa):
                continue
            c = ws.cell(top + 1 + i, 2 + j, tewa[i])
            c.border, c.number_format = BOX, "0.0"
            if not (isinstance(tewa[i], (int, float)) and tewa[i] > 0):
                c.fill = F_BAD
            elif a["start"] is not None and a["start"] <= i < a["end"]:
                c.fill = F_WIN

    # --- per-run summary (formulas point at the green cells) ---
    sc = 3 + len(runs)  # leave one empty column
    r0 = top
    labels = ["File", "Detik terekam", "Detik artefak", "Jendela dipakai (detik)", "n detik dipakai",
              "SD jendela"] + [f"Rerata blok {k + 1}" for k in range(WINDOW // BLOCK)] + ["TEWL ulangan", "Catatan"]
    head(ws, r0, sc, "Ringkasan ulangan", 24)
    for k, lab in enumerate(labels):
        c = ws.cell(r0 + 1 + k, sc, lab)
        c.font, c.border = BOLD, BOX
    tewl_cells = []
    for j, (rn, fname, tewa, a) in enumerate(runs):
        col = sc + 1 + j
        head(ws, r0, col, f"Ulangan {rn}", 14)
        vals = [fname, a["n_total"], a["n_invalid"],
                f"{a['start'] + 1}-{a['end']}" if a["start"] is not None else "-", a["n"]]
        for k, v in enumerate(vals):
            c = ws.cell(r0 + 1 + k, col, v)
            c.border = BOX
        dcol = get_column_letter(2 + j)
        if a["start"] is not None:
            first = top + 1 + a["start"]
            last = top + a["end"]
            c = ws.cell(r0 + 6, col, f"=STDEV({dcol}{first}:{dcol}{last})")
            c.number_format, c.border = "0.00", BOX
            brow = []
            pos = first
            for k, size in enumerate(a["block_sizes"]):
                c = ws.cell(r0 + 7 + k, col, f"=AVERAGE({dcol}{pos}:{dcol}{pos + size - 1})")
                c.number_format, c.border = "0.00", BOX
                brow.append(f"{get_column_letter(col)}{r0 + 7 + k}")
                pos += size
            tr = r0 + 7 + WINDOW // BLOCK
            c = ws.cell(tr, col, f"=AVERAGE({brow[0]}:{brow[-1]})")
            c.number_format, c.border, c.font = "0.00", BOX, BOLD
            tewl_cells.append(f"{get_column_letter(col)}{tr}")
        c = ws.cell(r0 + 8 + WINDOW // BLOCK, col, a["flag"])
        c.border = BOX
        if a["flag"]:
            for k in range(len(labels)):
                ws.cell(r0 + 1 + k, col).fill = F_FLAG

    # --- subject result ---
    rr = r0 + len(labels) + 3
    ws.cell(rr, sc, "TEWL subjek (rerata ulangan)").font = BOLD
    ws.cell(rr + 1, sc, "SD antar-ulangan").font = BOLD
    ws.cell(rr + 2, sc, "CV antar-ulangan (%)").font = BOLD
    if tewl_cells:
        rng = ",".join(tewl_cells)
        c = ws.cell(rr, sc + 1, f"=AVERAGE({rng})")
        c.number_format, c.font, c.fill = "0.00", BOLD, F_SUB
        if len(tewl_cells) > 1:
            ws.cell(rr + 1, sc + 1, f"=STDEV({rng})").number_format = "0.00"
            ws.cell(rr + 2, sc + 1, f"=STDEV({rng})/AVERAGE({rng})*100").number_format = "0.0"
    ws.freeze_panes = ws.cell(top + 1, 2)
    return f"'{ws.title}'!{get_column_letter(sc + 1)}{rr}", tewl_cells


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC, help="folder data CK-MPA")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder hasil")
    ap.add_argument("--map", type=Path, help="daftar Personal No. -> nama/kode (.xlsx/.csv)")
    ap.add_argument("--from-date", help="hanya tanggal ukur >= yymmdd, mis. 261130")
    args = ap.parse_args(argv)

    files = sorted(p for p in args.src.glob("TM-*.xls") if NAME_RE.match(p.name))
    groups = defaultdict(list)
    for p in files:
        pno, ymd, rn = NAME_RE.match(p.name).groups()
        if args.from_date and ymd < args.from_date:
            continue
        groups[(pno, ymd)].append((int(rn), p))
    if not groups:
        sys.exit(f"Tidak ada file TM-*.xls di {args.src}")
    names = load_map(args.map)

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    args.out.mkdir(parents=True, exist_ok=True)
    raw_dir = args.out / f"raw-{stamp}"
    raw_dir.mkdir(exist_ok=True)
    for p in files:
        shutil.copy2(p, raw_dir / p.name)  # read-only backup of what was analysed

    wb = openpyxl.Workbook()
    summ = wb.active
    summ.title = "Ringkasan"
    used = {"ringkasan"}
    cols = ["Personal No.", "Nama/kode", "Tanggal ukur", "n ulangan", "TEWL ul. 1", "TEWL ul. 2",
            "TEWL ul. 3", "TEWL subjek", "SD", "CV (%)", "Catatan"]
    widths = [12, 22, 12, 10, 11, 11, 11, 12, 8, 8, 40]
    for k, (c, w) in enumerate(zip(cols, widths)):
        head(summ, 1, k + 1, c, w)

    row = 2
    for (pno, ymd), lst in sorted(groups.items(), key=lambda x: (x[0][1], int(x[0][0]))):
        lst.sort()
        runs, notes = [], []
        for rn, p in lst:
            data = read_run(p)
            tewa = [r.get("TEWA") for r in data["rows"]]
            a = analyse(tewa)
            runs.append((rn, p.name, tewa, a))
            if a["flag"]:
                notes.append(f"ul.{rn}: {a['flag']}")
            if a["n_invalid"]:
                notes.append(f"ul.{rn}: {a['n_invalid']} detik artefak")
        if len(runs) != 3:
            notes.append(f"{len(runs)} ulangan (bukan 3)")
        date = dt.datetime.strptime(ymd, "%y%m%d").date().isoformat()
        label = names.get(pno, pno)
        ws = wb.create_sheet(sheet_title(f"{pno} {label}" if label != pno else pno, used))
        subj_ref, tewl_cells = write_subject(ws, pno, label, date, runs)

        vals = [int(pno), label if label != pno else "", date, len(runs)]
        for k, v in enumerate(vals):
            summ.cell(row, k + 1, v).border = BOX
        for k in range(3):
            c = summ.cell(row, 5 + k, f"='{ws.title}'!{tewl_cells[k]}" if k < len(tewl_cells) else None)
            c.number_format, c.border = "0.00", BOX
        c = summ.cell(row, 8, f"={subj_ref}")
        c.number_format, c.border, c.font = "0.00", BOX, BOLD
        sd_ref = subj_ref.rsplit("!", 1)
        col_letter = re.match(r"([A-Z]+)(\d+)", sd_ref[1])
        base_col, base_row = col_letter.group(1), int(col_letter.group(2))
        for k, off in enumerate((1, 2)):
            c = summ.cell(row, 9 + k, f"=IF(ISNUMBER({sd_ref[0]}!{base_col}{base_row + off}),{sd_ref[0]}!{base_col}{base_row + off},\"\")")
            c.number_format, c.border = ("0.00" if k == 0 else "0.0"), BOX
        c = summ.cell(row, 11, "; ".join(notes))
        c.border = BOX
        if notes:
            for k in range(len(cols)):
                summ.cell(row, k + 1).fill = F_FLAG
        row += 1

    summ.freeze_panes = "C2"
    summ.cell(row + 1, 1, f"Diolah {dt.datetime.now():%Y-%m-%d %H:%M} dari {args.src} "
                          f"(salinan mentah: {raw_dir.name}). Aturan: jendela {WINDOW} detik dengan SD terendah "
                          f"dari detik valid (TEWA > 0), rerata per blok {BLOCK} detik, TEWL ulangan = rerata blok, "
                          f"TEWL subjek = rerata ulangan. Kuning = perlu dicek.").font = Font(italic=True, color="595959")
    out = args.out / f"TEWL_olah_{stamp}.xlsx"
    wb.save(out)
    print(f"{len(groups)} subjek, {sum(len(v) for v in groups.values())} ulangan -> {out}")
    print(f"Salinan file mentah: {raw_dir}")
    return out


if __name__ == "__main__":
    main()
