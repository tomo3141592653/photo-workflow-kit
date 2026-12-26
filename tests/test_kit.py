import io
import json
import shutil
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pytest
from PIL import Image, ImageCms

from kit import config, db, demo, embed, export, images, index, learn, match, pick, publish, server, stars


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
    same, _ = index._group([f("/p/A.JPG", "j", "2011"), f("/p/A.ARW", "r", "2011")])
    assert [(x[0], json.loads(x[2])) for x in same] == [("j", ["/p/A.JPG", "/p/A.ARW"])]
    other, _ = index._group([f("/p/A.JPG", "j", "2011"), f("/p/A.ARW", "r", "2016")])
    assert sorted(x[0] for x in other) == ["j", "r"]


def test_number_survives_added_jpg_and_split():
    raw = f("/p/A.ARW", "r", "2011")
    (one,), alias = index._group([raw])
    (both,), alias = index._group([raw, f("/p/A.JPG", "j", "2011")], alias)
    assert one[0] == both[0] == "r" and both[1] == "/p/A.JPG"
    # 別の写真だと分かって分かれても、番号は重ならない。もう一度見ても同じ番号
    files = [raw, f("/p/A.JPG", "j", "2020")]
    split, alias = index._group(files, alias)
    assert len({x[0] for x in split}) == 2
    assert {x[:2] for x in index._group(files, alias)[0]} == {x[:2] for x in split}


def test_copies_are_one_photo_and_not_exported_together():
    out, _ = index._group([f("/p/IMG.jpg", "j", ""), f("/q/trip.jpg", "j", "")])
    assert [json.loads(x[2]) for x in out] == [["/p/IMG.jpg"]]


def test_metadata_edit_keeps_the_record(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "posted")
    with Image.open(d / "a.jpg") as im:
        ex = im.getexif()
        ex[0x010E] = "caption"
        im.save(d / "a.jpg", exif=ex)
    assert build(cfg, con) == [pid]
    shot(d / "a.jpg", taken="2024:01:01 00:00:00", color=(1, 2, 3))   # 同じ名前の、別の写真
    assert build(cfg, con) != [pid]


def test_scans_with_white_borders_are_different(tmp_path):
    for n, c in (("a.tif", 0), ("b.tif", 90)):
        im = Image.new("RGB", (900, 900), "white")
        im.paste((c, c, c), (400, 440, 500, 445))
        im.save(tmp_path / n)
    a, b = tmp_path / "a.tif", tmp_path / "b.tif"
    assert a.stat().st_size == b.stat().st_size
    assert index.file_id(a, a.stat().st_size) != index.file_id(b, b.stat().st_size)


def test_skips_libraries_own_output_and_broken_links(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    shot(d / "Photos Library.photoslibrary" / "x.jpg", color=(1, 1, 1))
    cfg["site_dir"] = d / "site"
    shot(d / "site" / "y.jpg", color=(2, 2, 2))
    (d / "gone.jpg").symlink_to(d / "nowhere.jpg")
    log = []
    assert index.scan(cfg, con, log=log.append) == 1
    assert any("gone.jpg" in x for x in log)


def test_big_drop_stops(kit, pictures):
    cfg, con, d = kit
    shutil.copytree(pictures, d, dirs_exist_ok=True)
    index.scan(cfg, con, log=lambda *_: None)
    for p in sorted(d.iterdir())[:80]:
        p.unlink()
    with pytest.raises(SystemExit, match="減って"):
        index.scan(cfg, con)
    assert index.scan(cfg, con, log=lambda *_: None, fewer=True) == 10


def test_unknown_config_key_stops(tmp_path):
    (tmp_path / "c.toml").write_text("photo_dir = 'x'\n")
    with pytest.raises(SystemExit, match="photo_dir"):
        config.load(tmp_path / "c.toml")
    with pytest.raises(SystemExit):
        config.load(tmp_path / "typo.toml")
    (tmp_path / "s.toml").write_text("publishers = ['s3']\n[s3]\nbucket = 'x'\n")
    assert config.load(tmp_path / "s.toml")["s3"] == {"bucket": "x"}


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


def album(rng, days, signal):
    """1日ごとに場面が違い、その日の中で signal の向きに強い2枚を出したことにする"""
    X, taken, stage = [], [], []
    for d in range(days):
        x = rng.normal(0, 1, 12) + rng.normal(0, .6, (20, 12))
        order = np.argsort(-(x @ signal)) if signal is not None else rng.permutation(20)
        X.append(x)
        taken += [f"{2000 + d // 300}-{d % 300 // 28 + 1:02d}-{d % 28 + 1:02d} 10:00:00"] * 20
        stage += ["posted" if i in order[:2] else None for i in range(20)]
    return embed.unit(np.vstack(X).astype(np.float32)), taken, stage


def test_learns_the_choice_within_a_day():
    rng = np.random.default_rng(1)
    w, report = learn.train(*album(rng, 100, np.eye(12)[0]), log=lambda *_: None)
    assert w is not None and report["rank"] < .2 and np.argmax(w) == 0


def test_does_not_keep_a_model_that_does_not_work():
    rng = np.random.default_rng(1)
    w, report = learn.train(*album(rng, 100, None), log=lambda *_: None)
    assert w is None and report["high"] >= .5
    assert learn.train(*album(rng, 10, None), log=lambda *_: None) == (None, None)


def test_days_leave_out_near_copies_and_undecided():
    X = np.eye(14, dtype=np.float32)
    X[1] = X[0]   # 出した写真の書き出し
    stage = ["posted", None, "picked"] + [None] * 11
    d, = learn.days_of(X, ["2020-01-01 10:00:00"] * 14, stage)
    assert list(d["pos"]) == [0] and list(d["neg"]) == list(range(3, 14))


def test_gradient_is_right():
    """学習の式の傾きを、少しずらした値から求めたものと比べる"""
    from scipy.optimize import check_grad
    import scipy.optimize as so
    X, taken, stage = album(np.random.default_rng(2), 6, np.eye(12)[0])
    got = {}
    real, so.minimize = so.minimize, lambda f, x0, **k: got.update(f=f) or real(f, x0, **k)
    try:
        learn.fit(X, learn.days_of(X, taken, stage), np.array([0, 1]), np.array([2, 3, 4]), .01)
    finally:
        so.minimize = real
    x = np.random.default_rng(3).normal(0, 1, 12)
    assert check_grad(lambda w: got["f"](w)[0], lambda w: got["f"](w)[1], x) < 1e-4


def test_same_as_uses_time_for_the_same_scene():
    cfg = {"pick": {"same_photo": .96, "same_scene": .9, "same_scene_minutes": 15}}
    X = embed.unit(np.array([[1, 0], [1, .4], [1, .4], [1, .1]], np.float32))
    rows = [{"taken": t} for t in ("2020-01-01 10:00:00", "2020-01-01 10:05:00", "2021-01-01 10:00:00", "")]
    assert [pick.same_as(cfg, X, rows, i, np.array([0])) for i in (1, 2, 3)] == [True, False, True]


def test_one_shoot_and_one_subject_still_give_candidates():
    """1日に撮った、互いによく似た別の写真（鳥だけを撮る人など）"""
    rng = np.random.default_rng(0)
    X = embed.unit((rng.normal(0, .35, (400, 60)) + np.eye(60)[0] * 7).astype(np.float32))
    assert (X[:50] @ X[:50].T).min() > .7
    rows = [{"taken": f"2020-01-01 {8 + i // 60:02d}:{i % 60:02d}:00"} for i in range(400)]
    c = {"kinds": 4, "per_kind": 10, "per_day": 1, "same_photo": .99, "same_scene": .7, "same_scene_minutes": 2}
    assert len(pick._by_kind({"pick": c}, X, rows, np.arange(400))) == 4
    c["per_day"] = 0
    assert len(pick._by_kind({"pick": c}, X, rows, np.arange(400))) == 40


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


def test_export_never_overwrites(tmp_path):
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir(), out.mkdir()
    (src / "A.JPG").write_bytes(b"jpg"), (src / "B.JPG").write_bytes(b"jpg2")
    (out / "B.JPG").write_bytes(b"MY EDIT")
    export.copy_group([src / "A.JPG", src / "B.JPG"], out)
    assert (out / "B.JPG").read_bytes() == b"MY EDIT"
    # 現像ソフトが写しの隣に .xmp を置いても、写しは増えない。写真の無い .xmp の隣には置かない
    (src / "C.ARW").write_bytes(b"raw")
    export.copy_group([src / "C.ARW"], out)
    (out / "C.xmp").write_bytes(b"x")
    assert export.copy_group([src / "C.ARW"], out) == ([], ["C.ARW"])
    (out / "C.ARW").unlink()
    assert export.copy_group([src / "C.ARW"], out) == (["C-2.ARW"], [])


def test_going_back_keeps_tags_and_edited(kit, tmp_path):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "picked")
    db.set_fields(con, pid, tags=[publish.BLOCK], edited=str(tmp_path / "e.jpg"), title="題")
    db.set_stage(con, pid, None)
    assert server.photos(cfg, con)["photos"] == []
    db.set_stage(con, pid, "picked")
    s = db.state(con, pid)
    assert (s["tags"], s["title"], s["edited"]) == ([publish.BLOCK], "題", str(tmp_path / "e.jpg"))


# ── 投稿する ──

def test_posted_photo_is_compared_even_if_small_or_gone(kit):
    cfg, con, d = kit
    cfg["pick"]["min_long_side"] = 250
    shot(d / "old.jpg", size=(120, 80))
    shot(d / "new.jpg", size=(300, 200))
    index.scan(cfg, con, log=lambda *_: None)
    ids = {r["path"].rsplit("/", 1)[-1]: r["id"] for r in con.execute("select id, path from photos")}
    db.set_stage(con, ids["old.jpg"], "posted")
    embed.build(cfg, con, log=lambda *_: None)
    (d / "old.jpg").unlink()
    index.scan(cfg, con, log=lambda *_: None)
    assert [i for i, _ in pick.nearest(cfg, con, ids["new.jpg"])] == [ids["old.jpg"]]


def test_colors_are_converted(tmp_path):
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    # 赤と緑の原色の札を入れ替えた色の設定。変換していれば、緑が赤になる
    swapped = srgb.replace(b"rXYZ", b"tmp_", 1).replace(b"gXYZ", b"rXYZ", 1).replace(b"tmp_", b"gXYZ", 1)
    got = []
    for n, icc in (("a.jpg", srgb), ("b.jpg", swapped)):
        Image.new("RGB", (8, 8), (90, 160, 90)).save(tmp_path / n, icc_profile=icc, quality=98)
        got.append(images.load(tmp_path / n).getpixel((4, 4)))
    assert got[0] == pytest.approx((90, 160, 90), abs=4) and got[1] == pytest.approx((160, 90, 90), abs=4)


def test_post_and_unpost(kit):
    cfg, con, d = kit
    shot(d / "home.jpg", gps=True, size=(3000, 2000))
    pid, = build(cfg, con)
    with pytest.raises(ValueError):
        publish.post(cfg, con, pid)
    db.set_stage(con, pid, "picked")
    db.set_fields(con, pid, title="朝", tags=[publish.BLOCK])
    with pytest.raises(ValueError, match="許可待ち"):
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


def test_scan_date_is_not_the_shooting_date(tmp_path):
    ex = Image.Exif()
    ex[0x0132] = "2024:01:01 00:00:00"
    Image.new("RGB", (30, 20)).save(tmp_path / "scan.jpg", exif=ex)
    assert images.info(tmp_path / "scan.jpg")[0] == ""


def test_renaming_a_tag_keeps_the_block(kit, tmp_path):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "picked")
    server.act(cfg, con, "/api/tags", {"id": pid, "tag": "hold", "on": True})
    cfg["tags"] = {"hold": "Ask first", "client": "For client"}
    server.act(cfg, con, "/api/tags", {"id": pid, "tag": "client", "on": True})
    with pytest.raises(ValueError, match="Ask first"):
        publish.post(cfg, con, pid)
    (tmp_path / "t.toml").write_text("[tags]\nx = 'y'\n")
    with pytest.raises(SystemExit, match="hold"):
        config.load(tmp_path / "t.toml")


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
    assert call("/site/")[0] == call("/site")[0] == 200
    # 古い画面から別のタグを付けても、付いているタグは消えない
    assert call("/api/unpost", {"id": pid}, **ok)[0] == 200
    for t in ("hold", "print"):
        r = call("/api/tags", {"id": pid, "tag": t, "on": True}, **ok)
    assert json.loads(r[1])["tags"] == ["hold", "print"]
    assert call("/api/post", {"id": pid}, **ok)[0] == 400


def test_other_sites_and_paths_are_refused(web):
    call, pid = web
    assert call("/api/stage", {"id": pid, "to": "picked"})[0] == 403
    assert call("/api/photos", Host="evil.example")[0] == 403
    for p in ("/../config.toml", "/%2e%2e/config.toml", "/site/../config.toml", "/site/%2e%2e/data/kit.sqlite"):
        assert call(p)[0] == 404


# ── 別の環境に合わせて作り変えたときに見つかったこと ──

def test_heic_is_never_dropped_silently(kit, monkeypatch):
    cfg, con, d = kit
    shot(d / "a.jpg")
    (d / "b.heic").write_bytes((d / "a.jpg").read_bytes() + b"x")
    monkeypatch.setattr(images, "PICTURE", images.PICTURE | {".heic"})
    monkeypatch.setattr(images, "CLOSED", set())
    index.scan(cfg, con)
    n = con.execute("select count(*) from photos where alive=1").fetchone()[0]
    monkeypatch.setattr(images, "PICTURE", images.PICTURE - {".heic"})   # 部品が外れた
    monkeypatch.setattr(images, "CLOSED", {".heic"})
    with pytest.raises(SystemExit, match="extra heic"):
        index.scan(cfg, con)
    assert n == con.execute("select count(*) from photos where alive=1").fetchone()[0] == 2
    con.execute("delete from seen_files")
    said = []
    index.scan(cfg, con, log=said.append)
    assert any("HEIC 1 枚" in x for x in said)


def test_heic_and_its_jpg_are_one_photo():
    out, _ = index._group([f("d/a.heic", "h" * 16, "2020-01-01 00:00:00"), f("d/a.jpg", "j" * 16, "2020-01-01 00:00:00"),
                           f("d/b.heic", "k" * 16, "2020-01-01 00:00:00"), f("d/b.jpg", "l" * 16, "2021-01-01 00:00:00")])
    assert sorted(p[1] for p in out) == ["d/a.jpg", "d/b.heic", "d/b.jpg"]


def test_year_is_not_always_the_biggest_one(kit, pictures):
    cfg, con, _ = kit
    cfg["photo_dirs"], cfg["pick"]["kinds"], cfg["pick"]["per_kind"] = [pictures], 24, 10
    ids = build(cfg, con)
    for i in ids[:pick.MIN_POSITIVE]:
        db.set_stage(con, i, "picked")
    years = set()
    for k in range(1, 11):
        said = []
        pick.close(con, pick.make(cfg, con, "year", date(2026, 1, k), said.append))
        con.execute("delete from passed")
        years |= {x[:4] for x in said if " 年の " in x}
    assert len(years) > 1


def test_two_publishers(kit, monkeypatch):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)

    class Other:
        fail, sent = True, []

        def publish(self, cfg, photo, make):
            if self.fail:
                raise RuntimeError("つながりません")
            self.sent.append(photo["id"])
            return "https://example.com/1", "1"

        def unpublish(self, cfg, pid, remote):
            assert remote == "1"
    other, real = Other(), publish.backend
    monkeypatch.setattr(publish, "backend", lambda n: other if n == "other" else real(n))
    cfg["publishers"] = ["folder", "other"]
    db.set_stage(con, pid, "picked")
    publish.post(cfg, con, pid, "folder")
    with pytest.raises(RuntimeError):
        publish.post(cfg, con, pid, "other")
    assert list(db.posts(con, pid)) == ["folder"] and db.state(con, pid)["stage"] == "posted"
    other.fail = False
    publish.post(cfg, con, pid, "other")   # 残りだけをやり直す
    with pytest.raises(ValueError, match="もう投稿"):
        publish.post(cfg, con, pid, "other")
    assert other.sent == [pid]
    publish.unpost(cfg, con, pid, "folder")
    assert db.state(con, pid)["stage"] == "posted"
    publish.unpost(cfg, con, pid, "other")
    assert db.state(con, pid)["stage"] == "picked"
    with pytest.raises(ValueError, match="設定に無い"):
        publish.post(cfg, con, pid, "nowhere")


def test_photo_published_before_the_kit_stays_posted(kit):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    db.set_stage(con, pid, "posted")
    for act in (publish.post, publish.unpost):
        with pytest.raises(ValueError):
            act(cfg, con, pid)
    assert db.state(con, pid)["stage"] == "posted"


@pytest.mark.parametrize("first", ["picked", "skipped"])
def test_ask_first(kit, first):
    cfg, con, d = kit
    shot(d / "a.jpg")
    pid, = build(cfg, con)
    cfg["publish"]["ask_first"] = True
    assert server.act(cfg, con, "/api/stage", {"id": pid, "to": first}) == {"tags": ["hold"]}
    server.act(cfg, con, "/api/stage", {"id": pid, "to": "picked"})
    with pytest.raises(ValueError, match="許可待ち"):
        publish.post(cfg, con, pid)
    server.act(cfg, con, "/api/tags", {"id": pid, "tag": "hold", "on": False})
    publish.post(cfg, con, pid)
    publish.unpost(cfg, con, pid)
    assert db.state(con, pid)["tags"] == ["hold"]


def test_match_finds_the_original_of_a_small_copy(kit, pictures):
    cfg, con, d = kit
    pub = d / "published"
    pub.mkdir()
    src = sorted(p for p in pictures.rglob("*.jpg"))[:30]
    for n, p in enumerate(src):
        shutil.copy(p, d / f"{n}.jpg")
        if n < 6:
            im = images.load(p)
            im.thumbnail((160, 160))
            im.save(pub / f"{n}.jpg", quality=70)   # 撮影日時は消える
    shot(pub / "other.jpg", taken=None, color=(0, 255, 0), size=(150, 100))
    build(cfg, con)
    for r in con.execute("select id, path from photos").fetchall():
        if "published" in r["path"]:
            db.set_stage(con, r["id"], "posted")
    embed.build(cfg, con, log=lambda *_: None)
    found = match.find(cfg, con, pub)
    got = {a["path"].rsplit("/", 1)[-1]: b and b["path"].rsplit("/", 1)[-1] for a, b, _ in found}
    assert got == {f"{n}.jpg": f"{n}.jpg" for n in range(6)} | {"other.jpg": None}
    assert match.pairs(cfg, found)[0].exists()
    match.apply(con, found, skip=[0])
    posted = [r["path"] for r in con.execute("select path from photos where id in (select id from state where stage='posted')")]
    assert sum("published" not in p for p in posted) == 5 and sum("published" in p for p in posted) == 2


def test_stars_teach_but_stay_candidates(kit, pictures):
    cfg, con, d = kit
    for n, p in enumerate(sorted(pictures.rglob("*.jpg"))[:60]):
        shutil.copy(p, d / f"{n}.jpg")
        form = f'<d xmlns:x="http://ns.adobe.com/xap/1.0/" x:Rating="{5 if n < 25 else 2}"/>'
        if n == 1:
            form = '<d xmlns:x="http://ns.adobe.com/xap/1.0/"><x:Rating>4</x:Rating></d>'
        (d / (f"{n}.xmp" if n % 2 else f"{n}.jpg.xmp")).write_text(form)
    build(cfg, con)
    ids = stars.read(cfg, con)
    assert len(ids) == 25
    name = pick.make(cfg, con, "novelty", log=lambda *_: None)   # 公開した写真がまだ無くても止まらない
    assert pick.batch(con, name)["entry"] == "taste"
    assert ids & {x["id"] for x in pick.batch(con, name)["items"]}
    (d / "3.xmp").write_text("<broken")
    with pytest.raises(SystemExit):
        stars.read(cfg, con)
    assert con.execute("select count(*) from liked").fetchone()[0] == 25


def test_results_survive_closing_and_drafts_come_back(kit, pictures, tmp_path):
    cfg, con, _ = kit
    cfg["photo_dirs"] = [pictures]
    build(cfg, con)
    quiet = lambda *_: None
    draft = pick.make(cfg, con, "random", date(2026, 1, 1), quiet)
    pick.close(con, draft)   # 見せていない下書き
    assert con.execute("select count(*) from passed").fetchone()[0] == 0
    name = pick.make(cfg, con, "random", date(2026, 1, 1), quiet)
    made = len(pick.batch(con, name)["items"])
    pick.keep(con, name, [0, 1, 2])
    first = pick.batch(con, name)["items"][0]["id"]
    pick.close(con, name)
    db.set_stage(con, first, "picked")   # 片付けたあとで採用が決まる
    assert [r[1:] for r in pick.stats(con)] == [(1, made, 3, 1)]
    assert pick.make(cfg, con, "random", date(2026, 1, 1), quiet) != name   # 記録のある名前は使い回さない
    p = db.backup(con, tmp_path / "backup")
    import sqlite3
    with sqlite3.connect(p) as c:
        assert c.execute("select stage from state where id=?", [first]).fetchone()[0] == "picked"


def test_seen_batch_stays_and_frees_the_rest(kit, pictures):
    cfg, con, _ = kit
    cfg["photo_dirs"] = [pictures]
    cfg["pick"]["pass_days"] = 0   # 見送らなかった写真が、すぐ候補に戻る
    build(cfg, con)
    make = lambda d: pick.make(cfg, con, "random", date(2026, 1, d), lambda *_: None)
    name = make(1)
    ids = [x["id"] for x in pick.batch(con, name)["items"]]
    with pytest.raises(ValueError):
        pick.seen(con, name, 1)   # まだ出していない下書き
    pick.keep(con, name)
    db.set_stage(con, ids[0], "picked")
    assert pick.seen(con, name, 3) == {"seen": 3, "done": False}
    assert pick.seen(con, name, 1) == {"seen": 3, "done": False}   # 戻らない
    b, = pick.shelf(con)
    assert (b["n"], b["took"], b["left"], b["cover"], b["seen"]) == (len(ids), 1, len(ids) - 1, ids[0], 3)
    second = {x["id"] for x in pick.batch(con, make(2))["items"]}
    assert not second & set(ids)
    assert pick.seen(con, name, len(ids)) == {"seen": len(ids), "done": True}
    assert pick.seen(con, name, done=False)["done"] is False
    assert pick.seen(con, name, len(ids))["done"] is False   # 手で外したら、見直しても付かない
    pick.seen(con, name, done=True)
    waiting = {r["id"] for r in con.execute("select id from passed")}
    assert waiting == set(ids[1:])   # 採用した写真は候補に戻らない
    third = {x["id"] for x in pick.batch(con, make(3))["items"]}
    assert third & set(ids[1:]) and ids[0] not in third
    assert pick.shelf(con)[0]["done"]   # 見終わっても棚に残る


def test_batches_are_read_one_at_a_time(web, kit):
    call, _ = web
    cfg, con, d = kit
    ok = {"X-Kit": "1"}
    empty = json.loads(call("/api/photos")[1])
    assert (empty["batch"], empty["ids"], empty["batches"]) == (None, [], [])
    ids = []
    for n in range(2):
        shot(d / f"b{n}.jpg", color=(200 * n, 90, 40))
    build(cfg, con)
    ids = [r["id"] for r in con.execute("select id from photos order by path")]
    for n, name in enumerate(["2026-01-01", "2026-01-02"]):
        con.execute("insert into batches values(?,?,'random','',1,?)", [name, n, json.dumps([{"id": ids[n], "kind": 0}])])
    con.commit()
    new, old = (json.loads(call("/api/photos" + q)[1]) for q in ("", "?batch=2026-01-01"))
    assert (new["batch"], new["ids"]) == ("2026-01-02", [ids[1]])
    assert (old["batch"], old["ids"], [p["id"] for p in old["photos"]]) == ("2026-01-01", [ids[0]], [ids[0]])
    assert json.loads(call("/api/seen", {"batch": "2026-01-01", "n": 1}, **ok)[1]) == {"seen": 1, "done": True}
    assert call("/api/seen", {"batch": "無い", "n": 1}, **ok)[0] == 400
    assert call("/api/seen", {"batch": "2026-01-01", "n": "1"}, **ok)[0] == 400
    assert call("/api/seen", {"batch": "2026-01-01", "n": 1})[0] == 403


def test_full_size_keeps_every_pixel(web, kit, tmp_path):
    call, pid = web
    cfg, con, d = kit
    assert call(f"/img/{pid}/full")[1] == (d / "a.jpg").read_bytes()   # JPEG はファイルのまま
    assert call("/img/0123456789abcdef/full")[0] == 404
    db.set_stage(con, pid, "picked")
    Image.new("RGB", (3001, 2003), (9, 90, 200)).save(tmp_path / "e.tif")   # 投稿に使う加工版のほうを見せる
    db.set_fields(con, pid, edited=str(tmp_path / "e.tif"))
    big = call(f"/img/{pid}/full")[1]
    assert Image.open(io.BytesIO(big)).size == (3001, 2003)
    assert call(f"/img/{pid}/full")[1] == big and len(list((cfg["data_dir"] / "preview" / "full").iterdir())) == 1
    (tmp_path / "e.tif").unlink()
    code, body = call(f"/img/{pid}/full")
    assert code == 400 and "ありません" in json.loads(body)["error"]


def test_same_preview_at_the_same_time(kit, monkeypatch):
    """画面が同じ画像を同時に頼んでも、一時ファイルを取り合わない"""
    cfg, con, d = kit
    shot(d / "a.jpg")
    real, gate = images.jpeg, threading.Barrier(4, timeout=10)
    monkeypatch.setattr(images, "jpeg", lambda *a: (real(*a), gate.wait())[0])
    with ThreadPoolExecutor(4) as ex:
        got = [f.result() for f in [ex.submit(images.preview, cfg, "ab" * 8, d / "a.jpg", 100) for _ in range(4)]]
    assert len(set(got)) == 1 and Image.open(got[0]).size[0] == 100
    assert [p.name for p in got[0].parent.iterdir()] == [got[0].name]


def test_likes_mark_what_is_already_chosen(web, kit):
    call, _ = web
    cfg, con, _ = kit
    vec = {"a": ([1, 0, 0], "2020-01-01 10:00:00"), "b": ([1, .02, 0], "2024-01-01 10:00:00"),   # 同じ写真
           "c": ([1, .4, 0], "2020-01-01 10:05:00"), "d": ([1, 0, .4], "2021-01-01 10:00:00"),   # 同じ場面と、似た別の日
           "e": ([0, 1, 0], ""), "f": ([1, 0, 0], "")}
    ids = {k: k * 16 for k in vec}
    for k, (v, taken) in vec.items():
        con.execute("insert into photos values(?,?,'[]',?,300,200,1)", [ids[k], f"{k}.jpg", taken])
        con.execute("insert into vecs values(?,?,?)", [ids[k], cfg["embedder"], np.array(v, np.float16).tobytes()])
    con.execute("insert into batches values('x',1,'random','',1,?)", [json.dumps([{"id": ids[k], "kind": 0} for k in "bcdef"])])
    con.commit()
    get = lambda: json.loads(call("/api/likes?batch=x")[1])["likes"]
    assert get() == {}
    db.set_stage(con, ids["f"], "skipped")   # 見送りは相手にも、札を付ける側にもしない
    assert get() == {}
    db.set_stage(con, ids["a"], "picked")
    assert {k: v[0][0] for k, v in get().items()} == {ids["b"]: ids["a"], ids["c"]: ids["a"]}
    assert call("/api/likes?batch=none")[0] == 400
    db.set_stage(con, ids["a"], "posted")
    assert [i for i, _ in pick.nearest(cfg, con, ids["c"])] == [ids["a"]] and pick.nearest(cfg, con, ids["a"]) == []
