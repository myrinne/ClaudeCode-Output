"""Field log sheets (Word, A4 landscape) for the WBGT + PM2.5 rounds on 30 Nov and 2 Dec 2026.
Schedule = vault 'Projects/Tesis - WBGT TEWL H2O2/Jadwal hari H.md' (revisi 29 Nov: 3 blocks by zone working hours).
Run: python build_lembar_wbgt.py  ->  Lembar Catat WBGT dan PM2.5 - Hari H.docx"""
from pathlib import Path
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = Path(__file__).resolve().parent / 'Lembar Catat WBGT dan PM2.5 - Hari H.docx'

NAME = {'E1': 'E1 Masak utama (ruang besar, titik 1)', 'E2': 'E2 Masak selingan (ruang besar, titik 2)',
        'E3': 'E3 Dapur susu/enteral', 'E4': 'E4 Pemorsian, penyajian, pencucian (ruang besar, titik 3)',
        'E5': 'E5 Persiapan sayur', 'E6': 'E6 Persiapan daging', 'E7': 'E7 Penerimaan bahan',
        'E8': 'E8 Administrasi gizi', 'G': 'Gudang bahan kering (tambahan)',
        'RP': 'Ruang pengawas (tambahan)'}
times = []
h, m = 5, 5
for _ in range(33):
    times.append(f'{h:02d}.{m:02d}')
    m += 26
    h, m = h + m // 60, m % 60
DAYS = [
    ('Hari 1', 'Senin, 30 November 2026', 'E1',
     ['E1', 'E2', 'E3', 'E4', 'E5', 'E6', 'E7'] * 2 + ['G', 'E8', 'E1', 'E2', 'E3', 'E4', 'E1', 'E8']
     + ['E2', 'E3', 'E4', 'E1'] * 2 + ['E2', 'E3', 'E4']),
    ('Hari 2', 'Rabu, 2 Desember 2026', 'E7',
     ['E7', 'E6', 'E5', 'E4', 'E3', 'E2', 'E1'] * 2 + ['G', 'E8', 'E4', 'E3', 'E2', 'E1', 'E4', 'E8']
     + ['E3', 'E2', 'E1', 'E4'] * 2 + ['E3', 'E2', 'E1']),
]
# Revisi Hari 2 (1 Des 2026, setelah Hari 1): E5-E7 baru mulai ±06.00, jadi E1 -> E3 -> E2 -> E4 dulu;
# penerimaan (E7) kosong >= 10.30 -> slot itu ke gudang bahan kering; tambah ruang pengawas (seperti E8);
# dapur susu (E3) kosong >= 18.00.
DAY2_REV = ('Hari 2', 'Rabu, 2 Desember 2026', 'E1',
            # A: E1-E4 2x, E5-E7 2x (2nd round E7 first so it stays before 10.30)
            ['E1', 'E3', 'E2', 'E4', 'E5', 'E6', 'E7', 'E1', 'E3', 'E2', 'E4', 'E7', 'E5', 'E6']
            # B: gudang 1x, E8 2x, pengawas 1x, E1-E4 1x
            + ['G', 'E8', 'RP', 'E1', 'E3', 'E2', 'E4', 'E8']
            # C: E1-E4 + pengawas 2x, one rest slot; E3 last read before 18.00
            + ['E1', 'E3', 'E2', 'E4', 'RP', '-', 'E1', 'E3', 'E2', 'E4', 'RP'])
if '--hari2' in __import__('sys').argv:
    DAYS = [DAY2_REV]
    OUT = OUT.with_name('Lembar Catat WBGT dan PM2.5 - Hari 2 (revisi 1 Des).docx')
assert all(len(d[3]) == 33 for d in DAYS)
BLOCKS = [('Blok A · 05.05–10.43', 0, 14), ('Blok B · 11.09–14.11', 14, 22), ('Blok C · 14.37–18.57', 22, 33)]


def add_min(t, n):
    h, m = map(int, t.split('.'))
    m += n
    return f'{h + m // 60:02d}.{m % 60:02d}'
COLS = [('Jam\nrencana', 1.5), ('Titik', 4.4), ('Jam\npasang', 1.4), ('Baca\nke-', 1.0), ('Jam\nbaca', 1.4),
        ('Ta\n°C', 1.5), ('RH\n%', 1.5), ('Tnwb\n°C', 1.5), ('Tg\n°C', 1.5), ('WBGT\nindoor °C', 1.8),
        ('PM2,5\nµg/m³', 1.6), ('Kondisi saat baca (centang)', 6.6), ('Paraf', 1.2)]
HEAD_FILL, BLOCK_FILL, SLOT_FILL = '6C202D', 'F3E3E6', 'FAF6F0'


def shade(cell, hexc):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement('w:shd')
    sh.set(qn('w:val'), 'clear'); sh.set(qn('w:color'), 'auto'); sh.set(qn('w:fill'), hexc)
    tcPr.append(sh)


def write(cell, text, size=8, bold=False, color=None, align=WD_ALIGN_PARAGRAPH.CENTER):
    cell.text = ''
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
    for i, line in enumerate(text.split('\n')):
        if i:
            p.add_run().add_break()
        r = p.add_run(line)
        r.font.size = Pt(size); r.bold = bold
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def repeat_header(row):
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement('w:tblHeader'); el.set(qn('w:val'), 'true'); trPr.append(el)


def keep_together(row):
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement('w:cantSplit'); el.set(qn('w:val'), 'true'); trPr.append(el)


def set_grid(tbl):
    grid = tbl._tbl.tblGrid
    for gc, (_, w) in zip(grid.findall(qn('w:gridCol')), COLS):
        gc.set(qn('w:w'), str(int(Cm(w).twips)))
    lay = OxmlElement('w:tblLayout'); lay.set(qn('w:type'), 'fixed'); tbl._tbl.tblPr.append(lay)


def keep_next(row):
    for c in row.cells:
        for p in c.paragraphs:
            p.paragraph_format.keep_with_next = True


def para(doc, text, size=10, bold=False, color=None, after=2):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(after); p.paragraph_format.space_before = Pt(0)
    r = p.add_run(text); r.font.size = Pt(size); r.bold = bold
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    return p


doc = Document()
st = doc.styles['Normal']; st.font.name = 'Calibri'; st.font.size = Pt(9)
sec = doc.sections[0]
sec.orientation = WD_ORIENT.LANDSCAPE
sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)
for side in ('left_margin', 'right_margin'):
    setattr(sec, side, Cm(1.0))
sec.top_margin, sec.bottom_margin = Cm(1.0), Cm(1.0)
fp = sec.footer.paragraphs[0]
fp.text = ('Lembar catat WBGT dan PM2,5 · Pemeriksaan Kulit dan Panas, Instalasi Gizi RSCM · jadwal sesuai Jadwal hari H '
           + ('(Hari 2 revisi 1 Des 2026)' if len(DAYS) == 1 else '(revisi 29 Nov 2026)'))
fp.runs[0].font.size = Pt(7); fp.runs[0].font.color.rgb = RGBColor(0x80, 0x80, 0x80)

for di, (day, date, first, seq) in enumerate(DAYS):
    if di:
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    para(doc, f'LEMBAR CATAT WBGT DAN PM2,5 · {day.upper()} · {date}', 13, True, HEAD_FILL, 3)
    para(doc, 'Alat WBGT (merk/no. seri): ____________________   HT-9600 (no. seri): ____________________   '
              'Pasang pertama: 04.35 di ' + first + ', ekuilibrasi awal 30 menit (sampai 05.05)', 9, after=2)
    para(doc, 'Sebelum mulai:  ☐ baterai penuh/cadangan   ☐ tampilan WBGT diset INDOOR   '
              '☐ sumbu basah dibasahi air suling (bila alat memakai sumbu)   ☐ tripod setinggi perut pekerja (±1,1 m)   '
              '☐ alarm HP per jam baca', 9, after=2)
    para(doc, 'Tiap titik: ekuilibrasi 20 menit → 3 bacaan berselang 1 menit (catat semua kolom tiap bacaan) → pindah 3 menit. '
              'Jam pasang dan jam baca sudah terisi sesuai jadwal. Bila terlambat, coret dan tulis jam sebenarnya; '
              'bila titik dilewati, tulis alasannya di Kondisi.', 9, after=4)

    def new_table(page_break):
        if page_break:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        t = doc.add_table(rows=1, cols=len(COLS))
        t.style = 'Table Grid'
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        set_grid(t)
        for j, (name, w) in enumerate(COLS):
            c = t.rows[0].cells[j]; c.width = Cm(w)
            write(c, name, 8, True, 'FFFFFF'); shade(c, HEAD_FILL)
        return t

    # one table per page: at most 6 slots on the first page (intro text) and 7 on the next ones
    PER_PAGE = [6, 7, 7, 7, 7, 7]
    page, on_page, tbl = 0, 0, new_table(False)
    for bname, a, b in BLOCKS:
        for i in range(a, b):
            if on_page == PER_PAGE[page]:
                page, on_page, tbl = page + 1, 0, new_table(True)
            if i == a or on_page == 0:
                r = tbl.add_row(); keep_together(r)
                m = r.cells[0].merge(r.cells[-1])
                label = bname
                write(m, label if i == a else label + ' (lanjutan)', 9, True, HEAD_FILL, WD_ALIGN_PARAGRAPH.LEFT)
                shade(m, BLOCK_FILL)
            on_page += 1
            if seq[i] == '-':  # rest slot: no reading, next point is installed as usual
                r = tbl.add_row(); keep_together(r)
                write(r.cells[0], times[i], 10, True); shade(r.cells[0], SLOT_FILL)
                m = r.cells[1].merge(r.cells[-1])
                write(m, 'ISTIRAHAT · tidak ada pembacaan (pasang titik berikutnya '
                      + add_min(times[i + 1], -21) + ')', 9, True, None, WD_ALIGN_PARAGRAPH.LEFT)
                shade(m, SLOT_FILL)
                continue
            rows = [tbl.add_row() for _ in range(3)]
            for k, row in enumerate(rows):
                keep_together(row)
                row.height = Cm(0.62); row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
                for j, (_, w) in enumerate(COLS):
                    row.cells[j].width = Cm(w)
                write(row.cells[3], str(k + 1), 8)
                write(row.cells[4], add_min(times[i], k), 9)
                if k < 2:
                    keep_next(row)
            # merge the per-slot cells over its 3 reading rows
            for j in (0, 1, 2, 11, 12):
                top = rows[0].cells[j].merge(rows[2].cells[j])
                if j == 0:
                    write(top, times[i], 10, True)
                elif j == 1:
                    write(top, NAME[seq[i]], 8, True, None, WD_ALIGN_PARAGRAPH.LEFT)
                elif j == 2:
                    write(top, '04.35' if i == 0 else add_min(times[i], -21), 9)
                elif j == 11:
                    write(top, '☐ kompor/api menyala    ☐ oven/steamer\n☐ AC menyala    ☐ kipas/exhaust\n'
                               '☐ pintu/jendela terbuka    ☐ ramai orang', 7.5, False, None, WD_ALIGN_PARAGRAPH.LEFT)
                if j in (0, 1):
                    shade(top, SLOT_FILL)
    para(doc, '', after=2)
    para(doc, 'Selesai: 19.00–19.15 kemas alat, charge baterai.   Catatan umum hari ini (cuaca, gangguan, alat error): '
              '_____________________________________________________________', 9)

doc.save(OUT)
print(OUT)
