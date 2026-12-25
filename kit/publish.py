"""4 投稿する: 採用した写真を投稿先の部品（kit/publishers/）へ渡し、済んだら投稿済みへ移す"""
import importlib
import re

from . import db, images

BLOCK = "hold"   # このタグが付いている写真は投稿しない（写っている人の了解がまだ、など）


def backend(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise SystemExit(f"publishers の名前が変です: {name}")
    return importlib.import_module(f"kit.publishers.{name}")


def _to(cfg, to):
    to = to or cfg["publishers"][0]
    if to not in cfg["publishers"]:
        raise ValueError(f"設定に無い投稿先です: {to}")
    return to


def post(cfg, con, pid, to=None):
    """to: 投稿先の部品の名前。省くと、設定の最初の投稿先"""
    to = _to(cfg, to)
    p, s, done = db.photo(con, pid), db.state(con, pid), db.posts(con, pid)
    if not s or s["stage"] not in ("picked", "posted"):
        raise ValueError("採用の写真だけ投稿できます")
    if to in done or (s["stage"] == "posted" and not done):   # 後ろは、この道具を使う前に公開した写真
        raise ValueError("もう投稿しています")
    if BLOCK in s["tags"]:
        raise ValueError(f"「{cfg['tags'][BLOCK]}」が付いています")
    im = images.load(s["edited"] or p["path"])
    # 投稿先へ渡すのは画素だけの JPEG。位置情報や機材の番号は入らない
    make = lambda long_side: images.jpeg(im, long_side, cfg["publish"]["quality"])
    url, remote = backend(to).publish(cfg, {"id": pid, "title": s["title"], "taken": p["taken"]}, make)
    db.add_post(con, pid, to, url, remote)   # 投稿できたときだけ記録する
    return url


def unpost(cfg, con, pid, to=None):
    to = _to(cfg, to)
    r = db.posts(con, pid).get(to)
    if not r:
        raise ValueError("この道具で投稿した記録がありません。投稿先で直接消してください")
    backend(to).unpublish(cfg, pid, r["remote"])
    if cfg["publish"]["ask_first"]:   # 出し直すときは、もう一度確かめる
        db.set_fields(con, pid, tags=sorted({*db.state(con, pid)["tags"], BLOCK}))
    db.drop_post(con, pid, to)
