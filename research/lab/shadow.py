"""Counts the locked forecast on windows that opened after the lock. Public data only, no key, no orders.

python -m research.lab.shadow WORKDIR [FROM_DAY TO_DAY] [--no-old-bot] [--out FILE.csv]

The exchange files of a day appear about ten hours after it ends, so the count runs behind the clock. The forecasts are therefore
worked out afterwards, with files that were locked before the windows opened: their hashes are checked at every start.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import models, money, stats
from .freeze import ROOT, load_model, sha
from .paths import MARKS, PRIMARY, RESEARCH, RESULTS, SPLIT

S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data/"
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
COINBASE = "https://api.exchange.coinbase.com/products/BTC-USD/trades"
COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "BNB")
LOG = RESULTS / "shadow_windows.csv"
COLS = ["ticker", "open_ts", "decision_ts", "minutes_left", "p_yes_new", "p_yes_old_bot", "kalshi_mid", "yes_bid", "yes_ask", "settled_yes", "old_has_opinion"]


def guard() -> dict:
    """The locked files, or nothing."""
    man = json.loads((RESEARCH / "baseline_manifest.json").read_text())
    for f, h in {**man["challenger"]["files"], **man["code"]}.items():
        if sha(ROOT / f) != h:
            raise SystemExit("changed since the lock: " + f)
    return man


def get(url: str, tries: int = 6) -> bytes | None:
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "candles"}), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            time.sleep(1.5 * (k + 1))
        except OSError:
            time.sleep(1.5 * (k + 1))
    raise SystemExit("no answer from " + url)


def ask(path: str, **k: object) -> dict:
    b = get(KALSHI + path + "?" + urllib.parse.urlencode(k))
    time.sleep(0.08)
    return json.loads(b) if b else {}


def day_files(d: dt.date) -> dict[str, str]:
    um = "futures/um/daily/"
    return {f"raw/bn1s/BTCUSDT-1s-{d}.zip": f"spot/daily/klines/BTCUSDT/1s/BTCUSDT-1s-{d}.zip",
            f"raw/um/prem/BTCUSDT-1m-{d}.zip": f"{um}premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-{d}.zip",
            f"raw/um/metrics/BTCUSDT-metrics-{d}.zip": f"{um}metrics/BTCUSDT/BTCUSDT-metrics-{d}.zip",
            f"raw/depth/BTCUSDT-bookDepth-{d}.zip": f"{um}bookDepth/BTCUSDT/BTCUSDT-bookDepth-{d}.zip",
            **{f"raw/k1m/{c}USDT-1m-{d}.zip": f"{um}klines/{c}USDT/1m/{c}USDT-1m-{d}.zip" for c in COINS}}


def fetch_days(w: Path, days: list[dt.date]) -> list[dt.date]:
    """Loads each day's files. Stops at the first day that is not complete yet."""
    have = []
    for d in days:
        jobs = [(w / p, u) for p, u in day_files(d).items() if not (w / p).exists()]
        with ThreadPoolExecutor(5) as X:
            got = list(X.map(lambda j: get(S3 + j[1]), jobs))
        if any(b is None for b in got):
            break
        for (p, _), b in zip(jobs, got, strict=True):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b)
        have.append(d)
    for k in range(3):  # funding is published by month; the newest months that exist are used, as in the main test
        m = (days[-1].replace(day=1) - dt.timedelta(days=28 * k)).strftime("%Y-%m")
        p = w / f"raw/um/BTCUSDT-fundingRate-{m}.zip"
        if not p.exists() and (b := get(f"{S3}futures/um/monthly/fundingRate/BTCUSDT/{p.name}")):
            p.write_bytes(b)
    return have


def rows(path: Path) -> list[list[str]]:
    z = zipfile.ZipFile(path)
    r = list(csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))))
    return r if r[0][0][:1].isdigit() and "-" not in r[0][0] else r[1:]


def minutes(w: Path) -> None:
    """The one-minute file, in the shape of the shared one: t = START of the minute."""
    K = {}
    for c in COINS:
        a = np.array([[float(x) for x in (r[0], r[4], r[5], r[9])] for f in sorted((w / "raw/k1m").glob(f"{c}USDT-*.zip")) for r in rows(f)])
        K[c] = a[np.unique(a[:, 0], return_index=True)[1]]
    t = (K["BTC"][:, 0] // 1000).astype(int)
    grid = np.arange(t[0], t[-1] + 60, 60)
    out: dict[str, np.ndarray] = dict(t=grid)
    for c, a in K.items():
        i = np.searchsorted(a[:, 0] // 1000, grid)
        assert np.array_equal(a[i, 0] // 1000, grid), c + ": minutes are missing"
        out |= {f"{c}_c": a[i, 1], f"{c}_v": a[i, 2], f"{c}_tb": a[i, 3]}
    D: dict[int, dict[float, float]] = {}
    for f in sorted((w / "raw/depth").glob("*.zip")):
        for r in rows(f):
            if abs(round(float(r[1]), 2)) == 0.2:
                D.setdefault(int(dt.datetime.fromisoformat(r[0]).replace(tzinfo=dt.UTC).timestamp()), {})[round(float(r[1]), 2)] = float(r[2])
    k = sorted(D)
    out |= dict(d_t=np.array(k), d_bid=np.array([D[s].get(-0.2, np.nan) for s in k]), d_ask=np.array([D[s].get(0.2, np.nan) for s in k]))
    (w / "shared").mkdir(exist_ok=True)
    np.savez(w / "shared/binance_1min_10coins.npz", **out)


def kalshi(w: Path, a: int, b: int) -> int:
    import sqlite3

    q = sqlite3.connect(w / "raw/k.db")
    q.executescript("create table if not exists m(ticker text primary key,open_ts int,close_ts int,strike real,exp real,result text,vol real);"
                    "create table if not exists k(ticker text,end_ts int,bc real,ac real,bh real,al real,vol real,primary key(ticker,end_ts)) without rowid;"
                    "create table if not exists done(ticker text primary key)")
    sec = lambda s: int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())  # noqa: E731
    num = lambda x, s=None: None if x is None else num(x.get(s + "_dollars", x.get(s))) if s else float(x)  # noqa: E731
    L, cur = [], ""
    while True:
        d = ask("/markets", series_ticker="KXBTC15M", status="settled", limit=1000, min_close_ts=a - 7200, max_close_ts=b + 900, **({"cursor": cur} if cur else {}))
        for m in d.get("markets", []):
            if m.get("result") in ("yes", "no"):
                try:
                    end = float(m.get("expiration_value"))
                except (TypeError, ValueError):
                    end = None
                L.append((m["ticker"], sec(m["open_time"]), sec(m["close_time"]), m.get("floor_strike"), end, m["result"], None))
        cur = d.get("cursor")
        if not cur:
            break
    q.executemany("insert or replace into m values(?,?,?,?,?,?,?)", L)
    L.sort(key=lambda x: x[2])
    for i in range(0, len(L), 20):
        g = L[i: i + 20]
        for m in ask("/markets/candlesticks", market_tickers=",".join(x[0] for x in g), start_ts=g[0][1], end_ts=g[-1][2], period_interval=1).get("markets", []):
            t = m["market_ticker"]
            q.executemany("insert or replace into k values(?,?,?,?,?,?,?)", [(t, x["end_period_ts"], num(x.get("yes_bid"), "close"), num(x.get("yes_ask"), "close"), num(x.get("yes_bid"), "high"), num(x.get("yes_ask"), "low"),
                                                                               float(x.get("volume_fp", x.get("volume")) or 0)) for x in m["candlesticks"]])
            q.execute("insert or ignore into done values(?)", (t,))
    q.commit()
    return len(L)


BUILD = """
import sys, types, numpy as np
from pathlib import Path
import research.lab as lab
src = (Path(lab.__path__[0]) / 'features.py').read_text()
line = 'S0 = 1773532800 '
assert src.count(line) == 1
mod = types.ModuleType('research.lab.features_shadow'); mod.__package__ = 'research.lab'
exec(compile(src.replace(line, f"S0 = {int(np.load('out/s_t0.npy')[0])} "), 'features.py', 'exec'), mod.__dict__)
for m in map(int, sys.argv[1:]): mod.build(m)
"""


def run(w: Path, *a: str, code: str | None = None) -> None:
    env = os.environ | dict(LAB_DATA=str(w), LAB_SHARED=str(w / "shared"), PYTHONPATH=str(ROOT))
    subprocess.run([sys.executable, *(["-c", code] if code else ["-m"]), *a], cwd=w, env=env, check=True, stdout=subprocess.DEVNULL if code is None else None)


def old_bot(w: Path, L: list[list]) -> dict[str, tuple[float, int]]:
    """The current bot, replayed on the Coinbase trades it would have received: its chance, and whether its own signals said anything."""
    (w / "list.json").write_text(json.dumps(L))
    if not (w / "idx.json").exists():
        new = json.loads(get(COINBASE + "?limit=1"))[0]["trade_id"]
        P = []
        for i in range(new - 12_000_000, new, 250_000):
            x = json.loads(get(f"{COINBASE}?limit=1&after={i}"))[0]
            P.append((x["trade_id"], dt.datetime.fromisoformat(x["time"].replace("Z", "+00:00")).timestamp()))
            time.sleep(0.11)
        (w / "idx.json").write_text(json.dumps(P))
    run(w, "research.lab.fetch_coinbase", "list.json", "raw/cb", "16", "9.5")
    run(w, "research.lab.fetch_eth", "list.json", "eth.json")
    run(w, "research.lab.replay", "list.json", "raw/cb", "eth.json", "out/old10.npz")
    z = np.load(w / "out/old10.npz")
    return {str(t): (float(p), int(r != 0.5)) for t, p, r in zip(z["tick"], z["p"], z["raw"], strict=True)}


def count(w: Path, first: dt.date, last: dt.date, after: float, old: bool) -> list[dict]:
    w.mkdir(parents=True, exist_ok=True)
    (w / "raw/um").mkdir(parents=True, exist_ok=True)
    (w / "out").mkdir(exist_ok=True)
    span = [first + dt.timedelta(k) for k in range(-2, (last - first).days + 1)]
    have = fetch_days(w, span)
    if not have or have[-1] < first:
        print("no complete new day yet; the next one is", first)
        return []
    ts = lambda d: int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.UTC).timestamp())  # noqa: E731
    a, b = ts(first), ts(have[-1]) + 86400
    print("days", first, "to", have[-1], "|", kalshi(w, a, b), "Kalshi windows", flush=True)
    run(w, "research.lab.build_seconds")
    minutes(w)
    run(w, *map(str, MARKS), code=BUILD)
    import sqlite3

    with sqlite3.connect(w / "raw/k.db") as q:
        res = dict(q.execute("select ticker, result from m"))
    R = []
    for m in MARKS:
        z = np.load(w / f"out/feat_{m}.npz")
        o = z["close"] - 900
        k = (o >= max(a, after)) & (o < b)
        p = models.predict(load_model(m), z["X"][k].astype(float), [str(n) for n in z["names"]])
        R += [dict(ticker=str(t), open_ts=int(c) - 900, decision_ts=int(T), minutes_left=m, p_yes_new=round(float(v), 4), p_yes_old_bot="", kalshi_mid=round(float(i), 4), yes_bid=round(float(x), 4), yes_ask=round(float(y), 4),
                   settled_yes=int(res[str(t)] == "yes")) for t, c, T, v, i, x, y in zip(z["tick"][k], z["close"][k], z["T"][k], p, z["mid"][k], z["bid"][k], z["ask"][k], strict=True)]
    if old:
        P = old_bot(w, [[r["ticker"], r["decision_ts"]] for r in R if r["minutes_left"] == PRIMARY])
        for r in R:
            if r["minutes_left"] == PRIMARY and r["ticker"] in P:
                r["p_yes_old_bot"], r["old_has_opinion"] = round(P[r["ticker"]][0], 4), P[r["ticker"]][1]
    return R


def read(f: Path) -> list[dict]:
    return list(csv.DictReader(f.open())) if f.exists() else []


def first_trades(tr: dict, t: np.ndarray, k: int = 1000) -> dict:
    """Only the first `k` buys count for the verdict, whatever comes later."""
    ok = np.zeros(len(t), bool)
    i = np.flatnonzero(tr["ok"])
    ok[i[np.argsort(t[i], kind="stable")][:k]] = True
    return tr | dict(ok=ok) | {c: np.where(ok, tr[c], 0.0) for c in ("net", "gross", "fee")}


def report(L: list[dict], man: dict) -> dict:
    """shadow.json for the page and shadow_report.md for people."""
    f = lambda r, k: float(r[k]) if r[k] not in ("", None) else np.nan  # noqa: E731
    P = [r for r in L if int(r["minutes_left"]) == PRIMARY]
    S: dict = dict(status="NOT STARTED", locked_at=man["frozen_at"], n=0, needed=2400)
    lines = ["# The count on new windows", "", f"The new forecast was locked on {man['frozen_at'][:16].replace('T', ' ')} UTC. Only windows that opened later count here.", ""]
    if P:
        t, y, n, o, k, b, a = (np.array([f(r, c) for r in P]) for c in ("decision_ts", "settled_yes", "p_yes_new", "p_yes_old_bot", "kalshi_mid", "yes_bid", "yes_ask"))
        S |= dict(status="COUNTING", n=len(P), first=int(t.min()), last=int(t.max()), acc_new=float(stats.correct(n, y).mean()), acc_kalshi=float(stats.correct(k, y).mean()), brier_new=float(stats.brier(n, y).mean()),
                  brier_kalshi=float(stats.brier(k, y).mean()))
        q = np.isfinite(o)
        if q.any():
            S |= dict(n_old=int(q.sum()), acc_old=float(stats.correct(o[q], y[q]).mean()), acc_new_there=float(stats.correct(n[q], y[q]).mean()))
        lines += [f"{len(P):,} windows so far. Right: new {100 * S['acc_new']:.1f}%, Kalshi's price {100 * S['acc_kalshi']:.1f}%" + (f", old bot {100 * S['acc_old']:.1f}% (new on the same {S['n_old']:,}: {100 * S['acc_new_there']:.1f}%)" if q.any() else "") + ".", ""]
        lead = money.trades(n, b, a, y, margin=0.02)
        capped = money.trades(n, b, a, y, margin=0.02, cap=0.50)
        S["lead"] = dict(trades=int(lead["ok"].sum()), judged_at=1000, at_50_cents_or_less=int(capped["ok"].sum()))
        lines += [f"The lead (test E21, buy only when the forecast beats price plus fee by 2 cents): {S['lead']['trades']:,} paper buys so far, {S['lead']['at_50_cents_or_less']:,} of them at 50 cents or less, "
                  "the most the owner's rule allows. Each count is judged at 1,000. Until then only the number of buys is shown.", ""]
        if S["lead"]["at_50_cents_or_less"] >= 1000:
            c50 = S["lead"]["capped"] = money.summary(first_trades(capped, t), t)
            lines += [f"At 50 cents or less it made {c50['cents_per_trade']:+.2f} cents a trade ({c50['cents_per_trade_range'][0]:+.2f} to {c50['cents_per_trade_range'][1]:+.2f}).", ""]
        if S["lead"]["trades"] >= 1000:
            S["lead"] |= dict(first_1000=money.summary(first_trades(lead, t), t))
            S["lead"] |= S["lead"]["first_1000"]
            lines += [f"It made {S['lead']['cents_per_trade']:+.2f} cents a trade ({S['lead']['cents_per_trade_range'][0]:+.2f} to {S['lead']['cents_per_trade_range'][1]:+.2f}).", ""]
        if len(np.unique(t // 86400)) >= 10:
            S["against_kalshi"] = stats.compare(k, n, y, t)
            if q.any():
                S["against_old"] = stats.compare(o[q], n[q], y[q], t[q])
                u = S["against_old"]
                lines += [f"Against the old bot: {u['uplift']:+.1f}% right calls, likely range {u['uplift_range'][0]:+.1f} to {u['uplift_range'][1]:+.1f}.", ""]
                if q.sum() >= S["needed"]:
                    j = np.flatnonzero(q)[np.argsort(t[q], kind="stable")][: S["needed"]]  # one verdict, on the first 2,400: later windows can not change it
                    v = S["verdict"] = stats.compare(o[j], n[j], y[j], t[j])
                    S["status"] = "SHADOW CONFIRMED" if v["uplift_range"][0] > 0 else "NOT CONFIRMED"
                    lines += [f"**{S['status']}** on the first {S['needed']:,} windows: {v['uplift']:+.1f}% right calls ({v['uplift_range'][0]:+.1f} to {v['uplift_range'][1]:+.1f}). "
                              + ("The goal of 8% is met there too." if v["uplift"] >= 8 and v["uplift_range"][0] > 0 else "The goal of 8% is not met there."), ""]
            S["money"] = money.summary(money.trades(n, b, a, y), t)
            c = S["against_kalshi"]
            lines += [f"Error against Kalshi {1e4 * c['brier_diff']:+.1f} ten-thousandths ({1e4 * c['brier_range'][0]:+.1f} to {1e4 * c['brier_range'][1]:+.1f}). Paper money {S['money'].get('cents_per_trade', 0):+.2f} cents a trade.", ""]
        else:
            lines += ["Too few days for a likely range. Say nothing from this yet.", ""]
    else:
        lines += ["Nothing counted yet. The exchange files of a day appear about ten hours after it ends.", ""]
    lines += [f"Judged once, on the first {S['needed']:,} windows with a forecast of both (about 25 days). Before that it is a count, not a result. The bar: more right calls than the old bot, whole likely range above zero.", "",
              "Run it again: `python -m research.lab.shadow WORKDIR`. It adds the days that are new. It uses public data only and can not place an order."]
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "shadow.json").write_text(json.dumps(S, indent=1) + "\n")
    (RESEARCH / "shadow_report.md").write_text("\n".join(lines) + "\n")
    return S


def holdout_done() -> bool:
    return (RESULTS / "holdout.json").exists()


def main(argv: list[str]) -> None:
    man = guard()
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else LOG
    pos = [x for i, x in enumerate(argv) if not x.startswith("--") and (i == 0 or argv[i - 1] != "--out")]
    lock = dt.datetime.fromisoformat(man["frozen_at"]).timestamp()
    L = read(out)
    if len(pos) == 3:  # a rehearsal on named days, written elsewhere
        if "--out" not in argv:
            raise SystemExit("named days are for rehearsals: add --out FILE.csv")
        if not holdout_done() and dt.date.fromisoformat(pos[2]) >= dt.datetime.fromtimestamp(SPLIT, dt.UTC).date():
            raise SystemExit("those days hold unseen windows, which are not open yet")
        R = count(Path(pos[0]), dt.date.fromisoformat(pos[1]), dt.date.fromisoformat(pos[2]), 0, "--no-old-bot" not in argv)
    else:
        done = max((int(r["open_ts"]) for r in L), default=0)
        first = dt.datetime.fromtimestamp(max(done + 900, lock), dt.UTC).date()
        R = count(Path(pos[0]), first, dt.datetime.now(dt.UTC).date(), max(done + 1, lock), "--no-old-bot" not in argv)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(L + R)
    print(len(R), "new rows,", len(L) + len(R), "in all")
    if out == LOG:
        print({k: v for k, v in report(L + R, man).items() if not isinstance(v, dict)})


if __name__ == "__main__":
    main(sys.argv[1:])
