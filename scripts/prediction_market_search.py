#!/usr/bin/env python3
import argparse
import json
import math
import re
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


_STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "will",
    "is", "are", "be", "by", "at", "this", "that", "next", "when", "how",
    "what", "vs", "with", "from", "do", "does", "into", "over", "than",
}


def query_terms(query):
    """Tokenize a query into meaningful lowercase terms (drops stopwords)."""
    terms = []
    for raw in re.split(r"\s+", (query or "").lower().strip()):
        token = re.sub(r"[^\w%$.]+", "", raw)
        if token and token not in _STOPWORDS and len(token) >= 2:
            terms.append(token)
    if terms:
        return terms
    fallback = (query or "").lower().strip()
    return [fallback] if fallback else []


def term_in(term, text):
    """Word-aware containment: short terms match whole words only (so 'fed'
    does not match 'Federico'); longer terms allow a prefix (so 'rate'
    still matches 'rates')."""
    if len(term) <= 3:
        return re.search(r"\b" + re.escape(term) + r"\b", text) is not None
    return re.search(r"\b" + re.escape(term), text) is not None


def contains_query(item, query):
    terms = query_terms(query)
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
    return all(term_in(term, haystack) for term in terms)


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


def fetch_kalshi_series(categories=None):
    """Fetch Kalshi series metadata. With no categories, one call returns the
    full series catalog (each entry carries a descriptive `title`)."""
    series = []
    if categories:
        for cat in categories:
            try:
                data = fetch_json(f"{KALSHI}/series?category={urllib.parse.quote(cat)}")
                series.extend(data.get("series") or [])
            except Exception:
                continue
    else:
        data = fetch_json(f"{KALSHI}/series")
        series = data.get("series") or []
    return series


def rank_kalshi_series(series, query, top_n=12):
    """Rank series by how many query terms appear in their title, best first.
    Returns a list of `(ticker, match_count)` pairs.

    Kalshi has no full-text market search, but series titles are descriptive
    (e.g. 'Fed rate cut', 'Fed funds rate'), so matching them is the reliable
    way to reach topical markets without paging the sports-heavy catalog.

    Weak partial matches are dropped when stronger matches exist: a query like
    'fed rate cut' otherwise pulls in 'Next Fed rate hike' (matches 'fed' +
    'rate'), whose high-volume markets would then outrank the actual rate-cut
    market. The `match_count` is carried downstream so the final ranking can
    prefer the series that match the query most completely."""
    terms = query_terms(query)
    scored = []
    for s in series:
        title = (s.get("title") or "").lower()
        ticker = s.get("ticker") or ""
        if not ticker:
            continue
        matched = sum(1 for t in terms if term_in(t, title))
        if matched > 0:
            scored.append((matched, -len(title), ticker))
    if not scored:
        return []
    # Keep only the stronger half of the match distribution (self-scaling so a
    # query whose best match is weak stays permissive). For 'fed rate cut' the
    # best match is 3, floor is 2, so single-term noise ('Mortgage rate') drops
    # while the Fed-rate complex is retained and ranked by completeness.
    max_matched = max(item[0] for item in scored)
    floor = max(1, (max_matched + 1) // 2)
    scored = [item for item in scored if item[0] >= floor]
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out, seen = [], set()
    for matched, _, ticker in scored:
        if ticker not in seen:
            seen.add(ticker)
            out.append((ticker, matched))
        if len(out) >= top_n:
            break
    return out


def fetch_kalshi_series_markets(ticker, limit, fetch_books=False, series_match=None):
    params = urllib.parse.urlencode({
        "series_ticker": ticker,
        "status": "open",
        "mve_filter": "exclude",
        "limit": min(1000, max(1, limit * 5)),
    })
    data = fetch_json(f"{KALSHI}/markets?{params}")
    rows = []
    for m in (data.get("markets") or []):
        row = normalize_kalshi_market(m, fetch_books=fetch_books)
        if series_match is not None:
            row["series_match"] = series_match
        rows.append(row)
    return rows


def search_kalshi(query, limit, max_pages, fetch_books=False, series_tickers=None, categories=None):
    """Find Kalshi markets for a query.

    Primary path: discover matching series (by title) and pull their open
    markets. Fallback: page open markets and match locally, for niche topics
    (e.g. one-off sports/entertainment markets) that lack a descriptive series."""
    rows = []
    seen = set()
    cap = max(limit * 4, 30)
    full_match = len(query_terms(query))

    if series_tickers:
        # Explicit series are a deliberate choice: treat as fully relevant.
        ranked = [(ticker, full_match) for ticker in series_tickers]
    else:
        try:
            ranked = rank_kalshi_series(fetch_kalshi_series(categories), query)
        except Exception:
            ranked = []

    for ticker, score in ranked:
        try:
            for row in fetch_kalshi_series_markets(ticker, limit, fetch_books, series_match=score):
                key = row.get("ticker")
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                rows.append(row)
        except Exception:
            continue
        if len(rows) >= cap:
            break

    if rows:
        return rows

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
                row = normalize_kalshi_market(market, fetch_books=fetch_books)
                row["series_match"] = full_match  # matched all query terms locally
                rows.append(row)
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
    parser.add_argument("--kalshi-series", default=None, help="Comma-separated Kalshi series tickers to query directly, e.g. KXFED,KXRATECUT (skips title discovery)")
    parser.add_argument("--kalshi-categories", default=None, help="Comma-separated Kalshi series categories to scope discovery, e.g. Economics,Financials (default: all)")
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
        kalshi_series = [s.strip() for s in (args.kalshi_series or "").split(",") if s.strip()] or None
        kalshi_categories = [c.strip() for c in (args.kalshi_categories or "").split(",") if c.strip()] or None
        jobs.append(("kalshi", lambda: search_kalshi(
            args.query, args.limit, args.kalshi_pages, args.fetch_kalshi_books,
            series_tickers=kalshi_series, categories=kalshi_categories)))

    source_counts = {}
    for name, fn in jobs:
        try:
            fetched = fn()
            source_counts[name] = len(fetched)
            rows.extend(fetched)
        except Exception as exc:
            source_counts[name] = None
            errors.append({"source": name, "error": str(exc)})

    rows = [
        row for row in rows
        if (row.get("volume_24h") or 0) >= args.min_volume_24h
        and (row.get("liquidity") or 0) >= args.min_liquidity
        and (row.get("confidence_score") or 0) >= args.min_confidence
    ]
    # Rank by query relevance first (how completely a Kalshi series title matched
    # the query), then by price-signal quality. This keeps a high-volume but
    # off-query market (e.g. a rate-hike market for a "rate cut" query) from
    # outranking the on-query market. Non-Kalshi rows come from relevance-ranked
    # searches already, so they default to full relevance.
    nterms = len(query_terms(args.query))
    rows.sort(key=lambda row: (row.get("series_match", nterms),) + quality_key(row), reverse=True)

    if args.json:
        print(json.dumps({
            "query": args.query,
            "rows": rows,
            "source_counts": source_counts,
            "errors": errors,
        }, indent=2, sort_keys=True))
    else:
        print_table(rows)
        if source_counts:
            summary = ", ".join(
                f"{name}={'error' if count is None else count}"
                for name, count in source_counts.items()
            )
            print(f"\nSources queried: {summary}")
            empty = [name for name, count in source_counts.items() if count == 0]
            if empty:
                print(f"(queried OK but returned no markets: {', '.join(empty)})")
        if errors:
            print("\nErrors:", file=sys.stderr)
            for err in errors:
                print(f"- {err['source']}: {err['error']}", file=sys.stderr)
    return 1 if errors and not rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
