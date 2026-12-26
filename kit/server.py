"""3 採用の画面と投稿の画面を出すサーバー（標準ライブラリだけ）。1人で使う前提で、ログインは無い"""
import hashlib
import json
import os
import re
import sqlite3
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import db, images, pick, publish
from .config import ROOT

# OS の設定に任せると、Windows で .js が文字として送られて動かないことがある
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8", ".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
        ".svg": "image/svg+xml"}
ID = re.compile(r"[0-9a-f]{16}")
_write = threading.Lock()   # 書き込みは1つずつ（二重に押されても二重に投稿しない）


def _edited_key(path):
    """加工版の縮小画像の名前。ファイルが差し替わると変わる"""
    try:
        return hashlib.sha256(f"{path}{os.path.getmtime(path)}".encode()).hexdigest()[:16]
    except OSError:
        raise ValueError(f"加工版のファイルがありません: {path}")


def _items(rows, posts):
    return [{"id": r["id"], "taken": r["taken"], "name": r["path"].replace("\\", "/").rsplit("/", 1)[-1],
             "w": r["w"], "h": r["h"], "stage": r["stage"], "tags": json.loads(r["tags"] or "[]"), "title": r["title"] or "",
             "v": _edited_key(r["edited"]) if r["edited"] and os.path.exists(r["edited"]) else "",
             "edited": bool(r["edited"]), "posts": posts.get(r["id"], {})} for r in rows]


def photos(cfg, con, name=None):
    """画面に出す写真: 開いている束（name。無ければいちばん新しい束）の候補と、段に入っている写真"""
    q = "select p.id, p.path, p.taken, p.w, p.h, s.stage, s.tags, s.title, s.edited from photos p left join state s on s.id=p.id where p.id=?"
    shelf = pick.shelf(con)
    name = name if name in {b["name"] for b in shelf} else shelf[0]["name"] if shelf else None
    ids = [x["id"] for x in pick.batch(con, name)["items"]] if name else []
    stage = [r["id"] for r in con.execute("select id from state where stage is not null order by at desc")]
    out = [r for i in dict.fromkeys(ids + stage) for r in con.execute(q, [i])]
    posts = {}
    for r in con.execute("select id, publisher, url from posts"):
        posts.setdefault(r["id"], {})[r["publisher"]] = r["url"] or ""
    return {"batches": shelf, "batch": name, "ids": ids, "photos": _items(out, posts), "tags": cfg["tags"], "block": publish.BLOCK,
            "near": cfg["pick"]["same_scene"],
            "publishers": [{"name": n, "label": getattr(publish.backend(n), "LABEL", n)} for n in cfg["publishers"]]}


def act(cfg, con, path, b):
    pid = str(b.get("id", ""))
    if path == "/api/seen":
        n, done = b.get("n", 0), b.get("done")
        if type(n) is not int or n < 0 or done not in (None, True, False):
            raise ValueError("見た枚数の形が違います")
        if (name := str(b.get("batch", ""))) not in {r["name"] for r in con.execute("select name from batches")}:
            raise ValueError("束がありません")
        return pick.seen(con, name, n, done)
    if not ID.fullmatch(pid):
        raise ValueError("写真の番号が変です")
    if path == "/api/stage":
        s = db.state(con, pid)
        if "posted" in (b.get("to"), s and s["stage"]):
            raise ValueError("投稿と取り下げは投稿の画面でします")
        db.set_stage(con, pid, b.get("to"))
        if s is None and b.get("to") and cfg["publish"]["ask_first"]:
            db.set_fields(con, pid, tags=[publish.BLOCK])
        return {"tags": db.state(con, pid)["tags"]}
    elif path == "/api/tags":
        # 一覧を丸ごと受け取ると、開いたままの古い画面が、ほかで付けたタグを消してしまう
        t, s = b.get("tag"), db.state(con, pid)
        if t not in cfg["tags"]:
            raise ValueError(f"タグは {', '.join(cfg['tags'])} のどれかです")
        tags = [x for x in (s["tags"] if s else []) if x != t] + ([t] if b.get("on") else [])
        db.set_fields(con, pid, tags=tags)
        return {"tags": tags}
    elif path == "/api/title":
        db.set_fields(con, pid, title=str(b.get("title", "")).strip()[:200])
    elif path == "/api/post":
        return {"url": publish.post(cfg, con, pid, b.get("publisher"))}
    elif path == "/api/unpost":
        publish.unpost(cfg, con, pid, b.get("publisher"))
    else:
        raise KeyError("ありません")
    return {}


class Handler(BaseHTTPRequestHandler):
    cfg = None

    def log_message(self, *a):
        pass

    def _host_ok(self):
        """ほかのサイトがブラウザ経由でこの画面を操作するのを防ぐ（DNS リバインディング・CSRF）"""
        host = re.sub(r":\d+$", "", self.headers.get("Host", "")).lower()
        return host in {"127.0.0.1", "localhost", *(h.lower() for h in self.cfg["server"]["allowed_hosts"])}

    def _send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, base, rel):
        p = (base / rel).resolve()
        if not p.is_relative_to(base.resolve()) or not p.is_file():
            return self._send(404, {"error": "ありません"})
        self._send(200, p.read_bytes(), MIME.get(p.suffix.lower(), "application/octet-stream"), "no-cache")

    def _run(self, fn):
        if not self._host_ok():
            return self._send(403, {"error": "このホスト名では開けません（config.toml の allowed_hosts）"})
        con = db.connect(self.cfg)
        try:
            fn(con)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except KeyError as e:
            self._send(404, {"error": str(e.args[0])})
        except ValueError as e:
            self._send(400, {"error": str(e)})
        except (Exception, SystemExit) as e:
            if not isinstance(e, sqlite3.Error):
                traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {e}"})
        finally:
            con.close()

    def do_GET(self):
        self._run(self._get)

    do_HEAD = do_GET

    def _get(self, con):
        u = urlparse(self.path)
        path, q = unquote(u.path), {k: v[0] for k, v in parse_qs(u.query).items()}
        if path == "/api/photos":
            return self._send(200, photos(self.cfg, con, q.get("batch")))
        if path == "/api/nearest":
            return self._send(200, {"items": [{"id": i, "sim": s} for i, s in pick.nearest(self.cfg, con, q.get("id", ""))]})
        if path == "/api/likes":
            name = q.get("batch", "")
            if name not in {r["name"] for r in con.execute("select name from batches")}:
                raise ValueError("束がありません")
            return self._send(200, {"likes": pick.likes(self.cfg, con, name)})
        if m := re.fullmatch(r"/img/([0-9a-f]{16})/full", path):
            s = db.state(con, m[1])
            data = images.full(self.cfg, s and s["edited"] or db.photo(con, m[1])["path"])
            return self._send(200, data, "image/jpeg", "private, max-age=600")
        if m := re.fullmatch(r"/img/([0-9a-f]{16})/(480|1600)", path):
            s = db.state(con, m[1])
            src = db.photo(con, m[1])["path"]
            if s and s["edited"]:
                p = images.preview(self.cfg, _edited_key(s["edited"]), s["edited"], int(m[2]))
            else:
                p = images.preview(self.cfg, m[1], src, int(m[2]))
            return self._send(200, p.read_bytes(), "image/jpeg", "private, max-age=86400")
        if path == "/site":
            self.send_response(301)
            self.send_header("Location", "/site/")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if path.startswith("/site/"):
            return self._file(self.cfg["site_dir"], path[6:] or "index.html")
        self._file(ROOT / "web", {"/": "index.html", "/post": "post.html"}.get(path, path.lstrip("/")))

    def do_POST(self):
        self._run(self._post)

    def _post(self, con):
        # この頭は、ほかのサイトのページからは事前の許可（CORS）なしに付けられない
        if self.headers.get("X-Kit") != "1":
            return self._send(403, {"error": "この画面からだけ操作できます"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            return self._send(413, {"error": "大きすぎます"})
        b = json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(b, dict):
            raise ValueError("形が違います")
        with _write:
            r = act(self.cfg, con, urlparse(self.path).path, b)
        self._send(200, r)


def make(cfg, port=None):
    h = type("H", (Handler,), {"cfg": cfg})
    return ThreadingHTTPServer((cfg["server"]["host"], cfg["server"]["port"] if port is None else port), h)
