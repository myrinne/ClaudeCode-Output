"""Render signage.html (A4 portrait) to PNG at 300 dpi (2480 x 3508) and to a print PDF, next to the HTML's parent."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image

HERE = Path(__file__).resolve().parent
PNG = HERE.parent / 'Signage Pintu - Pemeriksaan Kulit dan Panas.png'
PDF = HERE.parent / 'Signage Pintu - Pemeriksaan Kulit dan Panas.pdf'

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={'width': 1240, 'height': 1754}, device_scale_factor=2)
    pg.goto((HERE / 'signage.html').as_uri(), wait_until='networkidle')
    pg.evaluate('document.fonts.ready')
    pg.wait_for_timeout(400)
    # overlap check: the cast must stay below the treat chip, and nothing may leave the page
    info = pg.evaluate("""() => {
        const r = s => document.querySelector(s).getBoundingClientRect();
        return { treatBottom: r('.treat').bottom, castTop: Math.min(...[...document.querySelectorAll('.cast img')].map(i => i.getBoundingClientRect().top)),
                 wrapRight: r('.wrap').right, todayW: r('.today').width, wrapW: r('.wrap').width }; }""")
    print(info)
    pg.screenshot(path=str(PNG))
    pg.pdf(path=str(PDF), width='210mm', height='297mm', print_background=True, scale=210 / 25.4 * 96 / 1240)
    b.close()
im = Image.open(PNG)
print(PNG.name, im.size)
im.resize((620, 877), Image.LANCZOS).save(HERE / '_preview.png')
print(PDF.name)
