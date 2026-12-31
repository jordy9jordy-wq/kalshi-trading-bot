"""Joins the checked source notes with what became of each idea here, and writes research/source_registry.csv.
The notes are the reading of each video or paper. The decision and its reason are ours. python -m research.lab.sources"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .paths import DATA, RESEARCH

COLUMNS = (
    "source_id video_id playlist_id canonical_url title creator published_at access_status metadata_status transcript_status reviewed_timestamp_ranges "
    "source_type linked_paper_urls linked_repo_urls repo_commit license original_claim evidence_level dataset horizon label model metrics validation_method "
    "limitations BTC15m_transferability hypothesis_ids experiment_ids adopted_or_rejected reason retrieval_date"
).split()
INPUT, METHOD, LOST, NO, BLOCKED = "in the blend", "method used", "tested, no gain", "not used", "blocked"
BASICS = "Teaches basics. Nothing in it can be tested on a 15-minute window."
MONEY = "Fees, spread and the worst fall are counted in our money test."
FLOW = "Buyers against sellers was tested alone: a very small gain, inside the noise. It is one of the 77 inputs."
TREND = "Recent moves were tested alone: a very small gain, inside the noise. They are among the 77 inputs."
DIP = "Close within the range, highs and lows, and runs of one side were tested. No clear gain over Kalshi's price."
PAIRS = "Bitcoin against Ether and against Solana as a stretched gap was tested. No clear gain."
FUT = "Futures premium, funding and open positions were tested alone. No gain. They are among the 77 inputs."
LIQ = "No history of forced sales for these months was within reach, so the main idea could not be tested. Open futures positions, a rough stand-in, added nothing."
NET = "A small neural net on the same inputs did not beat Kalshi's price."
SEARCH = "We tried 60 settings and list every one, failures too. The luck check repeated the 17 models, not the 60 settings."
LUCK = "The luck check comes from here: fit the 17 models again on shifted data and see how often chance does as well. The 60 settings were not part of the repeats."
REGIME = "Calm and wild markets were tested as inputs and are shown apart on the page. No clear gain alone."
OTHER = "The first moves of other coins were tested alone. No clear gain. They are among the 77 inputs."
BOOK = "Kalshi keeps no history of its order book. A coarse Binance futures book was tested instead. No clear gain."
PICK: dict[str, tuple[str, str]] = {
    "V02": (LOST, NET + " Monthly re-learning, the other idea in it, was not shown to help."),
    "V04": (BLOCKED, "No speech or captions could be read, and the notebook could not be opened. Its general idea, a small net, was tested and did not help."),
    "V05": (LOST, "A learned take-or-skip rule earned about nothing. The plain fee rule did better on the same windows."),
    "V06": (NO, "A 15-second clip with no method in it."),
    "V07": (LOST, NET + " Predicting the next price was not used: the question is above or below the line."),
    "V08": (METHOD, LUCK),
    "V01": (NO, "A beginners' course. The parts that can be tested are listed lecture by lecture."),
    "V03": (LOST, NET),
    "V03P": (BLOCKED, LIQ),
    "V03P-02": (METHOD, "General advice we follow: count every try, keep the model simple enough to explain."),
    "V03P-03": (BLOCKED, LIQ), "V03P-04": (BLOCKED, LIQ), "V03P-06": (BLOCKED, LIQ), "V03P-07": (BLOCKED, LIQ), "V03P-08": (BLOCKED, LIQ),
    "V03P-05": (BLOCKED, "The 75% claim does not fit the counts shown on screen. " + LIQ),
    "V01-04": (METHOD, "Who is first in line matters. We only count buys at the price a seller really asked."),
    "V01-05": (LOST, BOOK),
    "V01-06": (INPUT, FLOW),
    "V01-07": (METHOD, MONEY), "V01-08": (METHOD, MONEY), "V01-13": (METHOD, MONEY), "V01-34": (METHOD, MONEY),
    "V01-10": (INPUT, TREND), "V01-11": (INPUT, TREND), "V01-18": (INPUT, TREND), "V01-19": (INPUT, TREND), "V01-20": (INPUT, TREND), "V01-33": (INPUT, TREND),
    "V01-12": (INPUT, OTHER), "V01-21": (INPUT, OTHER),
    "V01-14": (INPUT, FUT), "V01-16": (INPUT, FUT), "V01-17": (INPUT, FUT),
    "V01-22": (LOST, PAIRS), "V01-23": (LOST, PAIRS), "V01-27": (LOST, PAIRS), "V01-29": (LOST, PAIRS),
    "V01-24": (METHOD, SEARCH), "V01-25": (METHOD, SEARCH), "V01-26": (METHOD, SEARCH), "V01-30": (METHOD, SEARCH),
    "V01-28": (METHOD, "Trees were tested alone and lost nothing and won nothing. A small one is a third of the blend."),
    "V01-31": (METHOD, "Its warning, that a smaller error need not mean more money, is why the page keeps the two apart."),
    "V01-32": (METHOD, "We judge by money after costs as well as by the size of the error."),
    "P01": (INPUT, FLOW), "P05": (INPUT, FLOW), "P22": (INPUT, FLOW),
    "P02": (LOST, BOOK), "P18": (BLOCKED, "It gives the book now, not in the past. " + BOOK),
    "P03": (BLOCKED, "It needs every change of the order book, which Kalshi does not keep. A small net on our inputs did not help."),
    "P04": (INPUT, OTHER), "P06": (LOST, PAIRS), "P07": (LOST, PAIRS), "P08": (INPUT, TREND), "P09": (METHOD, SEARCH),
    "P10": (BLOCKED, "The page could not be opened, so nothing is claimed from it."),
    "P11": (METHOD, "The two error scores on the page come from here: they reward an honest chance, not only the right side."),
    "P12": (METHOD, "The likely ranges come from drawing whole days again and again, because windows close in time are alike."),
    "P13": (LOST, "A learned take-or-skip rule earned about nothing."), "P14": (LOST, "A learned take-or-skip rule earned about nothing."),
    "P15": (METHOD, "Kalshi's price was re-scaled on earlier windows. The free-form way lost, the simple way is one part of the blend."),
    "P16": (METHOD, "It defines the answer: the average of the last 60 seconds against the average of the 60 seconds before the open."),
    "P17": (METHOD, "Our own recording of the index was used to check the answer key. A full history was not within reach."),
    "P19": (METHOD, "The fee formula in the money test. The page does not name this market, so twice the fee was tested too."),
    "P20": (LOST, "Cheap sides priced too high: re-scaling Kalshi's price for this lost against the price itself."),
    "P21": (NO, "It is about markets that settle on one last price. Kalshi takes an average of 60 seconds."),
    "P23": (METHOD, "The closest test to ours. It is why Kalshi's price, and not a coin flip, is the thing to beat."),
    "V09": (LOST, DIP), "V09-06": (INPUT, REGIME), "V09-14": (LOST, REGIME + " Monthly re-learning was not shown to help."), "V09-10": (INPUT, OTHER),
    "V09-13": (LOST, DIP + " " + SEARCH), "V09-12": (NO, "Daily stock rules that sell on strength. A 15-minute contract settles by itself."),
    "V09-02": (NO, "Daily stock rules that sell on strength. A 15-minute contract settles by itself."),
    "V09-15": (NO, "A welcome clip without a method."), "V09-16": (NO, "A 12-second clip without a method."), "V09-17": (NO, "A 12-second clip without a method."),
}


def rows() -> list[dict]:
    out: list[dict] = []
    for f in sorted((DATA / "src/rows").glob("*.json")):
        d = json.loads(f.read_text())
        out += d if isinstance(d, list) else d["rows"]
    for r in out:
        i = r["source_id"]
        r["adopted_or_rejected"], r["reason"] = PICK.get(i) or ((LOST, DIP) if i.startswith("V09") else (NO, BASICS))
        r["retrieval_date"] = "2026-12-31"
        if i == "P10" and r["title"] == "not stated":
            r["title"] = "Paper that could not be opened"
    order = lambda r: (r["source_id"][0] != "V", r["source_id"])  # noqa: E731
    return sorted(out, key=order)


def main() -> None:
    R = rows()
    assert len({r["source_id"] for r in R}) == len(R) and not set(PICK) - {r["source_id"] for r in R}, set(PICK) - {r["source_id"] for r in R}
    with (RESEARCH / "source_registry.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS)
        w.writeheader()
        w.writerows({c: r.get(c, "not stated") for c in COLUMNS} for r in R)
    n: dict[str, int] = {}
    for r in R:
        n[r["adopted_or_rejected"]] = n.get(r["adopted_or_rejected"], 0) + 1
    print(len(R), "sources", n, Path("research/source_registry.csv"))


if __name__ == "__main__":
    main()
