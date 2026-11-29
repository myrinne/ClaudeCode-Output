"""Build the printable desk SOP for Tewameter TM 300 (A4, Word)."""
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = Path(__file__).with_name("SOP Tewameter TM 300.docx")
NAVY = RGBColor(0x1F, 0x4E, 0x79)

SECTIONS = [
    ("A. Persiapan alat (sekali, sebelum sesi pertama)", [
        "Colok USB MPA ke laptop. Cek Device Manager › Ports (COM & LPT): driver muncul.",
        "Probe tercolok di MPA, lampu hijau MPA menyala.",
        "Buka CK Multi Probe (ikon desktop).",
        "Pop-up “Work under heater?” → isi 0 → OK.",
        "Klik Tewameter TM 300 → Configuration › Heating → centang Preheating 34 ± 1 °C (sekali saja).",
        "Status bar harus menampilkan “Heating on”. Pilih tampilan Bar.",
        "Skin area › Edit › New → lower forearm → Close. Pilih lower forearm.",
        "Catat suhu dan RH ruang dari alat WBGT di lembar sesi.",
    ]),
    ("B. Register subjek", [
        "Program › Open → tab Edit new person.",
        "Isi Title (Mr/Ms), Name, First name, Date of Birth → Add personal data.",
        "Tulis Personal No. (1001, 1002, …) di CRF di samping kode subjek.",
        "Memanggil subjek: tab Filter person → ketik nama → Filter → pilih → Close.",
    ]),
    ("C. Pengukuran (3 ulangan, volar lengan bawah)", [
        "Subjek sudah aklimatisasi 20–30 menit. Lengan rileks dan datar di meja.",
        "Pilih subjek → Tewameter → skin area lower forearm.",
        "Lepas tutup merah probe.",
        "Probe tegak lurus, tekan lurus tanpa menekan keras; topang dengan kelingking.",
        "Tekan tombol putih probe → Start. Tahan steady, jangan bicara/bergerak.",
        "Tekan lagi sampai dalam → Stop di detik 33–35 (bukan tepat 30).",
        "SAVE (ikon disket) sebelum ulangan berikutnya.",
        "Ulangi sampai 3 ulangan; geser sedikit titik di area yang sama.",
        "Pasang lagi tutup merah, taruh probe di alas.",
    ]),
    ("D. Akhir hari", [
        "Salin folder C:\\ProgramData\\CK electronic\\MPA\\Data ke flashdisk/OneDrive.",
        "Bersihkan probe. Kalibrasi tidak harian.",
        "Olah data: python olah_tewl.py --map <daftar Personal No.-kode>.xlsx",
    ]),
]

WARN = ("Jangan: probe goyang · lengan diangkat/ditahan · heating mati · tombol stop kurang dalam · "
        "lupa Save sebelum ulangan berikutnya · lupa menutup probe.")
NOTE = ("Analisis: jendela 30 detik paling stabil (SD terendah) dari detik valid, rerata per blok 5 detik; "
        "detik di luar jendela dibuang. Karena itu rekam 33–35 detik supaya ada cadangan.")


def shade(cell, hex_fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcpr.append(shd)


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(1.6)
    sec.top_margin = sec.bottom_margin = Cm(1.4)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10.5)
    st.paragraph_format.space_after = Pt(0)

    p = doc.add_paragraph()
    r = p.add_run("SOP Meja TEWL · Tewameter TM 300 (CK-MPA)")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(16), NAVY
    p = doc.add_paragraph("Penelitian WBGT–TEWL–H₂O₂, Instalasi Gizi RSCM · versi 29 Nov 2026")
    p.runs[0].font.size, p.runs[0].italic = Pt(9.5), True
    p.paragraph_format.space_after = Pt(6)

    for title, steps in SECTIONS:
        h = doc.add_paragraph()
        h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(6), Pt(2)
        hr = h.add_run(title)
        hr.bold, hr.font.size, hr.font.color.rgb = True, Pt(12), NAVY
        t = doc.add_table(rows=0, cols=3)
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, s in enumerate(steps, 1):
            row = t.add_row().cells
            row[0].text, row[1].text, row[2].text = str(i), s, "☐"
            for c in row:
                c.paragraphs[0].paragraph_format.space_after = Pt(1)
        for row in t.rows:
            row.cells[0].width, row.cells[1].width, row.cells[2].width = Cm(0.8), Cm(16.0), Cm(1.0)
            shade(row.cells[0], "DDEBF7")

    for text, fill in ((WARN, "F8CBAD"), (NOTE, "FFF2CC")):
        doc.add_paragraph().paragraph_format.space_after = Pt(2)
        t = doc.add_table(rows=1, cols=1)
        t.style = "Table Grid"
        c = t.rows[0].cells[0]
        c.text = text
        c.paragraphs[0].runs[0].font.size = Pt(10)
        shade(c, fill)

    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
