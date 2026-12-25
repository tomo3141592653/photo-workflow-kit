"""採用した写真を、現像ソフトなどで開けるように1つのフォルダへ写す"""
import filecmp
import shutil
from pathlib import Path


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
    i = 1
    while True:
        tail = "" if i == 1 else f"-{i}"
        used = there.get((files[0].stem + tail).lower(), [])
        if all(map(same, used)):
            break
        i += 1
    have = {p.name.lower() for p in used}
    saved, already = [], []
    for f in files:
        name = f.stem + tail + f.suffix
        if name.lower() in have:
            already.append(name)
        else:
            shutil.copy2(f, folder / name)
            have.add(name.lower())
            saved.append(name)
    return saved, already
