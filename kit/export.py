"""採用した写真を、現像ソフトなどで開けるように1つのフォルダへ写す"""
import filecmp
import shutil
from pathlib import Path

from . import images


def copy_group(files, folder):
    """1枚の写真の組（JPG と RAW）を写す。→ (写した名前, 同じ中身がもうあった名前)

    カメラの通し番号は一周するので、別の年の写真と名前がぶつかる。ファイルごとに番号を付けると、
    JPG だけが別の写真の RAW の隣に残って1枚に見える。1つでもぶつかったら、組の全部に同じ番号を付ける。
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    files = [Path(f) for f in files]
    there = {}
    for p in folder.iterdir():
        there.setdefault(p.stem.lower(), []).append(p)
    same = lambda p: any(p.stat().st_size == f.stat().st_size and filecmp.cmp(p, f, shallow=False) for f in files)
    photo = lambda p: p.suffix.lower() in images.PICTURE | images.RAW
    i = 1
    while True:
        tail = "" if i == 1 else f"-{i}"
        used = [p for stem in {f.stem.lower() for f in files} for p in there.get(stem + tail, [])]
        pics = [p for p in used if photo(p)]
        # 現像ソフトの .xmp は、同じ写真が隣にあればその写真のもの。写真が無ければ、別の写真の設定かもしれない
        if all(map(same, pics)) and (pics or not used):
            break
        i += 1
    have = {p.name.lower() for p in used}
    saved, already = [], []
    for f in files:
        name = f.stem + tail + f.suffix
        if name.lower() in have:
            already.append(name)
            continue
        with open(f, "rb") as src, open(folder / name, "xb") as dst:   # x: もうあるファイルには書かない
            shutil.copyfileobj(src, dst)
        shutil.copystat(f, folder / name)
        have.add(name.lower())
        saved.append(name)
    return saved, already
