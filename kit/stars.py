"""現像・整理ソフトで付けた星を読み、気に入っている写真として台帳に入れる。読むだけで書かない

写真の隣の .xmp（digiKam・darktable などは IMG_1.JPG.xmp、Lightroom は IMG_1.xmp）の xmp:Rating。
別の所にお気に入りがあるときは、read の代わりに、その写真の番号を集めて save に渡す。
"""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

RATING = "{http://ns.adobe.com/xap/1.0/}Rating"


def rating(xmp):
    for e in ET.parse(xmp).iter():
        v = e.get(RATING) or (e.text if e.tag == RATING else None)   # 属性のことも、要素のこともある
        if v and v.strip():
            return float(v)
    return 0


def save(con, ids):
    con.execute("delete from liked")
    con.executemany("insert or ignore into liked values(?)", [[i] for i in ids])
    con.commit()


def read(cfg, con, log=print):
    ids, broken = set(), 0
    for r in con.execute("select id, files from photos where alive=1").fetchall():
        for f in map(Path, json.loads(r["files"])):
            for x in (f.with_name(f.name + ".xmp"), f.with_suffix(".xmp")):
                try:
                    if x.is_file() and rating(x) >= cfg["pick"]["min_rating"]:
                        ids.add(r["id"])
                except (ET.ParseError, ValueError, OSError) as e:
                    broken += 1
                    log(f"星を読めませんでした: {x}（{e}）")
    if broken:
        raise SystemExit("読めないファイルがあるので、前に読んだ星をそのまま残しています")
    save(con, ids)
    log(f"星 {cfg['pick']['min_rating']} 以上の写真 {len(ids)} 枚")
    return ids
