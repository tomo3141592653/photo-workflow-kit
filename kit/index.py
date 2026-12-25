"""1 整理する: 写真の置き場を見て回り、台帳を作る。元のファイルは読むだけ

1枚の写真 = 同じフォルダにある、名前が同じで撮影日時も同じ JPG・HEIC・RAW。
カメラの通し番号は一周するので、名前だけでは同じ写真と言えない。
"""
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from . import images


def file_id(path, size):
    """中身から付ける番号。フォルダを移しても名前を変えても同じ写真と分かる

    全部を読むと遅いので、先頭・末尾・途中の数か所だけを読む。
    無圧縮の TIFF は白い余白の所が同じになりうるので、全部を読む"""
    h = hashlib.sha256(str(size).encode())
    with open(path, "rb") as f:
        if size <= 6 * 65536 or Path(path).suffix.lower() in (".tif", ".tiff"):
            while b := f.read(1 << 20):
                h.update(b)
        else:
            for k in range(6):
                f.seek((size - 65536) * k // 5)
                h.update(f.read(65536))
    return h.hexdigest()[:16]


LIBRARY = (".photoslibrary", ".photolibrary", ".lrdata", ".lrlibrary", ".cocatalog")   # 写真ソフトの内部の置き場


def _walk(cfg, closed):
    """closed: 開けないので飛ばしたファイルを足していく一覧"""
    exts = images.PICTURE | images.RAW
    skip = set(cfg["skip_dirs"])
    mine = {str(cfg["data_dir"]), str(cfg["site_dir"])}

    def stop(e):   # 読めないフォルダを飛ばすと、中の写真が全部消えたことになる
        raise SystemExit(f"フォルダを読めませんでした。台帳は変えていません: {e}")
    for root in cfg["photo_dirs"]:
        if not root.is_dir():
            raise SystemExit(f"写真の置き場がありません（外付けなら、つながっているか確かめてください）: {root}")
        for d, subs, names in os.walk(root, onerror=stop):
            subs[:] = [s for s in subs if s not in skip and not s.startswith(".") and not s.lower().endswith(LIBRARY)
                       and os.path.join(d, s) not in mine]
            for n in names:
                if n.startswith("."):
                    continue
                if Path(n).suffix.lower() in exts:
                    yield os.path.join(d, n)
                elif Path(n).suffix.lower() in images.CLOSED:
                    closed.append(os.path.join(d, n))


def _is_raw(p):
    return Path(p).suffix.lower() in images.RAW


def scan(cfg, con, log=print, fewer=False):
    """fewer: 写真が半分より少なくなっていても続ける"""
    known = {r["path"]: tuple(r) for r in con.execute("select * from seen_files")}
    alias = {r["file"]: r["photo"] for r in con.execute("select * from aliases")}
    now, fresh, broken, closed = {}, [], [], []
    for p in _walk(cfg, closed):
        try:
            st = os.stat(p)
        except OSError as e:
            broken.append(f"{p}（{e}）")
            continue
        k = known.get(p)
        # 大きさや日時が取れていない RAW は、道具があとから入ったかもしれないので読み直す
        if k and k[1:3] == (st.st_size, st.st_mtime) and not (_is_raw(p) and not (k[4] and k[5])):
            now[p] = k
        else:
            fresh.append((p, st))
    if lost := [p for p in closed if p in known]:   # 部品が外れただけなのに、写真が無くなったことにしない
        raise SystemExit(f"前は開けた HEIC {len(lost)} 枚が開けません。台帳は変えていません。uv sync --extra heic で部品を入れ直してください"
                         "（ほかの --extra も使うなら、1つの命令に全部書く）")
    if not fewer and len(known) >= 20 and len(now) + len(fresh) < len(known) / 2:
        raise SystemExit(f"ファイルが {len(known)} から {len(now) + len(fresh)} に減っています。台帳は変えていません。"
                         "置き場がつながっているか確かめてください（本当に減ったなら scan --fewer）")
    for i in range(0, len(fresh), 200):
        part = fresh[i:i + 200]
        raws, rows = images.raw_info([p for p, _ in part if _is_raw(p)]), []
        for p, st in part:
            try:
                info = raws[p] if raws.get(p) else images.info(p)
                rows.append((p, st.st_size, st.st_mtime, file_id(p, st.st_size), *info))
            except Exception as e:   # 壊れたファイルは飛ばして、最後に名前を出す
                broken.append(f"{p}（{e}）")
        for r in rows:
            now[r[0]] = r
            old = known.get(r[0])
            # 同じ場所で中身だけ変わり、撮影日時と大きさが同じなら、メタデータの書き込みなので同じ写真
            if old and r[4] and old[4:] == r[4:] and old[3] in alias:
                alias[r[3]] = alias[old[3]]
                con.execute("insert or replace into aliases values(?,?)", [r[3], alias[old[3]]])
        con.executemany("insert or replace into seen_files values(?,?,?,?,?,?,?)", rows)
        con.commit()   # 途中で止めても、続きから始められる
        if len(fresh) > 200:
            log(f"{min(i + 200, len(fresh))} / {len(fresh)}")
    con.executemany("delete from seen_files where path=?", [[p] for p in known if p not in now])
    staged = {r["id"] for r in con.execute("select id from state")}
    photos, alias = _group(now.values(), alias, staged)
    con.executemany("insert or replace into aliases values(?,?)", alias.items())
    con.execute("update photos set alive=0")
    con.executemany("""insert into photos(id, path, files, taken, w, h, alive) values(?,?,?,?,?,?,1)
        on conflict(id) do update set path=excluded.path, files=excluded.files, taken=excluded.taken,
        w=excluded.w, h=excluded.h, alive=1""", photos)
    con.commit()
    log(f"写真 {len(photos)} 枚（ファイル {len(now)}、新しいファイル {len(fresh)}）")
    if n := sum(not p[4] for p in photos):
        log(f"大きさが分からない写真 {n} 枚は候補に出ません（RAW なら ExifTool を入れて、もう一度 scan してください）")
    if closed:
        log(f"HEIC {len(closed)} 枚は開けないので飛ばしました（uv sync --extra heic で読めるようになります）")
    for b in broken:
        log(f"読めませんでした: {b}")
    return len(photos)


def _group(files, alias=None, staged=()):
    """同じ写真のファイルをまとめる。→ ([(番号, 代表のパス, 組のファイル, 撮影日時, 幅, 高さ)], ファイルの番号 → 写真の番号)

    写真の番号は一度付けたら変えない。RAW だけだった写真に JPG が足されても、前の番号（と採用・タグの記録）を引き継ぐ"""
    alias = dict(alias or {})
    by = defaultdict(list)
    for f in files:
        by[os.path.dirname(f[0]), Path(f[0]).stem.lower()].append(f)
    groups = []
    for _, group in sorted(by.items()):
        pics = sorted((f for f in group if not _is_raw(f[0])), key=lambda f: (not f[0].lower().endswith((".jpg", ".jpeg")), f[0]))
        raws = sorted(f for f in group if _is_raw(f[0]))
        used = set()
        for main in pics:
            if main[0] in used:
                continue
            # 撮影日時が両方読めて違うなら、名前が同じだけの別の写真
            mates = [r for r in raws if r[0] not in used and (not r[4] or not main[4] or r[4] == main[4])]
            # HEIC と、それを変換した JPG が並んでいることがある
            mates += [q for q in pics if q[0] != main[0] and q[0] not in used and q[4] and q[4] == main[4]]
            used |= {main[0], *(m[0] for m in mates)}
            groups.append([main, *mates])
        groups += [[r] for r in raws if r[0] not in used]
    out, by_file = {}, {}
    # RAW と組の写しを先に見る（JPG だけの写しは、そちらに数える）
    for g in sorted(groups, key=lambda g: -len(g)):
        if g[0][3] in by_file:
            continue   # 中身が同じ写し
        before = [alias[f[3]] for f in g if f[3] in alias]
        pid = next((p for p in before if p in staged), (before or [g[0][3]])[0])
        while pid in out:   # 前は1枚と見ていた組が、別の写真だと分かって分かれた
            pid = hashlib.sha256(pid.encode()).hexdigest()[:16]
        main = g[0]
        out[pid] = (pid, main[0], json.dumps([f[0] for f in g], ensure_ascii=False), *main[4:7])
        for f in g:
            by_file[f[3]] = alias[f[3]] = pid
    return list(out.values()), alias
