"""設定。config.toml が無ければ config.example.toml の値で動く"""
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(path=None):
    with open(ROOT / "config.example.toml", "rb") as f:
        c = tomllib.load(f)
    path = Path(path or os.environ.get("KIT_CONFIG") or ROOT / "config.toml").expanduser().resolve()
    if path.exists():
        with open(path, "rb") as f:
            for k, v in tomllib.load(f).items():
                if k not in c:
                    raise SystemExit(f"{path}: 知らない項目です: {k}")
                if isinstance(v, dict):
                    if extra := set(v) - set(c[k]):
                        raise SystemExit(f"{path}: [{k}] に知らない項目があります: {', '.join(sorted(extra))}")
                    c[k] |= v
                else:
                    c[k] = v
    elif os.environ.get("KIT_CONFIG"):
        raise SystemExit(f"設定がありません: {path}")
    base = path.parent
    c["data_dir"] = (base / Path(c["data_dir"]).expanduser()).resolve()
    c["site_dir"] = (base / Path(c["site_dir"]).expanduser()).resolve()
    c["photo_dirs"] = [(base / Path(d).expanduser()).resolve() for d in c["photo_dirs"]]
    return c
