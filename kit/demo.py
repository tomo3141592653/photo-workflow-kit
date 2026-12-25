"""動きを確かめるための絵を作る（本物の写真は同梱しない）"""
import colorsys
import datetime as dt
import math
import random

from PIL import Image, ImageDraw, ImageFilter


def make(folder, n=140, seed=7, shrink=1):
    folder.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(seed)
    for i in range(n):
        W, H = rnd.choice([(1800, 1200), (1800, 1200), (1200, 1800), (1600, 1600)])
        base, kind = rnd.random(), i % 5
        col = lambda s, v, dh=0.0: tuple(int(c * 255) for c in colorsys.hsv_to_rgb((base + dh) % 1, s, v))
        im = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(im)
        top, low = col(rnd.uniform(.1, .6), rnd.uniform(.3, .95)), col(rnd.uniform(.2, .8), rnd.uniform(.1, .6), .1)
        for y in range(H):
            t = y / H
            d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, low)))
        if kind == 0:      # 山
            for k in range(4):
                y0, a = H * (.45 + k * .13), rnd.uniform(40, 130)
                ph = rnd.uniform(0, 6)
                pts = [(x, y0 + a * math.sin(x / W * 5 + ph) + a * .4 * math.sin(x / W * 17 + ph)) for x in range(0, W + 20, 20)]
                d.polygon(pts + [(W, H), (0, H)], fill=col(.5, .5 - k * .11, k * .02))
        elif kind == 1:    # 夜の窓
            d.rectangle([0, 0, W, H], fill=col(.5, .1))
            for x in range(60, W - 60, 110):
                for y in range(60, H - 60, 130):
                    if rnd.random() < .5:
                        d.rectangle([x, y, x + 64, y + 84], fill=col(rnd.uniform(.3, .7), rnd.uniform(.5, 1), rnd.choice([0, .08, .5])))
        elif kind == 2:    # 日の丸の構図
            r = rnd.randint(140, 380)
            x, y = rnd.randint(r, W - r), rnd.randint(r, H - r)
            d.ellipse([x - r, y - r, x + r, y + r], fill=col(.85, .95, .5))
        elif kind == 3:    # 並木
            for x in range(-40, W, rnd.randint(90, 170)):
                w = rnd.randint(14, 44)
                d.rectangle([x, 0, x + w, H], fill=col(.4, rnd.uniform(.05, .3), .3))
        else:              # 紙吹雪
            for _ in range(130):
                x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(8, 46)
                d.ellipse([x - r, y - r, x + r, y + r], fill=col(rnd.uniform(.4, .9), rnd.uniform(.5, 1), rnd.random()))
        im = im.filter(ImageFilter.GaussianBlur(1.5))
        im = im.resize((W // shrink, H // shrink))
        ex = Image.Exif()
        when = dt.datetime(2019, 1, 1) + dt.timedelta(days=rnd.randint(0, 2400), minutes=rnd.randint(360, 1260))
        ex.get_ifd(0x8769)[0x9003] = when.strftime("%Y:%m:%d %H:%M:%S")
        im.save(folder / f"DEMO_{i:04d}.jpg", quality=88, exif=ex)
