"""2 選ぶ: 台帳の写真を、目で見られる枚数まで減らして束にする

点が決めるのは「見る順番」まで。残す写真は、番号の付いた一覧の画像を AI か人が目で見て決める（keep）。
"""
import datetime as dt
import json
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import embed, images, learn

# 毎日同じ入口で上から取ると、良い写真から使い切って束が弱くなる。日替わりで回す
ENTRIES = {
    "taste": "好みの点が高い順",
    "year": "くじで決めた1年の中で、好みの点が高い順",
    "novelty": "好みの点が上位半分のうち、公開した写真に似ていない順",
    "learned": "学ばせた好みのモデル（learn）の点が高い順",
    "random": "好みの点が下位3割に入らない写真から無作為",
}
COLD = "無作為（採用がたまるまで）"
MIN_POSITIVE = 20   # 好みを学ぶのに要る採用の枚数。足りないうちは無作為


def _minutes(a, b):
    try:
        return abs((dt.datetime.fromisoformat(a) - dt.datetime.fromisoformat(b)).total_seconds()) / 60
    except (TypeError, ValueError):
        return float("inf")


def taste(X, good, bad, rng):
    """採用・投稿済みと、見送り・無作為を見分ける線形の分類器の点。採用が少なければ None"""
    if len(good) < MIN_POSITIVE:
        return None
    from sklearn.linear_model import LogisticRegression
    rest = np.setdiff1d(np.arange(len(X)), np.r_[good, bad])
    rand = rng.choice(rest, min(len(rest), 20000), replace=False)
    if not len(bad) + len(rand):
        return None
    idx = np.r_[good, bad, rand].astype(int)
    y = np.r_[np.ones(len(good)), np.zeros(len(bad) + len(rand))]
    w = np.r_[np.full(len(good), 3.0), np.full(len(bad), 8.0), np.ones(len(rand))]
    m = LogisticRegression(max_iter=2000).fit(X[idx], y, sample_weight=w)
    return X @ m.coef_[0] + m.intercept_[0]


def same_as(cfg, X, rows, i, done):
    """done（行番号）のどれかと同じ写真か、同じ場面の別のコマか。似ているだけで時刻が離れていれば、別の写真"""
    if not len(done):
        return False
    c, s = cfg["pick"], X[done] @ X[i]
    if s.max() >= c["same_photo"]:
        return True
    return any(_minutes(rows[i]["taken"], rows[done[j]]["taken"]) <= c["same_scene_minutes"]
               for j in np.where(s >= c["same_scene"])[0])


def make(cfg, con, entry=None, today=None, log=print):
    """束の下書きを作る。戻り値は束の名前"""
    c = cfg["pick"]
    today = today or dt.date.today()
    rng = np.random.default_rng(today.toordinal())
    entry = entry or list(ENTRIES)[today.toordinal() % len(ENTRIES)]
    if entry not in ENTRIES:
        raise SystemExit(f"入口は {', '.join(ENTRIES)} のどれかです")
    rows, X = embed.table(cfg, con)
    if not rows:
        raise SystemExit("特徴の付いた写真がありません。先に scan と embed を動かしてください")
    row_of = {r["id"]: i for i, r in enumerate(rows)}
    st = {r["id"]: r["stage"] for r in con.execute("select id, stage from state where stage is not null")}
    at = lambda *stages: np.array([row_of[i] for i, s in st.items() if s in stages and i in row_of], int)
    done, bad = at("picked", "posted"), at("skipped")
    limit = time.time() - c["pass_days"] * 86400
    out = set(st) | {r["id"] for r in con.execute("select id from passed where at > ?", [limit])}
    # 下書きと、見終わっていない束の写真も外す（見終わった束の写真は、上の passed で日数だけ待つ）
    for b in con.execute("select items from batches where name not in (select name from progress where done=1)"):
        out |= {x["id"] for x in json.loads(b["items"])}
    ok = np.array([i for i, r in enumerate(rows) if r["alive"] and r["id"] not in out and max(r["w"], r["h"]) >= c["min_long_side"]], int)
    liked = np.array([row_of[r["id"]] for r in con.execute("select id from liked") if r["id"] in row_of], int)
    good = np.union1d(done, np.setdiff1d(liked, bad)).astype(int)   # 星は良い例に足す。まだ出していないので、候補からは外さない
    log(f"台帳 {len(rows)} 枚 → まだ見せていない写真 {len(ok)} 枚")
    learned = learn.score(cfg, X) if entry == "learned" else None
    if entry == "learned" and learned is None:
        entry = "taste"   # まだ学ばせていない
    if entry == "novelty" and not len(done):
        entry = "taste"   # 比べる写真がまだ無い
    if n := con.execute("select count(*) from photos where alive=1 and max(w, h) between 1 and ?", [c["min_long_side"] - 1]).fetchone()[0]:
        log(f"長い辺が {c['min_long_side']} より小さい写真 {n} 枚は候補にしません（min_long_side）")
    score = learned if learned is not None else taste(X, good, bad, rng)
    if score is None:
        entry, score = COLD, rng.random(len(rows))
        log(f"採用が {MIN_POSITIVE} 枚たまるまでは無作為に選びます（今 {len(good)} 枚）")
    elif entry == "year":
        years = {}
        for i in ok:
            years.setdefault((rows[i]["taken"] or "")[:4], []).append(i)
        years.pop("", None)
        # 少ない年を外す。いちばん多い年を基準にすると、毎回その年になる
        want = min(c["kinds"] * c["per_kind"], np.median([len(v) for v in years.values()]) if years else 0)
        big = sorted(y for y, v in years.items() if len(v) >= want)
        if big:
            y = str(rng.choice(big))
            ok = np.array(years[y], int)
            log(f"{y} 年の {len(ok)} 枚から")
    elif entry == "novelty" and len(ok):
        ok = ok[np.argsort(-score[ok])[:max(1, len(ok) // 2)]]
        score = score.copy()
        score[ok] = -(X[ok] @ X[done].T).max(1)
    elif entry == "random" and len(ok):
        ok = ok[score[ok] >= np.quantile(score[ok], 0.3)]
        score = rng.random(len(rows))
    ok = ok[np.argsort(-score[ok])]
    keep = np.array([i for i in ok[:16000] if not same_as(cfg, X, rows, i, done)], int)
    log(f"公開・採用した写真に似たものを外して {len(keep)} 枚")
    items = _by_kind(cfg, X, rows, keep)
    if not items:
        raise SystemExit("候補にできる写真が残っていません（config.toml の pass_days を短くするか、min_long_side と same_photo を見直してください）")
    n, name = 1, today.isoformat()
    while con.execute("select 1 from batches where name=? union select 1 from shown where name=?", [name, name]).fetchone():
        n += 1
        name = f"{today.isoformat()}-{n}"
    items = [{"id": rows[i]["id"], "kind": k} for k, i in items]
    con.execute("insert into batches(name, created, entry, items) values(?,?,?,?)", [name, time.time(), entry, json.dumps(items)])
    con.commit()
    log(f"束 {name}（{ENTRIES.get(entry, entry)}）{len(items)} 枚")
    return name


def _by_kind(cfg, X, rows, keep):
    """見た目の種類に分け、種類ごとに上限まで。点の順だけだと同じような写真（人をよく撮る人なら顔）で埋まる"""
    from sklearn.cluster import KMeans
    c = cfg["pick"]
    if not len(keep):
        return []
    k = min(c["kinds"], len(keep))
    kind = KMeans(k, n_init=3, random_state=0).fit(X[keep]).labels_
    out = []
    for q in range(k):
        got, days = [], {}
        for i in keep[kind == q]:   # keep は点の高い順
            day = (rows[i]["taken"] or "")[:10]
            if day and c["per_day"] and days.get(day, 0) >= c["per_day"]:
                continue            # 1日にたくさん撮った日で埋まらないように
            if same_as(cfg, X, rows, i, np.array(got, int)):
                continue            # 束の中どうしでも、同じ写真・同じ場面は1枚
            got.append(i)
            days[day] = days.get(day, 0) + 1
            if len(got) >= c["per_kind"]:
                break
        out += [(q, i) for i in got]
    return out


def sheets(cfg, con, name, only=None, cols=9, rows=6, cell=220):
    """番号を焼き込んだ一覧の画像を作る。only に番号を渡すと、その写真だけを並べる"""
    items = batch(con, name)["items"]
    nums = list(only) if only else list(range(len(items)))
    if bad := [n for n in nums if not 0 <= n < len(items)]:
        raise SystemExit(f"束 {name} に無い番号です: {bad}")
    d = cfg["data_dir"] / "sheets" / name
    d.mkdir(parents=True, exist_ok=True)
    font, out, page = ImageFont.load_default(size=max(16, cell // 12)), [], cols * rows
    for s in range(0, len(nums), page):
        part = nums[s:s + page]
        im = Image.new("RGB", (cols * cell, -(-len(part) // cols) * cell), (70, 70, 70))
        dr = ImageDraw.Draw(im)
        for k, n in enumerate(part):
            x, y = k % cols * cell, k // cols * cell
            r = con.execute("select path from photos where id=?", [items[n]["id"]]).fetchone()
            t = Image.open(images.preview(cfg, items[n]["id"], r["path"], 480 if cell <= 480 else 1600))
            t.thumbnail((cell - 8, cell - 8))
            im.paste(t, (x + (cell - t.width) // 2, y + (cell - t.height) // 2))
            box = dr.textbbox((x + 5, y + 3), str(n), font=font)
            dr.rectangle([x, y, box[2] + 5, box[3] + 4], fill=(0, 0, 0))
            dr.text((x + 5, y + 3), str(n), fill=(255, 230, 0), font=font)
        p = d / f"{'big' if only else 'all'}_{s // page}.jpg"
        im.save(p, quality=85)
        out.append(p)
    return out


def batch(con, name):
    r = con.execute("select * from batches where name=?", [name]).fetchone()
    if not r:
        raise SystemExit(f"束がありません: {name}")
    return dict(r) | {"items": json.loads(r["items"])}


def keep(con, name, numbers=None, note=""):
    """目で選んだ番号だけを残して、採用の画面に出す。残さなかった写真は pass_days 日たつと候補に戻る"""
    b = batch(con, name)
    if b["open"]:
        raise SystemExit(f"束 {name} はもう画面に出しています")
    nums = list(range(len(b["items"]))) if numbers is None else sorted(set(numbers))
    if bad := [n for n in nums if not 0 <= n < len(b["items"])]:
        raise SystemExit(f"束 {name} に無い番号です: {bad}")
    chosen = set(nums)
    left = [x["id"] for n, x in enumerate(b["items"]) if n not in chosen]
    con.executemany("insert or replace into passed values(?,?)", [(i, time.time()) for i in left])
    con.execute("update batches set items=?, open=1, note=? where name=?",
                [json.dumps([b["items"][n] for n in nums]), note, name])
    con.execute("insert into shown values(?,?,?,?,?)",
                [name, time.time(), b["entry"], len(b["items"]), json.dumps([b["items"][n]["id"] for n in nums])])
    con.commit()
    return len(nums)


def stats(con):
    """選び方ごとの [(選び方, 束の数, 作った枚数, 見せた枚数, 今までに採用された枚数)]。採用は何日もあとに決まることもあるので、今の段と突き合わせる"""
    took = {r["id"] for r in con.execute("select id from state where stage in ('picked', 'posted')")}
    out = {}
    for r in con.execute("select * from shown"):
        ids, t = json.loads(r["items"]), out.setdefault(r["entry"], [0, 0, 0, 0])
        for k, v in enumerate((1, r["made"], len(ids), sum(i in took for i in ids))):
            t[k] += v
    return [(ENTRIES.get(e, e), *t) for e, t in sorted(out.items())]


def progress(con, name):
    r = con.execute("select n, done from progress where name=?", [name]).fetchone()
    return {"seen": r["n"], "done": bool(r["done"])} if r else {"seen": 0, "done": False}


def seen(con, name, n=0, done=None):
    """束を先頭から n 枚目まで見た。最後まで見たら、自動で見終わりにする。done で手でも付け外しできる。
    見終わった束は開き直せる。採用も見送りもしなかった写真は、pass_days 日たつと候補に戻る"""
    b, was = batch(con, name), progress(con, name)
    if not b["open"]:
        raise ValueError(f"束 {name} はまだ画面に出していません")
    total = len(b["items"])
    n = max(was["seen"], min(n, total))
    # 手で外したあとは、見直しても勝手に付けない
    now = was["done"] or was["seen"] < n == total if done is None else done
    if now and not was["done"]:
        _pass(con, b)
    con.execute("insert or replace into progress values(?,?,?)", [name, n, int(now)])
    con.commit()
    return {"seen": n, "done": bool(now)}


def _pass(con, b):
    stage = {r["id"] for r in con.execute("select id from state where stage is not null")}
    con.executemany("insert or replace into passed values(?,?)",
                    [(x["id"], time.time()) for x in b["items"] if x["id"] not in stage])


def shelf(con):
    """画面に出している束の一覧（新しい順）。写真そのものは、開いた束の分だけ別に読む"""
    stage = {r["id"]: r["stage"] for r in con.execute("select id, stage from state where stage is not null")}
    out = []
    for b in con.execute("select * from batches where open=1 order by created desc").fetchall():
        ids = [x["id"] for x in json.loads(b["items"])]
        took = [i for i in ids if stage.get(i) in ("picked", "posted")]
        out.append({"name": b["name"], "note": b["note"], "entry": ENTRIES.get(b["entry"], b["entry"]), "n": len(ids), "took": len(took),
                    "left": sum(i not in stage for i in ids), "cover": (took or ids or [None])[0]} | progress(con, b["name"]))
    return out


def close(con, name):
    """束を画面から消す。採用も見送りもしなかった写真は、しばらくして候補に戻る。見せていない下書きの写真は、すぐ戻る"""
    b = batch(con, name)
    if b["open"] and not progress(con, name)["done"]:
        _pass(con, b)
    con.execute("delete from batches where name=?", [name])
    con.execute("delete from progress where name=?", [name])
    con.commit()


def nearest(cfg, con, pid, n=3):
    """投稿済みの写真のうち、いちばん似ているもの [(id, 似ている度合い)]。投稿の前に横に並べて見る"""
    posted = [r["id"] for r in con.execute("select id from state where stage='posted' and id!=?", [pid])]
    got = embed.some(cfg, con, [pid, *posted])
    posted = [i for i in posted if i in got]
    if pid not in got or not posted:
        return []
    s = np.array([got[i][1] for i in posted]) @ got[pid][1]
    return [(posted[j], round(float(s[j]), 3)) for j in np.argsort(-s)[:n]]


def likes(cfg, con, name, n=3):
    """束の中のまだ決めていない写真 → 同じ写真か同じ場面の、採用・投稿済みの写真 {番号: [(相手の番号, 似ている度合い)]}。
    束を作るときに外しているが、そのあとで採用した写真や、束の中の別のコマを採用したときのために、画面でも確かめる"""
    stage = {r["id"]: r["stage"] for r in con.execute("select id, stage from state where stage is not null")}
    mine = [x["id"] for x in batch(con, name)["items"] if x["id"] not in stage]
    done = [i for i, s in stage.items() if s in ("picked", "posted")]
    got = embed.some(cfg, con, mine + done)
    done = [i for i in done if i in got]
    if not done:
        return {}
    G, c, out = np.array([got[i][1] for i in done]), cfg["pick"], {}
    for i in mine:
        if i not in got:
            continue
        s = G @ got[i][1]
        hit = [j for j in np.argsort(-s) if s[j] >= c["same_photo"] or s[j] >= c["same_scene"]
               and _minutes(got[i][0]["taken"], got[done[j]][0]["taken"]) <= c["same_scene_minutes"]]
        if hit:
            out[i] = [(done[j], round(float(s[j]), 3)) for j in hit[:n]]
    return out
