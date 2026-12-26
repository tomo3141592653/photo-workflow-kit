"""写真ファイルを開く・撮影日時を読む・縮小画像を作る"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

PICTURE = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".heif"}
RAW = {".arw", ".nef", ".cr2", ".cr3", ".dng", ".raf", ".orf", ".rw2", ".pef", ".srw", ".nrw", ".3fr", ".iiq"}

CLOSED = set()   # 部品が入っていないので開けない拡張子
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    CLOSED = {".heic", ".heif"}
    PICTURE -= CLOSED
try:
    import rawpy
except ImportError:
    rawpy = None


def load(path):
    """向きを直した RGB の画像"""
    path = Path(path)
    if path.suffix.lower() in RAW:
        if rawpy is None:
            raise RuntimeError(f"RAW を開くには uv sync --extra raw が要ります: {path}")
        with rawpy.imread(str(path)) as r:
            return Image.fromarray(r.postprocess(use_camera_wb=True))
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if icc:   # Display P3 や Adobe RGB のまま設定だけ落とすと、色がくすむ
            try:
                return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"),
                                                 outputMode="RGB")
            except (ImageCms.PyCMSError, OSError) as e:
                print(f"色の設定を読めないので、そのまま使います: {path}（{e}）")
        return im.convert("RGB")


def _clean(s):
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d):(\d\d):(\d\d)", str(s or ""))
    return "{}-{}-{} {}:{}:{}".format(*m.groups()) if m and m[1] != "0000" else ""


def info(path):
    """(撮影日時 か 空, 幅, 高さ)"""
    path = Path(path)
    if path.suffix.lower() in RAW:
        if rawpy is None:
            return "", 0, 0
        with rawpy.imread(str(path)) as r:   # ExifTool が無いとき。大きさだけは分かる
            return "", r.sizes.width, r.sizes.height
    with Image.open(path) as im:
        ex = im.getexif()
        # 更新日時（0x0132）は使わない。スキャンや書き出しをした日が、撮影日になってしまう
        taken = _clean(ex.get_ifd(0x8769).get(0x9003))
        w, h = im.size
        return (taken, h, w) if ex.get(0x0112, 1) >= 5 else (taken, w, h)


def raw_info(paths):
    """RAW の撮影日時と大きさを ExifTool で読む。無ければ空"""
    if not paths or not shutil.which("exiftool"):
        return {}
    out = {}
    # ファイル名は標準入力で渡す（数が多いと、Windows では命令の長さの上限を超える）
    r = subprocess.run(["exiftool", "-j", "-n", "-fast2", "-charset", "filename=utf8", "-DateTimeOriginal", "-ImageSize", "-@", "-"],
                       input="\n".join(map(str, paths)), capture_output=True, encoding="utf-8", timeout=600)
    for x in json.loads(r.stdout or "[]"):
        wh = str(x.get("ImageSize") or "0 0").replace("x", " ").split()
        out[str(Path(x["SourceFile"]))] = (_clean(x.get("DateTimeOriginal")), int(float(wh[0])), int(float(wh[1])))
    return out


def jpeg(im, long_side, quality=85):
    """縮めた JPEG のバイト列。画素だけを書くので、位置情報などのメタデータは入らない"""
    im = im.copy()
    im.thumbnail((long_side, long_side), Image.LANCZOS)
    clean = Image.new("RGB", im.size)
    clean.paste(im)
    b = io.BytesIO()
    clean.save(b, "JPEG", quality=quality, optimize=True)
    return b.getvalue()


def _write(p, data):
    """途中まで書いたファイルを、ほかの処理に読ませない。画面は同じ画像を同時に2つ頼むことがあるので、一時ファイルの名前は分ける"""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


def preview(cfg, pid, path, long_side):
    """縮小画像の置き場所。無ければ作る"""
    p = cfg["data_dir"] / "preview" / str(long_side) / pid[:2] / f"{pid}.jpg"
    if not p.exists():
        _write(p, jpeg(load(path), long_side))
    return p


_full = threading.Lock()   # 2400万画素を開くと100MBほど使うので、直すのは1枚ずつ
KEEP_FULL = 60             # 直した原寸の控えを残す枚数。1枚5〜15MB


def full(cfg, path):
    """原寸の JPEG のバイト列（手元の画面で傷やピントを見る用）。JPEG はファイルのまま返すので、位置情報なども入っている。公開には使わない。
    HEIC・RAW・TIFF などは、画素数を変えずに JPEG に直す"""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"元のファイルがありません: {path}")
    with open(path, "rb") as f:
        head = f.read(3)
        if head == b"\xff\xd8\xff":
            return head + f.read()
    st = path.stat()
    d = cfg["data_dir"] / "preview" / "full"
    p = d / (hashlib.sha256(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16] + ".jpg")
    with _full:
        if not p.exists():
            im = load(path)
            _write(p, jpeg(im, max(im.size), 95))
            for old in sorted(d.glob("*.jpg"), key=lambda x: x.stat().st_mtime, reverse=True)[KEEP_FULL:]:
                old.unlink()
        return p.read_bytes()
