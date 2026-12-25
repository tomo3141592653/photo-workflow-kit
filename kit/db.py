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
  title text not null default '', edited text, url text, remote text);
create table if not exists batches(
  name text primary key, created real not null, entry text not null, note text not null default '',
  open int not null default 0, items text not null);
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


def set_stage(con, pid, stage, url=None, remote=None):
    """段を変える。stage=None で候補に戻す。タグ・題・加工版は、どの段へ移しても残る（「許可待ち」が黙って外れないように）"""
    photo(con, pid)
    if stage is not None and stage not in STAGES:
        raise ValueError(f"段は {', '.join(STAGES)} のどれかです")
    con.execute("""insert into state(id, stage, at, url, remote) values(?,?,?,?,?) on conflict(id) do update set
        stage=excluded.stage, at=excluded.at, url=excluded.url, remote=excluded.remote""", [pid, stage, time.time(), url, remote])
    con.commit()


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
