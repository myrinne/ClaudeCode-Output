"""Render the reminder film's paper puppets on a WHITE background (2x), for the white signage.
Needs "Video Briefing Pekerja/site" served at http://127.0.0.1:8771/. Writes puppet_*_white.png next to this script."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image, ImageChops

OUT = Path(__file__).resolve().parent
BASE = 'http://127.0.0.1:8771/pengingat/ch01/index.html'

ISOLATE = r"""
(idx) => {
  const stage = document.getElementById('stage');
  const pups = [...stage.querySelectorAll('g')].filter(g => g.firstElementChild && g.firstElementChild.tagName === 'ellipse' && g.firstElementChild.hasAttribute('data-p'));
  const keep = pups[idx];
  let e = keep;
  while (e && e !== stage) {
    for (const sib of e.parentElement.children) if (sib !== e && !['defs', 'clippath', 'filter'].includes(sib.tagName.toLowerCase())) sib.style.display = 'none';
    e = e.parentElement;
  }
  for (const el of document.body.querySelectorAll('*')) {
    if (el.contains(stage) || stage.contains(el) || el.closest('svg[aria-hidden]')) continue;
    el.style.visibility = 'hidden';
  }
  // every cream backdrop (stage, body, the shot's background rect) becomes white
  document.documentElement.style.background = '#fff';
  document.body.style.background = '#fff';
  stage.style.background = '#fff';
  for (const el of document.querySelectorAll('rect, [fill]')) {
    const f = (el.getAttribute('fill') || '').toLowerCase();
    if (f === '#ece4d3' || f === 'rgb(236, 228, 211)') el.setAttribute('fill', '#ffffff');
  }
  for (const el of [stage, ...stage.querySelectorAll('*')]) {
    const bg = getComputedStyle(el).backgroundColor;
    if (bg === 'rgb(236, 228, 211)') el.style.background = '#fff';
  }
  return pups.length;
}
"""

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={'width': 900, 'height': 1600}, device_scale_factor=2)
    for name, beat, t, idx in [('bapak', 1, 7.0, 0), ('ibu', 1, 7.0, 1), ('dokter', 7, 3.0, 0)]:
        pg.goto(f'{BASE}?beat={beat}&t={t}', wait_until='networkidle')
        pg.wait_for_timeout(1500)
        pg.evaluate(ISOLATE, idx)
        path = OUT / f'puppet_{name}_white.png'
        pg.screenshot(path=str(path))
        im = Image.open(path).convert('RGB')
        print(name, 'corner pixel', im.getpixel((900, 300)))
        inner = im.crop((80, 80, im.width - 80, im.height - 80))
        # the stage frame's cream strip at the bottom is not part of the puppet: cut the picture above it
        rows = [y for y in range(inner.height) if sum(1 for x in range(0, inner.width, 20)
                if max(abs(a - c) for a, c in zip(inner.getpixel((x, y)), (233, 226, 210))) < 10) > inner.width // 40]
        if rows:
            inner = inner.crop((0, 0, inner.width, rows[0] - 4))
        diff = ImageChops.difference(inner, Image.new('RGB', inner.size, (255, 255, 255))).convert('L').point(lambda v: 255 if v > 6 else 0)
        x0, y0, x1, y1 = diff.getbbox()
        pad = 24
        im.crop((x0 + 80 - pad, y0 + 80 - pad, x1 + 80 + pad, y1 + 80 + pad)).save(path)
        print(path.name, Image.open(path).size)
    b.close()
