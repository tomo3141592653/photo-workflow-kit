"""写真を、整理して・選んで・投稿するまで

  python -m kit demo                       見本の絵で試す（demo/ に作る）
  python -m kit scan                       1 写真の置き場を見て台帳を作る
  python -m kit posted フォルダ            1 この道具を使う前に公開した写真を、投稿済みとして入れる（scan のあと）
  python -m kit match フォルダ [--yes]     1 公開した写しに撮影日時が無いとき、元の写真を探して投稿済みにする（embed のあと）
  python -m kit stars                      1 写真の隣の .xmp に付いた星を読む
  python -m kit embed                      1 特徴を付ける
  python -m kit learn                      2 好みのモデルを学ばせる（出した写真がたまってから）
  python -m kit pick [--entry 名前]        2 束の下書きと、番号付きの一覧の画像を作る
  python -m kit look 束 番号…              2 迷う写真だけを大きく並べ直す
  python -m kit keep 束 番号… | --all      2 残す番号を決めて、採用の画面に出す
  python -m kit close 束                   見終わった束・使わない下書きを片付ける
  python -m kit stats                      選び方ごとに、見せた枚数と採用された枚数
  python -m kit backup フォルダ            台帳の控えを取る
  python -m kit serve                      3・4 採用の画面と投稿の画面
  python -m kit export フォルダ [--tag edit]   採用した写真の写しを作る（現像ソフト用）
  python -m kit edited 写真の番号 ファイル  加工版を結び付ける（投稿には加工版を使う）
"""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from . import config, db, embed, export, index, learn, match, pick, stars


def main(argv=None):
    for f in (sys.stdout, sys.stderr):   # 日本語を出せない設定の端末でも止まらないように
        f.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m kit", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="命令")
    for name in ("demo", "embed", "learn", "serve", "stars", "stats"):
        sub.add_parser(name)
    p = sub.add_parser("scan"); p.add_argument("--fewer", action="store_true", help="写真が大きく減っていても続ける")
    p = sub.add_parser("posted"); p.add_argument("folder", type=Path)
    p = sub.add_parser("match"); p.add_argument("folder", type=Path); p.add_argument("--yes", action="store_true")
    p.add_argument("--skip", type=int, nargs="*", default=[], help="違う写真だった番号")
    p = sub.add_parser("pick"); p.add_argument("--entry", choices=pick.ENTRIES)
    p = sub.add_parser("look"); p.add_argument("batch"); p.add_argument("numbers", type=int, nargs="+")
    p = sub.add_parser("keep"); p.add_argument("batch"); p.add_argument("numbers", type=int, nargs="*")
    p.add_argument("--all", action="store_true"); p.add_argument("--note", default="")
    p = sub.add_parser("backup"); p.add_argument("folder", type=Path)
    p = sub.add_parser("close"); p.add_argument("batch")
    p = sub.add_parser("export"); p.add_argument("folder", type=Path); p.add_argument("--tag", help="config.toml の [tags] の左側の名前")
    p = sub.add_parser("edited"); p.add_argument("id"); p.add_argument("file", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "demo":
        return demo()
    cfg = config.load(a.config)
    con = db.connect(cfg)
    if a.cmd == "scan":
        index.scan(cfg, con, fewer=a.fewer)
    elif a.cmd == "posted":
        root, n = a.folder.expanduser().resolve(), 0
        for r in con.execute("select id, files from photos where alive=1").fetchall():
            if any(Path(f).is_relative_to(root) for f in json.loads(r["files"])):
                s = db.state(con, r["id"])
                if not s or s["stage"] != "posted":
                    db.set_stage(con, r["id"], "posted")
                    n += 1
        print(f"{n} 枚を投稿済みにしました")
    elif a.cmd == "stars":
        stars.read(cfg, con)
    elif a.cmd == "match":
        found = match.find(cfg, con, a.folder)
        print(f"写し {len(found)} 枚のうち、元が見つかったのは {sum(bool(b) for _, b, _ in found)} 枚")
        for x, b, _ in found:
            if not b:
                print(f"元が見つかりません: {x['path']}")
        if a.yes:
            match.apply(con, found, a.skip)
        else:
            print("左右が同じ写真かを確かめてから、--yes を付けて動かしてください（違う番号は --skip）", *match.pairs(cfg, found), sep="\n")
    elif a.cmd == "embed":
        embed.build(cfg, con)
    elif a.cmd == "learn":
        learn.run(cfg, con)
    elif a.cmd == "pick":
        for f in pick.sheets(cfg, con, pick.make(cfg, con, a.entry)):
            print(f)
    elif a.cmd == "look":
        for f in pick.sheets(cfg, con, a.batch, a.numbers, cols=4, rows=3, cell=560):
            print(f)
    elif a.cmd == "keep":
        if bool(a.numbers) == a.all:
            ap.error("残す番号か --all のどちらかを渡してください")
        print(f"{pick.keep(con, a.batch, None if a.all else a.numbers, a.note)} 枚を画面に出しました")
    elif a.cmd == "stats":
        for name, n, made, seen, took in pick.stats(con):
            print(f"{name}: 束 {n}、作った {made} 枚、見せた {seen} 枚、採用 {took} 枚" + (f"（{took / seen:.1%}）" if seen else ""))
    elif a.cmd == "backup":
        print(db.backup(con, a.folder))
    elif a.cmd == "close":
        pick.close(con, a.batch)
    elif a.cmd == "export":
        if a.tag and a.tag not in cfg["tags"]:
            ap.error(f"タグは {', '.join(cfg['tags'])} のどれかです")
        for r in con.execute("select id, tags from state where stage='picked' order by at").fetchall():
            if not a.tag or a.tag in json.loads(r["tags"]):
                print(r["id"], *sum(export.copy_group(db.photo(con, r["id"])["files"], a.folder), []))
    elif a.cmd == "edited":
        if not a.file.is_file():
            ap.error(f"ファイルがありません: {a.file}")
        db.set_fields(con, a.id, edited=str(a.file.resolve()))
    elif a.cmd == "serve":
        serve(cfg)


def serve(cfg):
    from . import server
    s = server.make(cfg)
    print(f"http://{cfg['server']['host']}:{s.server_port}/")
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass


def demo():
    from . import demo as d
    root = config.ROOT / "demo"
    conf = root / "config.toml"
    if not conf.exists():
        d.make(root / "photos")
        conf.write_text('photo_dirs = ["photos"]\n[pick]\nmin_long_side = 1000\nkinds = 12\nper_kind = 3\n', encoding="utf-8")
    cfg = config.load(conf)
    con = db.connect(cfg)
    index.scan(cfg, con)
    embed.build(cfg, con)
    if not con.execute("select 1 from batches").fetchone():
        for ago in (2, 1, 0):   # 束を切り替えられるように、3日分
            pick.keep(con, pick.make(cfg, con, today=date.today() - timedelta(ago)))
    con.close()
    serve(cfg)


if __name__ == "__main__":
    main()
