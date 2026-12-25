"""手元のフォルダに静的なサイトを作る。そのフォルダを、GitHub Pages・S3・レンタルサーバーなどに置けば公開できる"""
import json
import os
import shutil

from ..config import ROOT

LABEL = "サイト"


def _read(d):
    p = d / "photos.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"title": "", "photos": []}


def _write(d, data):
    tmp = d / "photos.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, d / "photos.json")


def publish(cfg, photo, make):
    d = cfg["site_dir"]
    (d / "photos").mkdir(parents=True, exist_ok=True)
    if not (d / "index.html").exists():   # 作り変えたページは上書きしない
        shutil.copy(ROOT / "site-template" / "index.html", d / "index.html")
    from io import BytesIO

    from PIL import Image
    large = make(cfg["publish"]["long_side"])
    w, h = Image.open(BytesIO(large)).size
    (d / "photos" / f"{photo['id']}.jpg").write_bytes(large)
    (d / "photos" / f"{photo['id']}-s.jpg").write_bytes(make(800))
    data = _read(d)
    data["title"] = cfg["publish"]["site_title"]
    # 公開するのは題と撮影日まで。元のファイルの場所や撮影時刻は書かない
    item = {"id": photo["id"], "title": photo["title"], "date": (photo["taken"] or "")[:10] if cfg["publish"]["show_date"] else "", "w": w, "h": h}
    data["photos"] = [item] + [x for x in data["photos"] if x["id"] != photo["id"]]
    _write(d, data)
    return f"/site/#{photo['id']}", photo["id"]


def unpublish(cfg, pid, remote):
    d = cfg["site_dir"]
    data = _read(d)
    data["photos"] = [x for x in data["photos"] if x["id"] != pid]
    _write(d, data)
    for n in (f"{pid}.jpg", f"{pid}-s.jpg"):
        (d / "photos" / n).unlink(missing_ok=True)
