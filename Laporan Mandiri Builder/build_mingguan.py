"""Laporan Mingguan Mandiri: isi template planner 5 hari (Senin.pptx) dari satu file JSON per minggu.

Pakai:
    python build_mingguan.py "<folder OneDrive>/minggu_1.json"

Hasil .pptx tersimpan di samping JSON. Lihat README.md untuk skema.
"""
import copy
import json
import sys
import textwrap
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu

# Nama shape di template asli (Canva export, slide 1).
HEADER = {"minggu": "TextBox 2", "judul": "TextBox 3", "subjudul": "TextBox 4", "nama": "TextBox 5"}
DAY_NAME = ["TextBox 8", "TextBox 13", "TextBox 23", "TextBox 33", "TextBox 43"]
DAY_DATE = ["TextBox 9", "TextBox 14", "TextBox 24", "TextBox 34", "TextBox 44"]
FOOTER = ["TextBox 54", "TextBox 55", "TextBox 56"]
LABEL_PROTO = "TextBox 15"  # "Individu" (oranye, Inter Bold 14.25)
ITEM_PROTO = "TextBox 16"   # "Spelling practice" (Inter Bold 15.75)

CONTENT_TOP = 5233293        # y label pertama di template
CARD_BOTTOM = 8517435 - 200000  # batas bawah kartu dikurangi margin
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
EMU_PER_PT = 12700
# ukuran dasar (pt) dari template
ITEM_SZ, ITEM_LS = 15.75, 19.5
LABEL_SZ, LABEL_LS = 14.25, 17.09
GAP_BLOCK, GAP_LABEL, GAP_ITEM = 16, 4, 6  # spasi sebelum paragraf (pt)


def shape_by_name(slide, name):
    for sh in slide.shapes:
        if sh.name == name:
            return sh
    raise KeyError(name)


def set_text(shape, text):
    """Ganti teks run pertama, hapus run/paragraf lain (format tetap)."""
    tf = shape.text_frame
    runs = tf.paragraphs[0].runs
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    for p in tf.paragraphs[1:]:
        p._p.getparent().remove(p._p)


def n_lines(text, width_emu, size_pt):
    # Lebar rata-rata glyph Inter Bold ~0.56 em.
    chars = max(8, int(width_emu / EMU_PER_PT / (0.56 * size_pt)))
    return max(1, len(textwrap.wrap(text, chars)))


def paragraphs(blocks):
    """Urutan paragraf: (jenis, teks, spasi_sebelum_pt)."""
    out = []
    for bi, b in enumerate(blocks):
        if b.get("label"):
            out.append(("label", b["label"], GAP_BLOCK if bi else 0))
        for ii, t in enumerate(b["isi"]):
            if ii == 0:
                gap = GAP_LABEL if b.get("label") else (GAP_BLOCK if bi else 0)
            else:
                gap = GAP_ITEM
            out.append(("item", t, gap))
    return out


def height_pt(paras, width, scale):
    h = 0
    for kind, text, gap in paras:
        if kind == "label":
            h += gap * scale + LABEL_LS * scale
        else:
            h += gap * scale + n_lines(text, width, ITEM_SZ * scale) * ITEM_LS * scale
    return h


def make_para(proto_p, text, size, ls, gap):
    p = copy.deepcopy(proto_p)
    ppr = p.find(A + "pPr")
    for child in list(ppr):
        ppr.remove(child)
    lnspc = ppr.makeelement(A + "lnSpc", {})
    lnspc.append(lnspc.makeelement(A + "spcPts", {"val": str(int(ls * 100))}))
    ppr.append(lnspc)
    if gap:
        sb = ppr.makeelement(A + "spcBef", {})
        sb.append(sb.makeelement(A + "spcPts", {"val": str(int(gap * 100))}))
        ppr.append(sb)
    r = p.find(A + "r")
    r.find(A + "rPr").set("sz", str(int(round(size * 100))))
    r.find(A + "t").text = text
    return p


def day_box(slide, item_el, label_p, item_p, x, w, paras, scale):
    el = copy.deepcopy(item_el)
    slide.shapes._spTree.append(el)
    sh = slide.shapes[-1]
    sh.left, sh.top, sh.width = Emu(x), Emu(CONTENT_TOP), Emu(w)
    sh.height = Emu(CARD_BOTTOM - CONTENT_TOP)
    txBody = sh.text_frame._txBody
    for p in txBody.findall(A + "p"):
        txBody.remove(p)
    for kind, text, gap in paras:
        if kind == "label":
            txBody.append(make_para(label_p, text, LABEL_SZ * max(scale, 0.85), LABEL_LS * max(scale, 0.85), gap * scale))
        else:
            txBody.append(make_para(item_p, text, ITEM_SZ * scale, ITEM_LS * scale, gap * scale))


def build(json_path):
    json_path = Path(json_path).resolve()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    base = json_path.parent
    prs = Presentation(str(base / data["template"]))
    slide = prs.slides[0]

    # Buang slide lain (template punya 1 slide kosong tambahan).
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst)[1:]:
        prs.part.drop_rel(sldId.rId)
        sldIdLst.remove(sldId)

    for key, name in HEADER.items():
        if key in data:
            set_text(shape_by_name(slide, name), data[key])
    for name, text in zip(FOOTER, data.get("footer", [])):
        set_text(shape_by_name(slide, name), text)

    label_proto = shape_by_name(slide, LABEL_PROTO)
    item_proto = shape_by_name(slide, ITEM_PROTO)
    label_p = copy.deepcopy(label_proto.text_frame.paragraphs[0]._p)
    item_p = copy.deepcopy(item_proto.text_frame.paragraphs[0]._p)
    item_el = copy.deepcopy(item_proto._element)

    # Hapus semua isi kartu lama (kotak teks di bawah tanggal, di dalam area kartu).
    for sh in list(slide.shapes):
        if sh.shape_type == 17 and CONTENT_TOP - 10 <= sh.top < 8517435:
            sh._element.getparent().remove(sh._element)

    warn = []
    hari = data["hari"]
    if len(hari) != 5:
        raise SystemExit("'hari' harus 5 entri (Senin-Jumat)")
    for i, d in enumerate(hari):
        set_text(shape_by_name(slide, DAY_NAME[i]), d["hari"])
        set_text(shape_by_name(slide, DAY_DATE[i]), d["tanggal"])
        name_box = shape_by_name(slide, DAY_NAME[i])
        x, w = name_box.left, name_box.width
        blocks = [b for b in d.get("blok", []) if b.get("isi")]
        if not blocks:
            continue
        paras = paragraphs(blocks)
        avail = (CARD_BOTTOM - CONTENT_TOP) / EMU_PER_PT
        scale = 1.0
        while height_pt(paras, w, scale) > avail and scale > 0.62:
            scale -= 0.04
        if height_pt(paras, w, scale) > avail:
            warn.append(f"{d['hari']}: isi terlalu panjang, persingkat teks")
        elif scale < 1.0:
            warn.append(f"{d['hari']}: font diperkecil ke {scale:.0%}")
        day_box(slide, item_el, label_p, item_p, x, w, paras, scale)

    # id unik untuk shape hasil clone
    nid = 1000
    for el in slide.shapes._spTree.iter("{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr"):
        nid += 1
        el.set("id", str(nid))

    out = base / data["output"]
    prs.save(str(out))
    print("OK ->", out)
    for w_ in warn:
        print("  catatan:", w_)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(sys.argv[1])
