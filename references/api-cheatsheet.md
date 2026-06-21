# API Cheatsheet

These notes are based on public docs checked on 2026-06-21. Verify live docs when precision matters.

## Polymarket International

Base URLs:

- Gamma discovery: `https://gamma-api.polymarket.com`
- CLOB prices/orderbooks: `https://clob.polymarket.com`

Useful endpoints:

- `GET /public-search?q={query}&events_status=active&limit_per_type=10`
- `GET /events?active=true&closed=false&limit=100&offset=0`
- `GET /markets?slug={slug}`
- `GET https://clob.polymarket.com/book?token_id={token_id}`
- `GET https://clob.polymarket.com/price?token_id={token_id}&side=BUY`
- `GET https://clob.polymarket.com/midpoint?token_id={token_id}`
- `GET https://clob.polymarket.com/spread?token_id={token_id}`
- `GET https://clob.polymarket.com/prices-history?market={token_id}&interval=1d`

Market fields:

- `outcomes` and `outcomePrices` are JSON-encoded arrays in many Gamma responses.
- `clobTokenIds` maps to outcomes by index; the first token is usually the first outcome, often Yes.
- `bestBid`, `bestAsk`, `lastTradePrice`, `spread`, `volume24hr`, and `liquidity` may be present in search/list responses.
- Use CLOB BBO/orderbook for execution-aware probability. Use `outcomePrices` as a fallback or discovery signal.

## Polymarket US

Base URL:

- `https://gateway.polymarket.us`

Useful endpoints:

- `GET /v1/search?query={query}`
- `GET /v1/markets/{slug}/bbo`
- `GET /v1/markets/{slug}/book`

Fields differ from International. Search can return `outcomePrices` and nested `markets`, but BBO may be null in search results; fetch `/bbo` or `/book` by slug when a market matters.

## Kalshi

Base URL:

- `https://external-api.kalshi.com/trade-api/v2`

Useful endpoints:

- `GET /markets?status=open&mve_filter=exclude&limit=100`
- `GET /markets/{ticker}`
- `GET /markets/{ticker}/orderbook`
- `GET /events?status=open&with_nested_markets=true&limit=200`
- `GET /series?category={category}&include_volume=true`

Kalshi discovery is filter-first, not full-text-first. For keyword search, page through open markets/events and match locally on ticker/title/subtitle/rules.

Market fields:

- `yes_bid_dollars`, `yes_ask_dollars`, `no_bid_dollars`, `no_ask_dollars`, `last_price_dollars`
- `volume_fp`, `volume_24h_fp`, `open_interest_fp`, `liquidity_dollars`
- `ticker`, `event_ticker`, `series_ticker`, `title`, `subtitle`, `rules_primary`, `rules_secondary`

Orderbook fields:

- `orderbook_fp.yes_dollars`: price/quantity bids for Yes.
- `orderbook_fp.no_dollars`: price/quantity bids for No.
- Derive `yes_ask` from No bids: `yes_ask = 1 - max(no_bid_prices)`.

## Quality Gates

Prefer a market only when:

- It is active/open and not closed/settled.
- It has nonzero useful liquidity or recent volume.
- It has both bid and ask, or a credible narrow fallback price.
- The settlement rules match the user's target event.
- The spread is not so wide that midpoint is meaningless.

When aggregating across venues, keep venue probabilities separate first, then compute an explicit weighted blend using liquidity/volume/spread weights.
