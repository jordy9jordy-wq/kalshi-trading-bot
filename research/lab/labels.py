"""What the page says about a written-down test before anything else: one plain sentence about money, and one of Jordy's three labels.
The sentences are written by hand from the result of the test; tests/test_research_lab.py checks that every number in them stands in that result.
"Not shown either way" is also the label of what looked good: nothing here has held on enough new windows yet."""
from __future__ import annotations

LOST, OPEN, NONE = "lost", "open", "none"                          # "Lost", "Not shown either way", "Not tested" on the page
CHECKS = {"E00", "E01", "E15"}                                     # checks on ourselves: nothing to label
TOO_SMALL = {"R14-1"}                                              # right more often than half, but all of its range is below what pays at 50 cents

MONEY = {
    "E17": "The learning gate made -0.29 to +0.10¢ a window. The fixed rule made +1.05¢.",
    "E18": "Buying on the forecast alone made +0.17¢ a contract on all 11,383 windows, and lost 1.94¢ on the 3,963 matched ones.",
    "E21": "It made +2.40¢ a contract on unseen windows, and +1.69¢ paid a minute later.",
    "R9-1": "The buys it kept lost 0.5¢ a contract, the ones it skipped made +3.7¢.",
    "R9-2": "The buys it kept made +2.9¢ a contract, the ones it skipped +0.5¢.",
    "R9-3": "The buys it kept made +1.1¢ a contract, the ones it skipped +1.5¢.",
    "R9-4": "The buys it kept made +3.8¢ a contract, the ones it skipped +4.7¢.",
    "R10-1": "Kalshi's favorite, when cheap, made +4.0¢ a contract on 381 buys.",
    "R10-2": "The other side, held, made +7.1¢ a contract, on only 130 buys.",
    "R10-3": "A quick scalp against the market lost 2.0¢ a contract last winter, and lost 4.9¢ from May to August.",
    "R10-4": "A scalp against the market, or else held, lost 2.2¢ a contract last winter, and lost 4.9¢ from May to August.",
    "R10-5": "Bought at once it made +4.0¢ a contract last winter, a minute later +1.4¢.",
    "R11-1": "The extra buys lost 2.4¢ a contract.",
    "R12-1": "Offering first made +2.1¢ a contract, paying at once +3.5¢.",
    "R13-2": "After two or more flips it made +8.3¢ a contract, on the calm ones +4.7¢.",
    "R13-3": "With 5 minutes left it made +4.0¢ a contract, with 3 minutes left +1.4¢.",
    "R14-1": "Right 51.0 times in 100. To pay at 50¢ it needs 51.75.",
    "R14-3": "With long-run delta it made +5.4¢ a contract, against it +5.5¢.",
    "R14-4": "It lost 1.7¢ a contract on 15,664 buys.",
    "R14-6": "It made +1.5¢ a contract on 1,515 buys.",
    "R14-8": "It lost 1.7¢ a contract on 5,113 buys.",
    "R15": "About $4.5 a day in, and $15.9 a day lost on bad fills.",
    "S01": "It made +1.31¢ a contract on 910 buys.",
    "S02": "It made +0.34¢ a contract, the old strategy lost 6.13¢.",
}


def label(r: dict) -> str | None:
    if r["experiment_id"] in CHECKS:
        return None
    if r["status"].startswith("BLOCKED"):
        return NONE
    return LOST if r["verdict"].startswith("Lost") or r["experiment_id"] in TOO_SMALL else OPEN
