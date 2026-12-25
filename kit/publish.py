"""4 投稿する: 採用した写真を投稿先の部品（kit/publishers/）へ渡し、済んだら投稿済みへ移す"""
import importlib
import re

from . import db, images

BLOCK = "hold"   # このタグが付いている写真は投稿しない（写っている人の了解がまだ、など）


def backend(cfg):
    name = cfg["publisher"]
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise SystemExit(f"publisher の名前が変です: {name}")
    return importlib.import_module(f"kit.publishers.{name}")


def post(cfg, con, pid):
    p, s = db.photo(con, pid), db.state(con, pid)
    if not s or s["stage"] != "picked":
        raise ValueError("採用の写真だけ投稿できます")
    if BLOCK in s["tags"]:
        raise ValueError(f"「{cfg['tags'][BLOCK]}」が付いています")
    im = images.load(s["edited"] or p["path"])
    # 投稿先へ渡すのは画素だけの JPEG。位置情報や機材の番号は入らない
    make = lambda long_side: images.jpeg(im, long_side, cfg["publish"]["quality"])
    url, remote = backend(cfg).publish(cfg, {"id": pid, "title": s["title"], "taken": p["taken"]}, make)
    db.set_stage(con, pid, "posted", url, remote)   # 投稿できたときだけ段を移す
    return url


def unpost(cfg, con, pid):
    s = db.state(con, pid)
    if not s or s["stage"] != "posted":
        raise ValueError("投稿済みの写真ではありません")
    backend(cfg).unpublish(cfg, pid, s["remote"])
    db.set_stage(con, pid, "picked")
