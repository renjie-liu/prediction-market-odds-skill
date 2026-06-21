#!/usr/bin/env python3
import argparse
import json
import math
import shutil
import subprocess
import sys
import urllib.parse


POLY_INT = "https://gamma-api.polymarket.com"
POLY_US = "https://gateway.polymarket.us"
KALSHI = "https://external-api.kalshi.com/trade-api/v2"


def fetch_json(url):
    if not shutil.which("curl"):
        raise RuntimeError("curl is required")
    proc = subprocess.run(
        ["curl", "-fsSL", url],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"request failed: {url}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def parse_jsonish(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def num(value):
    if value is None or value == "":
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def nonzero(value):
    f = num(value)
    return f if f is not None and f > 0 else None


def probability_from_prices(bid=None, ask=None, displayed=None, last=None):
    bid = nonzero(bid)
    ask = nonzero(ask)
    displayed = nonzero(displayed)
    last = nonzero(last)
    if bid is not None and ask is not None and ask >= bid:
        return (bid + ask) / 2, "bid_ask_midpoint"
    if displayed is not None:
        return displayed, "displayed_outcome_price"
    if last is not None:
        return last, "last_trade"
    if bid is not None:
        return bid, "bid_only"
    if ask is not None:
        return ask, "ask_only"
    return None, "missing"


def decimal_odds(probability):
    if probability is None or probability <= 0:
        return None
    return 1.0 / probability


def market_signal_confidence(row):
    """Score how reliable the quoted market price is as a signal."""
    volume = max(row.get("volume_24h") or 0, 0)
    liquidity = max(row.get("liquidity") or 0, 0)
    spread = row.get("spread")
    price_source = row.get("price_source")

    volume_score = min(1.0, math.log10(1 + volume) / 4.0)
    liquidity_score = min(1.0, math.log10(1 + liquidity) / 5.0)
    if spread is None:
        spread_score = 0.25
    else:
        spread_score = max(0.0, min(1.0, 1 - spread / 0.10))

    if price_source == "bid_ask_midpoint":
        source_score = 1.0
    elif price_source == "last_trade":
        source_score = 0.70
    elif price_source == "displayed_outcome_price":
        source_score = 0.55
    elif price_source in ("bid_only", "ask_only"):
        source_score = 0.45
    else:
        source_score = 0.0

    score = 100 * source_score * (
        0.45 * volume_score +
        0.35 * liquidity_score +
        0.20 * spread_score
    )
    return round(score, 1)


def confidence_label(score):
    if score >= 75:
        return "high"
    if score >= 50:
        return "medium"
    if score >= 30:
        return "low"
    return "thin"


def clean_text(*parts):
    return " ".join(str(p or "") for p in parts).strip()


def contains_query(item, query):
    terms = [t.lower() for t in query.split() if t.strip()]
    if not terms:
        return True
    haystack = clean_text(
        item.get("ticker"),
        item.get("event_ticker"),
        item.get("series_ticker"),
        item.get("title"),
        item.get("subtitle"),
        item.get("yes_sub_title"),
        item.get("no_sub_title"),
        item.get("rules_primary"),
        item.get("rules_secondary"),
    ).lower()
    return all(term in haystack for term in terms)


def add_common(row):
    p = row.get("probability")
    row["decimal_odds"] = decimal_odds(p)
    if p is not None:
        row["probability_pct"] = p * 100
    score = market_signal_confidence(row)
    row["confidence_score"] = score
    row["confidence_label"] = confidence_label(score)
    return row


def normalize_poly_market(source, event, market, market_url_prefix):
    outcomes = parse_jsonish(market.get("outcomes"))
    prices = parse_jsonish(market.get("outcomePrices"))
    token_ids = parse_jsonish(market.get("clobTokenIds"))
    rows = []
    if not outcomes and prices:
        outcomes = [f"Outcome {i + 1}" for i in range(len(prices))]
    if not outcomes:
        outcomes = ["Yes"]

    for i, outcome in enumerate(outcomes):
        displayed = num(prices[i]) if i < len(prices) else None
        # Search responses expose BBO mostly for the primary/Yes side.
        bid = num(market.get("bestBid")) if i == 0 else None
        ask = num(market.get("bestAsk")) if i == 0 else None
        last = num(market.get("lastTradePrice")) if i == 0 else None
        probability, price_source = probability_from_prices(bid, ask, displayed, last)
        slug = market.get("slug")
        rows.append(add_common({
            "source": source,
            "event": event.get("title") or event.get("slug"),
            "market": market.get("question") or market.get("title") or slug,
            "outcome": str(outcome),
            "probability": probability,
            "price_source": price_source,
            "bid": bid,
            "ask": ask,
            "last": last,
            "displayed_price": displayed,
            "spread": (ask - bid) if bid is not None and ask is not None else None,
            "volume_24h": num(market.get("volume24hr") or market.get("volume24hrClob")),
            "liquidity": num(market.get("liquidity") or market.get("liquidityClob")),
            "ticker": event.get("ticker"),
            "slug": slug,
            "token_id": token_ids[i] if i < len(token_ids) else None,
            "url": f"{market_url_prefix}/{slug}" if slug else None,
        }))
    return rows


def search_polymarket_int(query, limit):
    params = urllib.parse.urlencode({
        "q": query,
        "events_status": "active",
        "limit_per_type": limit,
    })
    data = fetch_json(f"{POLY_INT}/public-search?{params}")
    rows = []
    for event in data.get("events") or []:
        for market in event.get("markets") or []:
            if market.get("closed") is True or market.get("active") is False:
                continue
            rows.extend(normalize_poly_market("polymarket_int", event, market, "https://polymarket.com/market"))
    return rows


def search_polymarket_us(query, limit):
    params = urllib.parse.urlencode({
        "query": query,
        "limit": limit,
        "status": "active",
    })
    data = fetch_json(f"{POLY_US}/v1/search?{params}")
    rows = []
    for event in data.get("events") or []:
        for market in event.get("markets") or []:
            if market.get("closed") is True or market.get("active") is False:
                continue
            rows.extend(normalize_poly_market("polymarket_us", event, market, "https://polymarket.us/event"))
    return rows


def best_price(levels):
    prices = [num(level[0]) for level in levels or [] if level]
    prices = [p for p in prices if p is not None]
    return max(prices) if prices else None


def kalshi_orderbook_prices(ticker):
    data = fetch_json(f"{KALSHI}/markets/{urllib.parse.quote(ticker)}/orderbook")
    book = data.get("orderbook_fp") or data.get("orderbook") or {}
    yes_bid = best_price(book.get("yes_dollars") or book.get("yes"))
    no_bid = best_price(book.get("no_dollars") or book.get("no"))
    yes_ask = 1 - no_bid if no_bid is not None else None
    return yes_bid, yes_ask


def normalize_kalshi_market(market, fetch_books=False):
    bid = num(market.get("yes_bid_dollars"))
    ask = num(market.get("yes_ask_dollars"))
    if fetch_books and market.get("ticker") and (not nonzero(bid) or not nonzero(ask)):
        try:
            book_bid, book_ask = kalshi_orderbook_prices(market["ticker"])
            bid = book_bid if book_bid is not None else bid
            ask = book_ask if book_ask is not None else ask
        except Exception:
            pass
    last = num(market.get("last_price_dollars"))
    probability, price_source = probability_from_prices(bid, ask, None, last)
    return add_common({
        "source": "kalshi",
        "event": market.get("event_ticker"),
        "market": market.get("title") or market.get("subtitle") or market.get("ticker"),
        "outcome": "Yes",
        "probability": probability,
        "price_source": price_source,
        "bid": bid,
        "ask": ask,
        "last": last,
        "displayed_price": None,
        "spread": (ask - bid) if bid is not None and ask is not None else None,
        "volume_24h": num(market.get("volume_24h_fp")),
        "liquidity": num(market.get("liquidity_dollars")),
        "ticker": market.get("ticker"),
        "slug": None,
        "token_id": None,
        "url": f"https://kalshi.com/markets/{market.get('ticker')}" if market.get("ticker") else None,
    })


def search_kalshi(query, limit, max_pages, fetch_books=False):
    rows = []
    cursor = ""
    for _ in range(max_pages):
        params = {
            "status": "open",
            "mve_filter": "exclude",
            "limit": min(1000, max(1, limit * 20)),
        }
        if cursor:
            params["cursor"] = cursor
        data = fetch_json(f"{KALSHI}/markets?{urllib.parse.urlencode(params)}")
        for market in data.get("markets") or []:
            if contains_query(market, query):
                rows.append(normalize_kalshi_market(market, fetch_books=fetch_books))
                if len(rows) >= limit:
                    return rows
        cursor = data.get("cursor") or ""
        if not cursor:
            break
    return rows


def quality_key(row):
    probability = row.get("probability")
    spread = row.get("spread")
    volume = row.get("volume_24h") or 0
    liquidity = row.get("liquidity") or 0
    has_mid = row.get("price_source") == "bid_ask_midpoint"
    return (
        1 if probability is not None else 0,
        1 if has_mid else 0,
        volume,
        liquidity,
        -(spread if spread is not None else 99),
    )


def print_table(rows):
    if not rows:
        print("No matching markets found.")
        return
    header = f"{'source':<16} {'prob':>7} {'conf':>7} {'bid':>7} {'ask':>7} {'outcome':<12} {'src':<22} market"
    print(header)
    print("-" * len(header))
    for row in rows:
        prob = row.get("probability_pct")
        confidence = row.get("confidence_score")
        bid = row.get("bid")
        ask = row.get("ask")
        outcome = str(row.get("outcome") or "")
        if len(outcome) > 12:
            outcome = outcome[:9] + "..."
        market = row.get("market") or ""
        if len(market) > 78:
            market = market[:75] + "..."
        print(
            f"{row.get('source',''):<16} "
            f"{(f'{prob:.1f}%' if prob is not None else '-'):>7} "
            f"{(f'{confidence:.0f}' if confidence is not None else '-'):>7} "
            f"{(f'{bid:.3f}' if bid is not None else '-'):>7} "
            f"{(f'{ask:.3f}' if ask is not None else '-'):>7} "
            f"{outcome:<12} "
            f"{row.get('price_source',''):<22} {market}"
        )


def main():
    parser = argparse.ArgumentParser(description="Search Polymarket and Kalshi odds and normalize implied probabilities.")
    parser.add_argument("query", help="Keyword query, e.g. 'fed rate cut' or 'bitcoin 100k'")
    parser.add_argument("--source", choices=["all", "polymarket-int", "polymarket-us", "kalshi"], default="all")
    parser.add_argument("--limit", type=int, default=10, help="Maximum rows per source before outcome expansion/filtering")
    parser.add_argument("--kalshi-pages", type=int, default=5, help="Maximum Kalshi market pages for local text search")
    parser.add_argument("--fetch-kalshi-books", action="store_true", help="Fetch Kalshi orderbooks to derive missing yes asks")
    parser.add_argument("--min-volume-24h", type=float, default=0.0)
    parser.add_argument("--min-liquidity", type=float, default=0.0)
    parser.add_argument("--min-confidence", type=float, default=0.0, help="Minimum signal confidence score from 0 to 100")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of a compact table")
    args = parser.parse_args()

    rows = []
    errors = []
    jobs = []
    if args.source in ("all", "polymarket-int"):
        jobs.append(("polymarket_int", lambda: search_polymarket_int(args.query, args.limit)))
    if args.source in ("all", "polymarket-us"):
        jobs.append(("polymarket_us", lambda: search_polymarket_us(args.query, args.limit)))
    if args.source in ("all", "kalshi"):
        jobs.append(("kalshi", lambda: search_kalshi(args.query, args.limit, args.kalshi_pages, args.fetch_kalshi_books)))

    for name, fn in jobs:
        try:
            rows.extend(fn())
        except Exception as exc:
            errors.append({"source": name, "error": str(exc)})

    rows = [
        row for row in rows
        if (row.get("volume_24h") or 0) >= args.min_volume_24h
        and (row.get("liquidity") or 0) >= args.min_liquidity
        and (row.get("confidence_score") or 0) >= args.min_confidence
    ]
    rows.sort(key=quality_key, reverse=True)

    if args.json:
        print(json.dumps({"query": args.query, "rows": rows, "errors": errors}, indent=2, sort_keys=True))
    else:
        print_table(rows)
        if errors:
            print("\nErrors:", file=sys.stderr)
            for err in errors:
                print(f"- {err['source']}: {err['error']}", file=sys.stderr)
    return 1 if errors and not rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
