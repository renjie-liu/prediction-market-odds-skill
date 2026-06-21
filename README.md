# Prediction Market Odds Skill

Search public Polymarket and Kalshi prediction-market APIs, collect related markets, normalize quoted odds into implied probabilities, and score how reliable each quoted price is as a market signal.

This repository is designed to work as:

- a Codex skill
- a Claude Code skill
- a standalone CLI script for prediction-market research

## What It Does

- Searches Polymarket International, Polymarket US, and Kalshi public market-data endpoints.
- Finds Kalshi markets via series-title discovery (Kalshi has no full-text market search), with a paging fallback for niche topics.
- Normalizes probabilities from bid/ask midpoint when available.
- Falls back to displayed outcome price or last trade when no clean BBO exists.
- Returns bid, ask, last, spread, liquidity, 24h volume, URL/ticker, and price source.
- Adds `confidence_score` and `confidence_label` so thin/noisy markets can be downweighted.
- Reports per-source result counts (`source_counts`) so an empty venue is visible, not silently dropped.

## Quick Start

Run the CLI directly:

```bash
python3 scripts/prediction_market_search.py "Fed rate cut 2026" --limit 10
```

Emit JSON for another model, notebook, or pipeline:

```bash
python3 scripts/prediction_market_search.py "Micron MU earnings" --source polymarket-int --json
```

Filter to stronger signals:

```bash
python3 scripts/prediction_market_search.py "WTI crude oil June 2026" --min-confidence 75
```

## Install As A Codex Skill

```bash
mkdir -p "$HOME/.codex/skills/prediction-market-odds"
cp -R SKILL.md scripts references agents "$HOME/.codex/skills/prediction-market-odds/"
```

Then ask Codex something like:

```text
Use $prediction-market-odds to search macro events and convert odds into probabilities.
```

## Install As A Claude Code Skill

```bash
mkdir -p "$HOME/.claude/skills/prediction-market-odds"
cp -R SKILL.md scripts references agents "$HOME/.claude/skills/prediction-market-odds/"
```

## Confidence Score

`confidence_score` is not the probability that the event will happen. It is a rough 0-100 score for how much weight to give the quoted market price.

The score combines:

- 24h volume
- market liquidity
- bid/ask spread
- price source quality

Formula:

```text
volume_score = min(1, log10(1 + volume_24h) / 4)
liquidity_score = min(1, log10(1 + liquidity) / 5)
spread_score = max(0, 1 - bid_ask_spread / 0.10)

confidence = 100 * source_score * (
  0.45 * volume_score +
  0.35 * liquidity_score +
  0.20 * spread_score
)
```

Labels:

- `high`: 75+
- `medium`: 50-74.9
- `low`: 30-49.9
- `thin`: below 30

Use the score to rank or downweight markets. Do not treat it as calibration proof.

## Notes

- Polymarket prices are decimal shares from 0.00 to 1.00.
- Kalshi dollar-price fields are normalized to 0.00 to 1.00.
- Kalshi orderbooks expose Yes bids and No bids; the script can derive Yes asks from No bids with `--fetch-kalshi-books`.
- Kalshi discovery matches the query against series titles by default. Use `--kalshi-series KXFED,KXRATECUT` to target known series directly, or `--kalshi-categories Economics,Financials` to scope discovery.
- Settlement rules matter. Similar markets can resolve differently.
- Public APIs can change; see `references/api-cheatsheet.md` for endpoint notes.

## License

MIT
