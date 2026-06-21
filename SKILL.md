---
name: prediction-market-odds
description: Search Polymarket and Kalshi public prediction-market APIs, collect related markets, odds, orderbook/BBO prices, and convert them into implied probabilities. Use when you need prediction-market data, market-implied odds, probability extraction, Polymarket/Kalshi API lookup, or a reusable workflow for building prediction/forecasting features from these venues.
---

# Prediction Market Odds

## Overview

Use this skill to find related prediction markets on Polymarket and Kalshi and turn quoted prices into model-ready implied probabilities. Prefer current public API data over memory, and treat prices as market signals, not ground truth.

## Quick Start

The script path is relative to this skill's own directory (`scripts/prediction_market_search.py`). On Claude Code that resolves to `$HOME/.claude/skills/prediction-market-odds/`; on Codex, to `$HOME/.codex/skills/prediction-market-odds/`. Adjust the runtime prefix below to match where this skill is installed.

Run the bundled script for a first pass:

```bash
python3 "$HOME/.claude/skills/prediction-market-odds/scripts/prediction_market_search.py" "fed rate cut" --limit 10
```

Use JSON when feeding another model or pipeline:

```bash
python3 "$HOME/.claude/skills/prediction-market-odds/scripts/prediction_market_search.py" "bitcoin 100k" --json
```

Only public APIs are used (no keys). `curl` must be on PATH. If the script is insufficient for a task, read `references/api-cheatsheet.md` before hand-writing API calls.

## Workflow

1. Search Polymarket first when the user expects keyword search. Use International Gamma (`public-search?q=...`) unless the request is specifically about Polymarket US.
2. Search Kalshi via series discovery: match the query against series titles from `/series` (one call returns the full catalog with descriptive titles), then pull open markets for the best-matching series via `series_ticker`. This is the reliable path for macro/economic/political topics, since Kalshi has no Polymarket-style full-text market search and its catalog is dominated by sports markets that bury topical ones. The script falls back to paging open markets with local text matching for niche topics that lack a descriptive series. Use `--kalshi-series KXFED,KXRATECUT` to target known series directly, or `--kalshi-categories Economics,Financials` to scope discovery.
3. Normalize each candidate to: `source`, `title`, `market`, `outcome`, `probability`, `bid`, `ask`, `last`, `volume_24h`, `liquidity`, `url_or_ticker`, `price_source`, `confidence_score`, and `confidence_label`.
4. Prefer `midpoint = (best_bid + best_ask) / 2` for probability. If no tight BBO is available, fall back to displayed outcome price or last trade and label that fallback.
5. Filter or downweight weak markets: missing bid/ask, wide spreads, zero/low liquidity, zero volume, closed markets, combo/multivariate markets unless requested.
6. For mutually exclusive multi-outcome events, normalize probabilities across outcomes only after collecting all relevant legs and checking that they share the same event.
7. Preserve settlement text/rules when decisions or labels are ambiguous. Similar wording can still settle differently across venues.

## Probability Rules

- Polymarket prices are decimal shares from `0.00` to `1.00`; `0.63` means roughly 63% before fees/spread/slippage.
- Kalshi prices are dollar probabilities in `*_dollars` fields or cents in legacy fields; normalize to `0.00` to `1.00`.
- Kalshi orderbooks return Yes bids and No bids. Derive `yes_ask = 1 - best_no_bid` when only bids are returned.
- Convert to decimal odds with `decimal_odds = 1 / probability`; avoid this if probability is zero or missing.
- Treat `confidence_score` as a market-signal quality score, not an event probability. It combines 24h volume, liquidity, bid/ask spread, and price-source quality.

## Bundled Resources

- `scripts/prediction_market_search.py`: public API search and normalization for Polymarket International, Polymarket US, and Kalshi (Kalshi via series-title discovery, with `--kalshi-series` / `--kalshi-categories` overrides). Run with `--help` for all flags.
- `references/api-cheatsheet.md`: endpoint notes, parameter names, and price-field caveats.
