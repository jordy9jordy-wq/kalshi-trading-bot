# Research team, Phase 1: read-only data feed

This folder holds the first piece of the Discord research team. It watches the lab, the recorder and the
paper bot, and writes down what happens in each 15-minute window. It has no Discord, no AI model and no
trading code. It costs nothing to run.

## What it does
- Reads the recorder database (spot, BRTI, Kalshi book, market list), the lab's `window_log.db` and
  `tracker.db`, and the paper bot's `bot.db`. Once every 10 seconds it also asks the bot's dashboard for
  its state with one GET to `http://127.0.0.1:8080/api/state`.
- Builds one snapshot (schema version 1) of the current window. Every field carries its source, its time
  and whether it is fresh. A value that is too old is sent as missing with the reason. The old number is
  never passed on.
- Writes events to its own database, `data/team.db`: `window_open`, `minute`, `lab_decision`,
  `window_close`, `window_settled`, `window_unsettled`, `feed_stale`, `feed_recovered`.
- Each event has a fixed id (for example `window_close:KXBTC15M-26DEC190045-45`), so a restart or a
  repeat can never store it twice. Events and snapshots cannot be edited or deleted afterwards.

## What it cannot do
- It opens every other program's database read-only. A write raises an error instead of happening.
- It never reads the Kalshi key or any `.env` file, and holds no order code.
- The one network call is the GET above, to this Mac only. Any other address or path is refused.
- If it crashes or is stopped, the lab, recorder and bot carry on untouched.

One honest detail: `bot.db` runs in SQLite's WAL mode, so reading it places an ordinary read lock in the
bot's `bot.db-shm` helper file, as any reader does. The database and its log are not changed.

## Run it
Double-click `run.command`, or in Terminal:

    cd <this folder>
    python3 -m team.service            # runs until Ctrl-C
    python3 -m team.service --once     # prints one snapshot, stores nothing
    python3 -m team.tail               # in a second window: prints events as they are stored

Needs Python 3.9 or newer, nothing to install. Only one copy can run at a time. `data/status.json` shows
its health and is rewritten every few seconds.

## Check it
    python3 -m unittest discover -s tests -t .       # 27 tests on synthetic data
    python3 -m team.replay --hours 6 --out /tmp/replay.db   # replays real recorded windows

Replay uses the same code as live, with a simulated clock, and compares the events to the recorder's own
market list. Results before install are in `PHASE1_RESULTS.md`.

## Freshness limits (seconds)
spot 10, book 10, BRTI 10, lab minute row 90, bot prediction 30, bot state 30, recorder heartbeat 20.
The bot stops predicting about a minute before each close and starts again one to two minutes into the
next window. That quiet spell is expected and is not reported as a fault.

## Chart dashboard (step 1 of the build order)
Double-click `run_dashboard.command`, or run `python3 -m team.dash` and open http://127.0.0.1:5080.

- Candles are built from the recorder's Coinbase BTC-USD prices in five sizes: 10s, 15s, 1m, 5m and 15m. All
  five come from the same prices by the same rule, so a larger candle always equals its smaller ones put together.
  Time the recorder missed is left empty and counted in a note, never filled in.
- 10s and 15s candles come from about one price a second, so a wick can miss a very brief spike. Against
  Coinbase's official 1-minute candles the recorder's highs and lows are off by under $1 in the usual minute and
  under $7 in nine minutes out of ten; closes agree.
- "Auto size" changes the candle size as you zoom so that 40 to 260 candles stay on screen. Picking a size by
  hand outside that range switches it off. "Larger candles behind" draws the next size up as outlines.
- Thin grey lines mark each window's open; the dashed gold line is minute 10 of each window. The countdown turns
  gold after minute 10 and red in the last minute.
- Hovering a candle shows how many Coinbase trades happened in it. This is a count of trades, not volume: the
  recorder does not save trade sizes yet.
- The gold stepped line is the Kalshi line of each window. Arrows show how each window settled.
- The top row shows time to the close, BTC against the line, Kalshi's YES price, the lab's fair value, the
  bot's model and the 60-second BRTI average that Kalshi settles on. A value that is too old shows as "--"
  with the reason.
- The side panel shows which lab strategies are firing this minute, recent activity from the data feed,
  recent windows (click one to jump to it) and data health.
- Zones: hold Alt (Option) and click a candle to stamp a supply or demand zone from it. "Stamp from" picks the
  base candle (15m, 5m or 1m; by default the next size up from what you are viewing). The zone runs from the far
  wick to the body; a small base candle (under half the usual range of the 20 before it) uses its full range. Below
  the current price it is demand, above it supply; "Flip side" changes that. Zones are saved in real price and
  time, so they sit in the same place at every candle size.
- Taps: a tap is counted when price has first moved away by the zone's own height and then trades back to its near
  edge. A zone is retired on its third tap, when a 5-minute candle closes beyond its far edge (a wick through it
  does not count), or, for 1m and 5m zones, after 90 minutes with no tap. These are your rules shown as labels. On
  a year of BTC candles, zones held about as often on a third tap as on a first.
- A zone stamped more than 15 minutes after its candle closed is marked "stamped N min after", with a dotted line at
  the moment it was stamped, so a zone drawn with hindsight is not mistaken for one drawn in advance.
- It opens every other program's database read-only and has no AI calls. The one thing it writes is your zones, in
  its own file `data/zones.db`; any other write request is refused. The chart library
  is TradingView Lightweight Charts 5.4.0 (Apache 2.0), stored in `team/static/` so no internet is needed.

## Discord text feed (step 2 of the build order)
Posts the data feed's events to your private Discord server: window opens and results, lab signals and
data health. Text only, no AI model, no cost.

    python3 -m team.discord_feed --check    # checks the token and server, creates the channels, posts nothing
    python3 -m team.discord_feed            # runs until Ctrl-C (or double-click run_discord.command)

- The bot token lives in `~/.config/research-team/discord_token`, readable only by you. The feed never
  prints it and nothing else reads it.
- The bot must be in exactly one server. It creates a "BTC desk" category with `window-results`,
  `lab-signals` and `data-health`.
- Each event is posted once, in order, and survives restarts. After a long stop it posts a one-line
  summary instead of flooding the channels. Messages cannot ping anyone.
- It reads only the team's own `data/team.db`. It has no code that touches the lab, the bot or Kalshi.

## Step 3: the five-agent desk

`team/desk.py` and `team/llm.py`. Four analysts (Tape, Fader, Book, Models) and a Chief each give P(YES) at
minute 3 and minute 10 of every window, from numbers computed by code out of the data feed's snapshot. Takes are
stored in `data/desk.db` before the result is known and scored after settlement against Kalshi's mid price from
the same snapshot (Brier score). Posts go to `#agent-takes`; questions typed in `#ask-the-desk` are answered
(`!score` and `!cost` are free commands).

- Models: Claude Haiku 5.5 for takes, Claude Sonnet 5.5 for questions.
- Caps, enforced before every call from the API's own token counts: $1.00 a day in total, $0.60 a day for takes,
  $200 all time. Expected spend is about $0.20 to $0.30 a day.
- Needs Python 3.10 or newer with the `anthropic` package in `.venv` (the rest of the package runs on 3.9), and the
  API key saved by the owner in `~/.config/research-team/anthropic_key`.
- `.venv/bin/python -m team.desk --check` makes one tiny call and shows its cost. `--score` prints the record.
- Advisory only: no order code, no access to the lab, the bot or a Kalshi key. Nothing counts as proven before
  200 settled takes with a 95% range that stays better than Kalshi's price.
