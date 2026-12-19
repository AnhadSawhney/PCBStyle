"""netview with a labelled mm grid overlay. usage: gridview.py geom.json out.png --layers L --region x0,y0,x1,y1 [--pxmm N] [--step 5] [--hl re] [--nozones]"""
import sys, subprocess, argparse
from PIL import Image, ImageDraw
ap = argparse.ArgumentParser(); ap.add_argument('geom'); ap.add_argument('out'); ap.add_argument('--layers'); ap.add_argument('--region')
ap.add_argument('--pxmm', type=float, default=8); ap.add_argument('--step', type=float, default=5); ap.add_argument('--hl', default=''); ap.add_argument('--nozones', action='store_true')
a = ap.parse_args()
cmd = [sys.executable, __file__.replace('gridview.py', 'netview.py'), a.geom, a.out, '--layers', a.layers, '--region', a.region, '--pxmm', str(a.pxmm)]
if a.hl: cmd += ['--hl', a.hl]
if a.nozones: cmd.append('--nozones')
subprocess.run(cmd, check=True, capture_output=True)
x0, y0, x1, y1 = map(float, a.region.split(','))
im = Image.open(a.out).convert('RGB'); d = ImageDraw.Draw(im); W, H = im.size
sx, sy = W / (x1 - x0), H / (y1 - y0)
import math
x = math.ceil(x0 / a.step) * a.step
while x <= x1:
    px = (x - x0) * sx; d.line([(px, 0), (px, H)], fill=(90, 90, 140)); d.text((px + 2, 2), '%g' % x, fill=(255, 255, 255)); x += a.step
y = math.ceil(y0 / a.step) * a.step
while y <= y1:
    py = (y - y0) * sy; d.line([(0, py), (W, py)], fill=(90, 90, 140)); d.text((2, py + 2), '%g' % y, fill=(255, 255, 255)); y += a.step
im.save(a.out)
