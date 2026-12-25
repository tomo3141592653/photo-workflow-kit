"""公開した小さい写し（撮影日時が消えていることが多い）から元の写真を探し、元のほうを投稿済みにする

特徴の近い写真に絞ってから、縮めた画素の差で決める。特徴の近さだけだと、似た構図の別の写真が入る。
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import db, embed, images

MAX_DIFF = 6.0   # 48x48 に縮めた画素の差の平均（0〜255）。明るさや色を大きく直した写真は、これを超えて見つからない


def _small(cfg, r):
    with Image.open(images.preview(cfg, r["id"], r["path"], 480)) as im:
        return im.width / im.height, np.asarray(im.convert("RGB").resize((48, 48), Image.BOX), np.float32)


def find(cfg, con, folder, top=8):
    """→ [(写しの行, 元の行 か None, 画素の差)]"""
    rows, X = embed.table(cfg, con)
    root = Path(folder).expanduser().resolve()
    files = {r["id"]: json.loads(r["files"]) for r in con.execute("select id, files from photos")}
    copy = np.array([any(Path(f).is_relative_to(root) for f in files[r["id"]]) for r in rows], bool)
    orig, out = np.where(~copy & np.array([bool(r["alive"]) for r in rows], bool))[0], []
    for i in np.where(copy)[0]:
        (shape, a), best = _small(cfg, rows[i]), (None, float("inf"))
        for j in orig[np.argsort(-(X[orig] @ X[i]))[:top]]:
            other, b = _small(cfg, rows[j])
            d = float(np.abs(a - b).mean())
            if abs(other / shape - 1) < .02 and d < best[1]:
                best = rows[j], d
        out.append((rows[i], best[0] if best[1] <= MAX_DIFF else None, best[1]))
    return out


def pairs(cfg, found, cell=200, cols=4, per=24):
    """写しと元を左右に並べた画像。目で確かめる"""
    d = cfg["data_dir"] / "match"
    d.mkdir(parents=True, exist_ok=True)
    hit, out = [f for f in found if f[1]], []
    for s in range(0, len(hit), per):
        part = hit[s:s + per]
        im = Image.new("RGB", (cols * cell * 2, -(-len(part) // cols) * cell), (70, 70, 70))
        dr = ImageDraw.Draw(im)
        for k, (a, b, _) in enumerate(part):
            x, y = k % cols * cell * 2, k // cols * cell
            for n, r in enumerate((a, b)):
                t = Image.open(images.preview(cfg, r["id"], r["path"], 480))
                t.thumbnail((cell - 6, cell - 6))
                im.paste(t, (x + n * cell, y))
            dr.text((x + 4, y + 4), str(s + k), fill=(255, 230, 0), stroke_width=2, stroke_fill=(0, 0, 0))
        out.append(d / f"pairs_{s // per}.jpg")
        im.save(out[-1], quality=85)
    return out


def apply(con, found, skip=()):
    """元を投稿済みにして、写しの記録は消す（元のほうで見比べられる）。skip: 違う写真だった番号"""
    hit = [f for f in found if f[1]]
    for n, (a, b, _) in enumerate(hit):
        if n in skip:
            continue
        s = db.state(con, b["id"])
        if not s or s["stage"] != "posted":
            db.set_stage(con, b["id"], "posted")
        con.execute("delete from state where id=?", [a["id"]])
    con.commit()
