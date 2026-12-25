"""設定。config.toml が無ければ config.example.toml の値で動く"""
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(path=None):
    with open(ROOT / "config.example.toml", "rb") as f:
        c = tomllib.load(f)
    given = path or os.environ.get("KIT_CONFIG")
    path = Path(given or ROOT / "config.toml").expanduser().resolve()
    if path.exists():
        with open(path, "rb") as f:
            mine = tomllib.load(f)
            for k, v in mine.items():
                if k in mine.get("publishers", ()) and isinstance(v, dict):
                    c[k] = v   # 投稿先の部品の設定
                    continue
                if k == "tags":
                    if "hold" not in v:
                        raise SystemExit(f"{path}: [tags] に hold が要ります（投稿を止める印）")
                    c[k] = v
                    continue
                if k not in c:
                    raise SystemExit(f"{path}: 知らない項目です: {k}")
                if isinstance(v, dict):
                    if extra := set(v) - set(c[k]):
                        raise SystemExit(f"{path}: [{k}] に知らない項目があります: {', '.join(sorted(extra))}")
                    c[k] |= v
                else:
                    c[k] = v
    elif given:
        raise SystemExit(f"設定がありません: {path}")
    if not isinstance(c["publishers"], list) or not c["publishers"]:
        raise SystemExit(f'{path}: publishers は ["folder"] のような一覧です')
    base = path.parent
    c["data_dir"] = (base / Path(c["data_dir"]).expanduser()).resolve()
    c["site_dir"] = (base / Path(c["site_dir"]).expanduser()).resolve()
    c["photo_dirs"] = [(base / Path(d).expanduser()).resolve() for d in c["photo_dirs"]]
    return c
