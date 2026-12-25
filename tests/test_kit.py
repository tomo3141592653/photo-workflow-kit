import json
import shutil
import threading
import urllib.error
import urllib.request
from datetime import date

import numpy as np
import pytest
from PIL import Image

from kit import config, db, demo, embed, export, images, index, pick, publish, server


def shot(path, taken="2020:01:02 03:04:05", color=(200, 30, 30), size=(300, 200), gps=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    ex = Image.Exif()
    if taken:
        ex.get_ifd(0x8769)[0x9003] = taken
    if gps:
        ex.get_ifd(0x8825).update({1: "N", 2: (35.0, 41.0, 0.0), 3: "E", 4: (139.0, 41.0, 0.0)})
    Image.new("RGB", size, color).save(path, "JPEG", exif=ex)


@pytest.fixture
def kit(tmp_path):
    (tmp_path / "photos").mkdir()
    (tmp_path / "config.toml").write_text(
        'photo_dirs = ["photos"]\n[pick]\nmin_long_side = 100\nkinds = 6\nper_kind = 4\n', encoding="utf-8")
    cfg = config.load(tmp_path / "config.toml")
    con = db.connect(cfg)
    yield cfg, con, tmp_path / "photos"
    con.close()


@pytest.fixture(scope="session")
def pictures(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    demo.make(d, 90, shrink=6)
    return d


def build(cfg, con):
    index.scan(cfg, con, log=lambda *_: None)
    embed.build(cfg, con, log=lambda *_: None)
    return [r["id"] for r in con.execute("select id from photos where alive=1 order by path")]


# ── 整理する ──

def test_moved_file_keeps_its_record(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "picked")
    (d / "2020").mkdir()
    (d / "a.jpg").rename(d / "2020" / "renamed.jpg")
    assert build(cfg, con) == [pid]
    assert db.photo(con, pid)["path"].endswith("renamed.jpg") and db.state(con, pid)["stage"] == "picked"


def test_missing_folder_does_not_empty_the_index(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    build(cfg, con)
    (d / "a.jpg").unlink()
    d.rmdir()
    with pytest.raises(SystemExit):
        index.scan(cfg, con)
    assert con.execute("select count(*) from photos where alive=1").fetchone()[0] == 1


def f(path, pid, taken):
    return (path, 1, 0.0, pid, taken, 10, 10)


def test_raw_and_jpg_are_one_photo_only_with_the_same_time():
    same = index._group([f("/p/A.JPG", "j", "2011"), f("/p/A.ARW", "r", "2011")])
    assert [(x[0], json.loads(x[2])) for x in same] == [("j", ["/p/A.JPG", "/p/A.ARW"])]
    other = index._group([f("/p/A.JPG", "j", "2011"), f("/p/A.ARW", "r", "2016")])
    assert sorted(x[0] for x in other) == ["j", "r"]


def test_unknown_config_key_stops(tmp_path):
    (tmp_path / "c.toml").write_text("photo_dir = 'x'\n")
    with pytest.raises(SystemExit, match="photo_dir"):
        config.load(tmp_path / "c.toml")


# ── 選ぶ ──

def test_batches(kit, pictures):
    cfg, con, d = kit
    shutil.copytree(pictures, d, dirs_exist_ok=True)
    build(cfg, con)
    first = pick.make(cfg, con, today=date(2026, 1, 1), log=lambda *_: None)
    items = [x["id"] for x in pick.batch(con, first)["items"]]
    assert 6 <= len(items) <= 24 and len(set(items)) == len(items)
    assert all(p.exists() for p in pick.sheets(cfg, con, first))
    assert pick.keep(con, first, [0, 2]) == 2
    with pytest.raises(SystemExit):
        pick.keep(con, first, [0])
    # 見せた写真も、残さなかった写真も、しばらくは次の束に出ない
    second = pick.make(cfg, con, today=date(2026, 1, 2), log=lambda *_: None)
    assert not set(items) & {x["id"] for x in pick.batch(con, second)["items"]}
    con.execute("update passed set at=0")
    con.commit()
    pick.close(con, second)
    con.execute("delete from passed where at > 0")
    con.commit()
    third = {x["id"] for x in pick.batch(con, pick.make(cfg, con, today=date(2026, 1, 3), log=lambda *_: None))["items"]}
    assert third and not {items[0], items[2]} & third


@pytest.mark.parametrize("entry", pick.ENTRIES)
def test_entries_after_learning(kit, pictures, entry):
    cfg, con, d = kit
    shutil.copytree(pictures, d, dirs_exist_ok=True)
    ids = build(cfg, con)
    for i in ids[:25]:
        db.set_stage(con, i, "picked")
    for i in ids[25:30]:
        db.set_stage(con, i, "skipped")
    got = {x["id"] for x in pick.batch(con, pick.make(cfg, con, entry, today=date(2026, 1, 1), log=lambda *_: None))["items"]}
    assert got and not got & set(ids[:30])


def test_taste_prefers_what_was_picked():
    rng = np.random.default_rng(0)
    good, rest = rng.normal([1, 0, 0], .2, (60, 3)), rng.normal([0, 1, 0], .2, (300, 3))
    X = embed.unit(np.vstack([good, rest]))
    s = pick.taste(X, np.arange(30), np.arange(60, 70), rng)
    assert s[30:60].mean() > s[70:].mean() + 1
    assert pick.taste(X, np.arange(5), np.array([], int), rng) is None


def test_like_posted_uses_time_for_the_same_scene():
    cfg = {"pick": {"same_photo": .96, "same_scene": .9, "same_scene_minutes": 15}}
    X = embed.unit(np.array([[1, 0], [1, .4], [1, .4], [1, .1]], np.float32))
    rows = [{"taken": t} for t in ("2020-01-01 10:00:00", "2020-01-01 10:05:00", "2021-01-01 10:00:00", "")]
    assert [pick.like_posted(cfg, X, rows, i, np.array([0])) for i in (1, 2, 3)] == [True, False, True]


# ── 採用する ──

def test_export_numbers_the_whole_group(tmp_path):
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir(), out.mkdir()
    (src / "A.JPG").write_bytes(b"jpg"), (src / "A.ARW").write_bytes(b"raw")
    (out / "a.arw").write_bytes(b"xxx")   # 別の年の、同じ名前の写真
    files = [src / "A.JPG", src / "A.ARW"]
    assert export.copy_group(files, out) == (["A-2.JPG", "A-2.ARW"], [])
    assert export.copy_group(files, out) == ([], ["A-2.JPG", "A-2.ARW"])
    assert (out / "a.arw").read_bytes() == b"xxx"


# ── 投稿する ──

def test_post_and_unpost(kit):
    cfg, con, d = kit
    shot(d / "home.jpg", gps=True, size=(3000, 2000))
    pid, = build(cfg, con)
    with pytest.raises(ValueError):
        publish.post(cfg, con, pid)
    db.set_stage(con, pid, "picked")
    db.set_fields(con, pid, title="朝", tags=[publish.BLOCK])
    with pytest.raises(ValueError, match=publish.BLOCK):
        publish.post(cfg, con, pid)
    db.set_fields(con, pid, tags=[])
    publish.post(cfg, con, pid)
    site = cfg["site_dir"]
    for p in (site / "photos").glob("*.jpg"):
        with Image.open(p) as im:
            assert not im.getexif() and max(im.size) <= cfg["publish"]["long_side"]
    text = (site / "photos.json").read_text(encoding="utf-8")
    assert json.loads(text)["photos"] == [{"id": pid, "title": "朝", "date": "2020-01-02", "w": 2400, "h": 1600}]
    assert "home" not in text
    publish.unpost(cfg, con, pid)
    assert db.state(con, pid)["stage"] == "picked" and not list((site / "photos").iterdir())


def test_failed_post_stays_picked(kit, monkeypatch):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "picked")

    class Broken:
        @staticmethod
        def publish(*a):
            raise RuntimeError("つながりません")
    monkeypatch.setattr(publish, "backend", lambda cfg: Broken)
    with pytest.raises(RuntimeError):
        publish.post(cfg, con, pid)
    assert db.state(con, pid)["stage"] == "picked"


def test_edited_version_is_posted(kit, tmp_path):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "picked")
    shot(tmp_path / "edited.jpg", color=(10, 10, 220))
    db.set_fields(con, pid, edited=str(tmp_path / "edited.jpg"))
    publish.post(cfg, con, pid)
    r, _, b = Image.open(cfg["site_dir"] / "photos" / f"{pid}.jpg").getpixel((5, 5))
    assert b > 200 > r


def test_rotated_photo_is_upright(tmp_path):
    ex = Image.Exif()
    ex[0x0112] = 6
    Image.new("RGB", (300, 200)).save(tmp_path / "r.jpg", exif=ex)
    assert images.info(tmp_path / "r.jpg")[1:] == (200, 300) == images.load(tmp_path / "r.jpg").size


# ── 画面の API ──

@pytest.fixture
def web(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    s = server.make(cfg, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(path, body=None, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_port}{path}", headers=headers,
                                   data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(r) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    yield call, pid
    s.shutdown()
    s.server_close()


def test_api(web):
    call, pid = web
    ok = {"X-Kit": "1"}
    assert call("/api/stage", {"id": pid, "to": "picked"}, **ok)[0] == 200
    assert call("/api/stage", {"id": pid, "to": "posted"}, **ok)[0] == 400   # 投稿せずに投稿済みにはできない
    assert json.loads(call("/api/photos")[1])["photos"][0]["stage"] == "picked"
    assert call(f"/img/{pid}/480")[1][:2] == b"\xff\xd8"
    assert call("/api/post", {"id": pid}, **ok)[0] == 200
    assert call("/site/")[0] == 200


def test_other_sites_and_paths_are_refused(web):
    call, pid = web
    assert call("/api/stage", {"id": pid, "to": "picked"})[0] == 403
    assert call("/api/photos", Host="evil.example")[0] == 403
    for p in ("/../config.toml", "/%2e%2e/config.toml", "/site/../config.toml", "/site/%2e%2e/data/kit.sqlite"):
        assert call(p)[0] == 404
