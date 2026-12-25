"""1 整理する: 写真の置き場を見て回り、台帳を作る。元のファイルは読むだけ

1枚の写真 = 同じフォルダにある、名前が同じで撮影日時も同じ JPG・RAW。
カメラの通し番号は一周するので、名前だけでは同じ写真と言えない。
"""
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from . import images


def file_id(path, size):
    """中身から付ける番号。フォルダを移しても名前を変えても同じ写真と分かる（大きさ・先頭・末尾の64KB）"""
    h = hashlib.sha256(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(65536))
        if size > 131072:
            f.seek(-65536, os.SEEK_END)
        h.update(f.read(65536))
    return h.hexdigest()[:16]


def _walk(cfg):
    exts = images.PICTURE | images.RAW
    skip = set(cfg["skip_dirs"])
    for root in cfg["photo_dirs"]:
        if not root.is_dir():
            raise SystemExit(f"写真の置き場がありません（外付けなら、つながっているか確かめてください）: {root}")
        for d, subs, names in os.walk(root):
            subs[:] = [s for s in subs if s not in skip and not s.startswith(".")]
            for n in names:
                if not n.startswith(".") and Path(n).suffix.lower() in exts:
                    yield os.path.join(d, n)


def scan(cfg, con, log=print):
    known = {r["path"]: r for r in con.execute("select * from seen_files")}
    now, fresh, broken = {}, [], []
    for p in _walk(cfg):
        st = os.stat(p)
        k = known.get(p)
        if k and (k["size"], k["mtime"]) == (st.st_size, st.st_mtime):
            now[p] = tuple(k)
        else:
            fresh.append((p, st))
    raws = images.raw_info([p for p, _ in fresh if Path(p).suffix.lower() in images.RAW])
    for i, (p, st) in enumerate(fresh):
        try:
            info = raws.get(p, ("", 0, 0)) if Path(p).suffix.lower() in images.RAW else images.info(p)
            now[p] = (p, st.st_size, st.st_mtime, file_id(p, st.st_size), *info)
        except Exception as e:   # 壊れたファイルは飛ばして、最後に名前を出す
            broken.append(f"{p}（{e}）")
        if i % 1000 == 999:
            log(f"{i + 1} / {len(fresh)}")
    con.execute("delete from seen_files")
    con.executemany("insert into seen_files values(?,?,?,?,?,?,?)", now.values())
    photos = _group(now.values())
    con.execute("update photos set alive=0")
    con.executemany("""insert into photos(id, path, files, taken, w, h, alive) values(?,?,?,?,?,?,1)
        on conflict(id) do update set path=excluded.path, files=excluded.files, taken=excluded.taken,
        w=excluded.w, h=excluded.h, alive=1""", photos)
    con.commit()
    log(f"写真 {len(photos)} 枚（ファイル {len(now)}、新しいファイル {len(fresh)}）")
    for b in broken:
        log(f"読めませんでした: {b}")
    return len(photos)


def _group(files):
    """同じ写真のファイルをまとめて [(id, 代表のパス, 全ファイル, 撮影日時, 幅, 高さ)]"""
    by = defaultdict(list)
    for f in files:
        by[os.path.dirname(f[0]), Path(f[0]).stem.lower()].append(f)
    out = {}
    for group in by.values():
        pics = sorted(f for f in group if Path(f[0]).suffix.lower() in images.PICTURE)
        raws = sorted(f for f in group if Path(f[0]).suffix.lower() in images.RAW)
        used = set()
        for main in pics or raws[:1]:
            # 撮影日時が両方読めて違うなら、名前が同じだけの別の写真
            mates = [r for r in raws if r is not main and r[0] not in used and (not r[4] or not main[4] or r[4] == main[4])]
            used |= {main[0], *(m[0] for m in mates)}
            _add(out, main, mates)
        for r in raws:
            if r[0] not in used:
                _add(out, r, [])
    return list(out.values())


def _add(out, main, mates):
    path, _, _, pid, taken, w, h = main
    paths = [path, *(m[0] for m in mates)]
    if pid in out:   # 中身が同じ写しは1枚に数える
        paths = json.loads(out[pid][2]) + paths
        path = out[pid][1]
    out[pid] = (pid, path, json.dumps(paths, ensure_ascii=False), taken, w, h)
