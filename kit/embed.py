"""写真ごとの特徴（ベクトル）を付ける。似ている写真を探す・好みを学ぶ・種類に分けるのに使う

simple: 色と明暗の並びだけ。モデルなしで動きを確かめる用で、写っている物は分からない
clip:   open_clip の ViT-B/32。ふだん使うのはこちら
"""
import numpy as np
from PIL import Image

from . import images


def _simple(ims):
    out = []
    for im in ims:
        a = np.asarray(im.resize((8, 8), Image.BOX).convert("HSV"), np.float32) / 255
        hue = a[..., 0] * 2 * np.pi
        a = np.stack([a[..., 1] * np.cos(hue), a[..., 1] * np.sin(hue), a[..., 2] - 0.5], -1)
        out.append(a.ravel())
    return np.array(out)


def _clip():
    import open_clip
    import torch
    dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    model, _, prep = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k", device=dev)
    model.eval()

    def run(ims):
        with torch.no_grad():
            return model.encode_image(torch.stack([prep(i) for i in ims]).to(dev)).float().cpu().numpy()
    return run


def unit(x):
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)


def build(cfg, con, log=print, batch=32):
    model = cfg["embedder"]
    if model not in ("simple", "clip"):
        raise SystemExit(f"embedder は simple か clip です: {model}")
    # 採用・投稿済みの写真は、小さくても付ける（投稿の前の見比べに要る）
    todo = con.execute("""select id, path from photos where alive=1
        and (max(w, h) >= ? or id in (select id from state where stage is not null)) and id not in (select id from vecs where model=?)""", [cfg["pick"]["min_long_side"], model]).fetchall()
    run = _simple if model == "simple" or not todo else _clip()
    failed = 0
    for i in range(0, len(todo), batch):
        ids, ims = [], []
        for r in todo[i:i + batch]:
            try:
                ims.append(Image.open(images.preview(cfg, r["id"], r["path"], 480)).convert("RGB"))
                ids.append(r["id"])
            except Exception as e:
                failed += 1
                log(f"読めませんでした: {r['path']}（{e}）")
        if ims:
            v = unit(run(ims)).astype(np.float16)
            con.executemany("insert into vecs values(?,?,?)", [(p, model, x.tobytes()) for p, x in zip(ids, v)])
            con.commit()   # 途中で止めても、続きから始められる
        log(f"特徴 {min(i + batch, len(todo))} / {len(todo)}")
    return len(todo) - failed


def some(cfg, con, ids):
    """ids の写真だけの {番号: (写真の行, ベクトル)}。画面から呼ぶ所で、全部の表を読まずに済ませる"""
    out, ids = {}, list(ids)
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        for r in con.execute(f"""select p.id, p.taken, v.v from photos p join vecs v on v.id=p.id and v.model=?
                where p.id in ({','.join('?' * len(part))})""", [cfg["embedder"], *part]):
            out[r["id"]] = r, unit(np.frombuffer(r["v"], np.float16).astype(np.float32))
    return out


def table(cfg, con):
    """(写真の行の一覧, ベクトルの表)。段に入っている写真は、元のファイルが無くなっていても入れる"""
    rows = con.execute("""select p.id, p.path, p.taken, p.w, p.h, p.alive, v.v from photos p join vecs v on v.id=p.id and v.model=?
        where p.alive=1 or p.id in (select id from state where stage is not null) order by p.id""", [cfg["embedder"]]).fetchall()
    X = np.array([np.frombuffer(r["v"], np.float16) for r in rows], np.float32)
    return rows, unit(X) if len(rows) else X
