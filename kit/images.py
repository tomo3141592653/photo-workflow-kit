"""写真ファイルを開く・撮影日時を読む・縮小画像を作る"""
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

PICTURE = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".heif"}
RAW = {".arw", ".nef", ".cr2", ".cr3", ".dng", ".raf", ".orf", ".rw2"}

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    PICTURE -= {".heic", ".heif"}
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
        return ImageOps.exif_transpose(im).convert("RGB")


def _clean(s):
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d):(\d\d):(\d\d)", str(s or ""))
    return "{}-{}-{} {}:{}:{}".format(*m.groups()) if m and m[1] != "0000" else ""


def info(path):
    """(撮影日時 か 空, 幅, 高さ)"""
    path = Path(path)
    if path.suffix.lower() in RAW:
        return raw_info([path]).get(str(path), ("", 0, 0))
    with Image.open(path) as im:
        ex = im.getexif()
        taken = _clean(ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132))
        w, h = im.size
        return (taken, h, w) if ex.get(0x0112, 1) >= 5 else (taken, w, h)


def raw_info(paths):
    """RAW の撮影日時は exiftool で読む。無ければ空（同じ名前の JPG との突き合わせが甘くなる）"""
    if not paths or not shutil.which("exiftool"):
        return {}
    out = {}
    for i in range(0, len(paths), 200):
        r = subprocess.run(["exiftool", "-j", "-n", "-fast2", "-charset", "filename=utf8", "-DateTimeOriginal", "-ImageSize",
                            "--", *map(str, paths[i:i + 200])], capture_output=True, text=True, timeout=600)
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


def preview(cfg, pid, path, long_side):
    """縮小画像の置き場所。無ければ作る"""
    p = cfg["data_dir"] / "preview" / str(long_side) / pid[:2] / f"{pid}.jpg"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(jpeg(load(path), long_side))
        tmp.replace(p)
    return p
