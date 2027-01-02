"""One look at the unseen windows. Refuses to run unless the candidate is frozen and committed and the old bot's replay is complete, and
refuses to run twice: a mark is written before the first result is read.

python -m research.lab.holdout --open
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import subprocess
import sys

import numpy as np

from . import data, models, money, stats
from .freeze import ROOT, load_model, sha
from .paths import DATA, MARKS, PRIMARY, RESEARCH, RESULTS
from .saved import saved_forecasts

OUT = RESULTS / "holdout.json"
MARK = RESULTS / "opened.txt"
SEALED = ("out/old10.npz", "raw/k.db")
STRESS = {
    "main": {},
    "one minute later": dict(later=True),
    "one cent worse": dict(worse=0.01),
    "two cents margin": dict(margin=0.02),
    "50 cent cap": dict(cap=0.50),
    "fee doubled": dict(rate=0.14),
}


def guard() -> dict:
    """Stop when anything differs from the committed freeze, or when the unseen windows were already opened."""
    for f in (OUT, MARK):
        if f.exists():
            raise SystemExit("already opened once: " + str(f))
    man = json.loads((RESEARCH / "baseline_manifest.json").read_text())
    dirty = subprocess.run(["git", "status", "--porcelain", "research/baseline_manifest.json", "research/models",
                            "research/evaluation_protocol.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        raise SystemExit("commit the freeze first:\n" + dirty)
    for f, h in {**man["challenger"]["files"], **man["code"]}.items():
        if sha(ROOT / f) != h:
            raise SystemExit("changed since the freeze: " + f)
    if not set(SEALED) <= set(man["data"]):
        raise SystemExit("seal the replay and the answers first: python -m research.lab.seal")
    for f, h in man["data"].items():
        if sha(DATA / f) != h:
            raise SystemExit("changed since the freeze: " + f)
    if sha(RESEARCH / "evaluation_protocol.md") != man["protocol_sha256"]:
        raise SystemExit("the protocol changed since the freeze")
    man["freeze_commit"] = subprocess.run(["git", "log", "-1", "--format=%H", "--", "research/baseline_manifest.json"], cwd=ROOT,
                                          capture_output=True, text=True, check=True).stdout.strip()
    return man


def tie_readings(p0: np.ndarray, mid: np.ndarray, y: np.ndarray) -> dict[str, np.ndarray]:
    """The old bot often says exactly 0.50. Rule: YES. Two other readings: half a point, or Kalshi's side (kindest)."""
    c = stats.correct(p0, y)
    tie = np.round(p0, 4) == 0.5
    return {"rule": c, "ties count half": np.where(tie, 0.5, c), "ties take Kalshi's side": np.where(tie, stats.correct(mid, y), c)}


def drawn() -> list[str]:
    return [t for t, _ in json.loads((DATA / "ho10.json").read_text())[:4000]]


def replayed_share() -> tuple[int, int]:
    """Drawn windows that lie inside the data, and how many of them the old bot was replayed on. Reads no result."""
    z = np.load(DATA / f"out/feat_{PRIMARY}.npz")
    inside = set(z["tick"].tolist()) & set(drawn())
    return len(inside & set(np.load(DATA / "out/old10.npz")["tick"].tolist())), len(inside)


def cuts(older: dict) -> dict:
    n = older["names"]
    third = lambda v: [float(x) for x in np.percentile(v, [100 / 3, 200 / 3])]  # noqa: E731
    col = lambda k: older["X"][:, n.index(k)]  # noqa: E731
    return dict(vol=third(col("lvol")), trend=third(np.abs(col("pe900"))))


def groups(d: dict, c: dict) -> dict[str, dict[str, np.ndarray]]:
    col = lambda k: d["X"][:, d["names"].index(k)]  # noqa: E731
    v, z, pe = col("lvol"), np.abs(col("z")), np.abs(col("pe900"))
    h, wd = (d["T"] % 86400) / 3600, (d["T"] // 86400 + 4) % 7
    f = [np.sign(col(f"fut_{k}_tk5")) for k in ("BTC", "ETH", "SOL")]
    same = (f[0] == f[1]) & (f[1] == f[2])
    mon = np.array([dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m") for t in d["T"]])
    return {
        "How wild": {"calm": v < c["vol"][0], "normal": (v >= c["vol"][0]) & (v < c["vol"][1]), "wild": v >= c["vol"][1]},
        "Distance from the line": {"close": z < 0.5, "middle": (z >= 0.5) & (z < 1.5), "far": z >= 1.5},
        "Time of day": {"Asia": h < 8, "Europe": (h >= 8) & (h < 13), "US": (h >= 13) & (h < 21), "late": h >= 21},
        "Day": {"weekday": (wd > 0) & (wd < 6), "weekend": (wd == 0) | (wd == 6)},
        "Trend": {"choppy": pe < c["trend"][0], "mixed": (pe >= c["trend"][0]) & (pe < c["trend"][1]), "trending": pe >= c["trend"][1]},
        "Kalshi spread": {"1 cent": col("k_spread") < 0.0101, "wider": col("k_spread") >= 0.0101},
        "Other coins": {"BTC, ETH and SOL agree": same, "they disagree": ~same},
        "Month": {m: mon == m for m in sorted(set(mon))},
    }


def money_table(p: np.ndarray, d: dict, later: tuple[np.ndarray, np.ndarray], draws: int) -> dict:
    out = {}
    for k, kw in STRESS.items():
        kw = dict(kw)
        if kw.pop("later", False):
            kw |= dict(bid2=later[0], ask2=later[1])
        out[k] = money.summary(money.trades(p, d["bid"], d["ask"], d["y"], **kw), d["T"], draws)
    return out


def refit_monthly(older: dict, new: dict) -> np.ndarray:
    """Second reading, named in advance: the same recipe trained again at the start of each month on everything one day older."""
    X, y = np.r_[older["X"], new["X"]], np.r_[older["y"], new["y"]]
    T = np.r_[older["T"], new["T"]]
    p = np.full(len(new["y"]), np.nan)
    m = np.array([dt.datetime.fromtimestamp(t, dt.UTC).month for t in new["T"]])
    for k in sorted(set(m)):
        start = dt.datetime(2026, k, 1, tzinfo=dt.UTC).timestamp()
        tr = T < start - 86400
        p[m == k] = models.predict(models.fit_candidate(X[tr], y[tr], older["names"], 3), new["X"][m == k], new["names"])
    return p


def pick(d: dict, q: np.ndarray) -> dict:
    return {k: (v[q] if isinstance(v, np.ndarray) else v) for k, v in d.items()}


def against_the_log(d: dict, p: np.ndarray, draws: int) -> dict:
    """The second comparison: the forecasts the running bot saved itself, not the replay."""
    S, at = saved_forecasts()[PRIMARY], {t: i for i, t in enumerate(d["tick"])}
    q = np.array(sorted(at[t] for t in S if t in at), int)
    if len(q) < 30:
        return dict(n=len(q))
    p0, y, t = np.array([S[d["tick"][i]][0] for i in q]), d["y"][q], d["T"][q]
    c0 = tie_readings(p0, d["mid"][q], y)["ties take Kalshi's side"]
    return dict(n=len(q), result=stats.compare(p0, p[q], y, t, draws=draws), ties_take_kalshi=stats.compare(p0, p[q], y, t, c0=c0, draws=draws),
                new_against_kalshi=stats.compare(d["mid"][q], p[q], y, t, draws=draws))


def main(draws: int = 10_000) -> None:
    man = guard()
    done, inside = replayed_share()
    if done < 0.95 * inside:
        raise SystemExit(f"the old bot is replayed on only {done} of {inside} drawn windows; the one look would be wasted")
    RESULTS.mkdir(exist_ok=True)
    MARK.write_text(f"opened {dt.datetime.now(dt.UTC).isoformat(timespec='seconds')} with {man['freeze_commit']}\n")
    old = np.load(DATA / "out/old10.npz")
    draw = drawn()
    R = dict(opened_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), freeze_commit=man["freeze_commit"], split="unseen windows",
             baseline=man["baseline"]["id"], challenger=man["challenger"]["id"], marks={})
    rows = {}
    for mark in MARKS:
        d = data.load(mark, "unseen", _open="holdout.py")
        p = models.predict(load_model(mark), d["X"], d["names"])
        parts = models.predict(load_model(mark), d["X"], d["names"], parts=True)
        rows[mark] = dict(d=d, p=p)
        np.savez_compressed(DATA / f"out/unseen_{mark}.npz", tick=d["tick"], T=d["T"], close=d["close"], bid=d["bid"], ask=d["ask"],
                            mid=d["mid"], y=d["y"], p=p, parts=parts)
        R["marks"][mark] = dict(
            first=int(d["T"].min()), last=int(d["T"].max()), coverage=float(np.isfinite(p).mean()),
            against_kalshi=stats.compare(d["mid"], p, d["y"], d["T"], draws=draws),
            distance_rule_accuracy=float(stats.correct(d["X"][:, d["names"].index("fv")] >= 0, d["y"]).mean()),
            reliability=stats.reliability(p, d["y"], d["T"]), reliability_kalshi=stats.reliability(d["mid"], d["y"], d["T"]))
        print(mark, "done", flush=True)

    d, p = rows[PRIMARY]["d"], rows[PRIMARY]["p"]
    older = data.load(PRIMARY)
    at = {t: i for i, t in enumerate(d["tick"])}
    po = {t: v for t, v in zip(old["tick"], old["p"], strict=True)}
    covered = [t for t in draw if t in po]
    have = [t for t in covered if t in at]
    q = np.array(sorted(at[t] for t in have))
    e, p1 = pick(d, q), p[q]
    p0 = np.array([po[t] for t in e["tick"]])
    ties = tie_readings(p0, e["mid"], e["y"])
    main_ = stats.compare(p0, p1, e["y"], e["T"], draws=draws)
    R["primary"] = dict(
        mark_minutes_left=PRIMARY, drawn=len(draw), in_unseen=sum(t in at for t in draw), used=len(have), old_bot_has=len(covered),
        coverage=len(have) / len(covered), share_of_draw=len(have) / len(draw),
        result=main_, sign_test_p=stats.sign_test(main_["only_new"], main_["only_old"]),
        blocks_of_3_days=stats.compare(p0, p1, e["y"], e["T"], block=3, draws=draws),
        tie_share=float(np.mean(np.round(p0, 4) == 0.5)),
        tie_readings={k: stats.compare(p0, p1, e["y"], e["T"], c0=c, draws=draws) for k, c in ties.items() if k != "rule"},
        old_against_kalshi=stats.compare(e["mid"], p0, e["y"], e["T"], draws=draws),
        new_against_kalshi=stats.compare(e["mid"], p1, e["y"], e["T"], draws=draws),
        reliability_old=stats.reliability(p0, e["y"], e["T"]), reliability_new=stats.reliability(p1, e["y"], e["T"]))
    R["saved_log"] = against_the_log(d, p, draws)
    c = cuts(older)
    G = groups(e, c)
    R["groups"] = {k: {n: stats.compare(p0[m], p1[m], e["y"][m], e["T"][m], draws=draws) if m.sum() >= 30 else dict(n=int(m.sum()))
                       for n, m in g.items()} for k, g in G.items()}
    G = groups(d, c)
    R["groups_against_kalshi"] = {k: {n: stats.compare(d["mid"][m], p[m], d["y"][m], d["T"][m], draws=draws) if m.sum() >= 30
                                      else dict(n=int(m.sum())) for n, m in g.items()} for k, g in G.items()}
    later = data.quotes_later(e)
    raw = {t: v for t, v in zip(old["tick"], old["raw"], strict=True)}
    p0s = np.where(np.array([raw[t] for t in e["tick"]]) == 0.5, np.nan, p0)  # the running bot buys nothing when it has no opinion
    R["money_paired"] = dict(old=money_table(p0, e, later, draws), old_only_with_opinion=money_table(p0s, e, later, draws), new=money_table(p1, e, later, draws))
    n0, n0s, n1 = (money.trades(x, e["bid"], e["ask"], e["y"])["net"] for x in (p0, p0s, p1))
    D = stats.Days(e["T"], draws)
    for k, v in (("difference", n0), ("difference_with_opinion", n0s)):
        R["money_paired"][k + "_cents_per_window"] = float(100 * (n1 - v).mean())
        R["money_paired"][k + "_range"] = stats.rng(100 * D.mean(n1 - v))
    R["money_all"] = {m: money_table(rows[m]["p"], rows[m]["d"], data.quotes_later(rows[m]["d"]), draws) for m in MARKS if m > 1}
    pm = refit_monthly(older, d)
    R["refit_monthly"] = dict(against_kalshi=stats.compare(d["mid"], pm, d["y"], d["T"], draws=draws),
                              against_old=stats.compare(p0, pm[q], e["y"], e["T"], draws=draws),
                              against_frozen=stats.compare(p, pm, d["y"], d["T"], draws=draws))
    np.savez_compressed(DATA / "out/unseen_paired.npz", tick=e["tick"], T=e["T"], close=e["close"], bid=e["bid"], ask=e["ask"],
                        mid=e["mid"], y=e["y"], old=p0, opinion=np.isfinite(p0s), new=p1, monthly=pm[q], X=e["X"], names=np.array(e["names"]))
    OUT.write_text(json.dumps(R, indent=1) + "\n")
    lines = ["ticker,decision_ts,mark_minutes_left,p_yes_old_bot,p_yes_new,kalshi_mid,yes_bid,yes_ask,settled_yes"]
    lines += [f"{t},{int(s)},{PRIMARY},{a:.4f},{b:.4f},{k:.4f},{u:.4f},{v:.4f},{int(w)}" for t, s, a, b, k, u, v, w in
              zip(e["tick"], e["T"], p0, p1, e["mid"], e["bid"], e["ask"], e["y"], strict=True)]
    (RESULTS / "paired_windows.csv.gz").write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), 9, mtime=0))
    m = main_
    print(f"n {m['n']} old {100 * m['acc_old']:.2f}% new {100 * m['acc_new']:.2f}% uplift {m['uplift']:+.2f}% {np.round(m['uplift_range'], 2)}")


if __name__ == "__main__":
    if "--open" not in sys.argv:
        raise SystemExit("this opens the unseen windows once; add --open")
    main()
