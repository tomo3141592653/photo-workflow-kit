"""台帳（SQLite 1つ）。写真がどの段にあるかはここが正本で、元の写真は動かさない

段: 候補（束に入っている）→ picked 採用 → posted 投稿済み / skipped 見送り
"""
import json
import sqlite3
import time

STAGES = ("picked", "posted", "skipped")
SCHEMA = """
create table if not exists photos(
  id text primary key, path text not null, files text not null, taken text, w int, h int, alive int not null default 1);
create index if not exists photos_taken on photos(taken);
create table if not exists seen_files(path text primary key, size int, mtime real, id text, taken text, w int, h int);
-- 写真のファイル（中身の番号）→ 写真の番号。ファイルが書き換わっても、写真の番号は変えない
create table if not exists aliases(file text primary key, photo text not null);
create table if not exists vecs(id text not null, model text not null, v blob not null, primary key(id, model));
create table if not exists state(
  id text primary key, stage text, at real not null, tags text not null default '[]',
  title text not null default '', edited text);
-- 投稿先ごとの記録。段が posted なのにここに無い写真は、この道具を使う前に公開したもの
create table if not exists posts(id text not null, publisher text not null, url text, remote text, at real not null, primary key(id, publisher));
-- 星など、本人が気に入っている印
create table if not exists liked(id text primary key);
create table if not exists batches(
  name text primary key, created real not null, entry text not null, note text not null default '',
  open int not null default 0, items text not null);
-- 束をどこまで見たか（n は先頭からの枚数）。done は見終わった印
create table if not exists progress(name text primary key, n int not null, done int not null);
-- 見せた束の記録。束を片付けても残し、選び方ごとの採用数を数える（items は見せた写真、made はその前の枚数）
create table if not exists shown(name text primary key, at real not null, entry text not null, made int not null, items text not null);
create table if not exists passed(id text primary key, at real not null);
"""


def connect(cfg):
    cfg["data_dir"].mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(cfg["data_dir"] / "kit.sqlite", timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def photo(con, pid):
    r = con.execute("select * from photos where id=?", [pid]).fetchone()
    if not r:
        raise KeyError(f"台帳に無い写真です: {pid}")
    return dict(r) | {"files": json.loads(r["files"])}


def state(con, pid):
    r = con.execute("select * from state where id=?", [pid]).fetchone()
    return dict(r) | {"tags": json.loads(r["tags"])} if r else None


def posts(con, pid):
    """{投稿先: 記録}"""
    return {r["publisher"]: dict(r) for r in con.execute("select * from posts where id=?", [pid])}


def add_post(con, pid, publisher, url, remote):
    """1か所でも出したら投稿済み"""
    con.execute("insert or replace into posts values(?,?,?,?,?)", [pid, publisher, url, remote, time.time()])
    set_stage(con, pid, "posted")


def drop_post(con, pid, publisher):
    """全部の投稿先から取り下げたら、採用に戻す"""
    con.execute("delete from posts where id=? and publisher=?", [pid, publisher])
    set_stage(con, pid, "posted" if posts(con, pid) else "picked")


def set_stage(con, pid, stage):
    """段を変える。stage=None で候補に戻す。タグ・題・加工版は、どの段へ移しても残る（「許可待ち」が黙って外れないように）"""
    photo(con, pid)
    if stage is not None and stage not in STAGES:
        raise ValueError(f"段は {', '.join(STAGES)} のどれかです")
    con.execute("""insert into state(id, stage, at) values(?,?,?) on conflict(id) do update set
        stage=excluded.stage, at=excluded.at""", [pid, stage, time.time()])
    con.commit()


def backup(con, folder):
    """台帳の控え。動いている間でも、途中の状態にならない"""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / time.strftime("kit-%Y%m%d-%H%M%S.sqlite")
    to = sqlite3.connect(p)
    con.backup(to)
    to.close()
    return p


def set_fields(con, pid, **kw):
    """tags・title・edited を書き替える（段に入っている写真だけ）"""
    s = state(con, pid)
    if not s or not s["stage"]:
        raise ValueError("先に採用してください")
    for k, v in kw.items():
        if k not in ("tags", "title", "edited"):
            raise ValueError(f"書き替えられない項目です: {k}")
        con.execute(f"update state set {k}=? where id=?", [json.dumps(v, ensure_ascii=False) if k == "tags" else v, pid])
    con.commit()
