"""好みのモデルを学ばせる: 同じ日に撮った写真の中で、本人が出したのはどれか

pick.taste（すぐ使える簡単な分類器）は、何が写っているかの好みを学ぶ。出した写真に似たものばかりを上げやすい。
こちらは同じ日の写真どうしを比べて学ぶ。人も場所もそろっているので、似ているかどうかでは当てられず、
その場で何枚も撮ったうちのどれを選ぶかを学べる。採用・見送りの印も、弱く足す。

新しい日の写真を学習に使わずに取っておき、そこで当たるかを確かめてから使う。
"""
import datetime as dt
import json

import numpy as np

MIN_DAYS = 50          # 出した写真のある日が、これより少なければ学ばせない
MAX_REST = 300         # 1日に比べる、出さなかった写真の上限
SAME = 0.95            # 出した写真とこれ以上似ている同じ日のコマは、悪い例にしない（連写の隣や、書き出した写し）。特徴を替えたら決め直す
MIN_REST = 8           # 出さなかった写真がこれより少ない日は数えない
STRENGTHS = (1e-4, 1e-3, 1e-2, 1e-1)   # 重みを小さく保つ強さ。大きいほど、覚え込みにくい
MARKS = 0.3            # 採用・見送りの印の重み。1人の写真で決めた値なので、印がたまったら試し直す（docs/2b-learn.md）。上げると印は当たるが、同じ日の中で選ぶ力が落ちる


def days_of(X, taken, stage, seed=0):
    """[{"day", "pos": 出した写真の行, "neg": 同じ日の出さなかった写真の行}] を日付の順に"""
    rng, by = np.random.default_rng(seed), {}
    for i, t in enumerate(taken):
        if t:
            by.setdefault(t[:10], []).append(i)
    out = []
    for day, idx in sorted(by.items()):
        pos = np.array([i for i in idx if stage[i] == "posted"], int)
        # 採用はしたが、まだ出していない写真は、どちらとも言えないので使わない
        neg = np.array([i for i in idx if stage[i] in (None, "skipped")], int)
        if len(pos) and len(neg):
            neg = neg[(X[neg] @ X[pos].T).max(1) < SAME]
        if len(pos) and len(neg) >= MIN_REST:
            out.append({"day": day, "pos": pos, "neg": np.sort(rng.permutation(neg)[:MAX_REST])})
    return out


def _lse(a, axis=None):
    m = a.max(axis=axis, keepdims=True)
    return (m + np.log(np.exp(a - m).sum(axis=axis, keepdims=True))).squeeze()


def fit(X, days, good, bad, strength):
    """点 = X @ w。w を返す"""
    from scipy.optimize import minimize
    n = sum(len(d["pos"]) for d in days)

    def loss(w):
        L, g = strength * (w @ w) / 2, strength * w
        for d in days:
            P, N = X[d["pos"]], X[d["neg"]]
            sp, sn = P @ w, N @ w
            z = _lse(sn)
            L += np.logaddexp(sp, z).sum() / n - sp.sum() / n   # 出した1枚が、出さなかった全部の中から選ばれる確率
            lose = np.exp(z - np.logaddexp(sp, z))
            g = g - lose @ P / n + lose.sum() * (np.exp(sn - z) @ N) / n
        if len(good) and len(bad):   # 採用した写真の点 > 見送った写真の点
            diff = (X[good] @ w)[:, None] - (X[bad] @ w)[None]
            L += MARKS * np.logaddexp(0, -diff).mean()
            q = np.exp(-np.logaddexp(0, diff)) / diff.size
            g = g - MARKS * (q.sum(1) @ X[good] - q.sum(0) @ X[bad])
        return L, g
    return minimize(loss, np.zeros(X.shape[1]), jac=True, method="L-BFGS-B", options={"maxiter": 200}).x.astype(np.float32)


def rank(s, days):
    """日ごとの、出した写真より上に来た「出さなかった写真」の割合。0 が最良、でたらめなら 0.5"""
    return np.array([np.mean([(s[d["neg"]] > s[p]).mean() + (s[d["neg"]] == s[p]).mean() / 2 for p in d["pos"]]) for d in days])


def spread(per_day, n=2000):
    """平均と、日を選び直して見積もった95%の幅"""
    rng = np.random.default_rng(0)
    b = per_day[rng.integers(0, len(per_day), (n, len(per_day)))].mean(1)
    return float(per_day.mean()), float(np.quantile(b, .025)), float(np.quantile(b, .975))


def train(X, taken, stage, log=print):
    """→ (重み, 結果)。新しい日で当たらなければ、重みは None"""
    days = days_of(X, taken, stage)
    log(f"出した写真のある日 {len(days)} 日、出した写真 {sum(len(d['pos']) for d in days)} 枚、出さなかった写真 {sum(len(d['neg']) for d in days)} 枚")
    if len(days) < MIN_DAYS:
        log(f"数えるのは、出した写真が1枚以上、出さなかった写真が {MIN_REST} 枚以上ある日だけです")
        log(f"{MIN_DAYS} 日たまるまでは、簡単な分類器を使ってください")
        return None, None
    a, b = int(len(days) * .64), int(len(days) * .8)
    old, tune, new = days[:a], days[a:b], days[b:]

    def marks(before):   # 確かめに使う日より前に撮った写真の印だけを使う
        ok = [i for i, t in enumerate(taken) if t and (before is None or t[:10] < before)]
        return (np.array([i for i in ok if stage[i] == "picked"], int), np.array([i for i in ok if stage[i] == "skipped"], int))
    tried = {k: rank(X @ fit(X, old, *marks(tune[0]["day"]), k), tune).mean() for k in STRENGTHS}
    best = min(tried, key=tried.get)
    w = fit(X, days[:b], *marks(new[0]["day"]), best)
    mean, lo, hi = spread(rank(X @ w, new))
    first = np.mean([(X[d["pos"]] @ w).max() > (X[d["neg"]] @ w).max() for d in new])
    chance = np.mean([len(d["pos"]) / (len(d["pos"]) + len(d["neg"])) for d in new])
    log(f"{new[0]['day']} 以降の {len(new)} 日で確かめた結果（学習には使っていない日）")
    log(f"  出した写真より上に来た写真の割合 {mean:.3f}（95%の幅 {lo:.3f}〜{hi:.3f}、でたらめなら 0.5）")
    log(f"  その日の1位が出した写真だった日 {first:.0%}（でたらめなら {chance:.0%}）")
    report = {"days": len(days), "from": new[0]["day"], "rank": mean, "low": lo, "high": hi, "first": float(first),
              "chance": float(chance), "strength": best, "made": dt.datetime.now().isoformat(timespec="minutes")}
    if hi >= 0.5:
        log("でたらめに選ぶのと区別が付かないので、使いません")
        return None, report
    return fit(X, days, *marks(None), best), report   # 使うのは、全部の日で学び直したもの


def path(cfg):
    return cfg["data_dir"] / f"taste-{cfg['embedder']}.npz"


def run(cfg, con, log=print):
    from . import embed
    rows, X = embed.table(cfg, con)
    st = {r["id"]: r["stage"] for r in con.execute("select id, stage from state where stage is not null")}
    for r in con.execute("select id from liked"):   # 星の写真は、出さなかった写真として扱わない
        st.setdefault(r["id"], "picked")
    small = cfg["pick"]["min_long_side"]   # 小さい画像や画面の写しを下げるだけで勝てると、評価が甘くなる
    keep = [i for i, r in enumerate(rows) if r["id"] in st or max(r["w"], r["h"]) >= small]
    if not keep:
        raise SystemExit("特徴の付いた写真がありません。先に scan と embed を動かしてください")
    w, report = train(X[keep], [rows[i]["taken"] for i in keep], [st.get(rows[i]["id"]) for i in keep], log)
    if w is None:
        log("前に学ばせたモデルがあれば、それを使い続けます" if path(cfg).exists() else "モデルは保存していません")
        return None
    np.savez(path(cfg), w=w, report=json.dumps(report, ensure_ascii=False))
    log(f"保存しました: {path(cfg)}")
    return report


def score(cfg, X):
    """学ばせたモデルの点。まだ無ければ None"""
    if not path(cfg).exists():
        return None
    with np.load(path(cfg)) as z:
        return X @ z["w"]
