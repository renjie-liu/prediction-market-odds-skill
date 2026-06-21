import importlib.util
import math
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prediction_market_search.py"
SPEC = importlib.util.spec_from_file_location("prediction_market_search", SCRIPT)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_probability_prefers_bid_ask_midpoint():
    probability, source = module.probability_from_prices(bid=0.40, ask=0.44, displayed=0.99, last=0.10)

    assert math.isclose(probability, 0.42)
    assert source == "bid_ask_midpoint"


def test_probability_falls_back_to_displayed_price():
    probability, source = module.probability_from_prices(displayed=0.31)

    assert probability == 0.31
    assert source == "displayed_outcome_price"


def test_confidence_rewards_volume_liquidity_and_tight_spread():
    strong = {
        "volume_24h": 10000,
        "liquidity": 100000,
        "spread": 0.01,
        "price_source": "bid_ask_midpoint",
    }
    thin = {
        "volume_24h": 0,
        "liquidity": 100,
        "spread": 0.50,
        "price_source": "displayed_outcome_price",
    }

    assert module.market_signal_confidence(strong) > 90
    assert module.market_signal_confidence(thin) < 20


def test_query_terms_drops_stopwords_and_short_tokens():
    assert module.query_terms("fed rate cut") == ["fed", "rate", "cut"]
    # Stopwords ("will", "the") and 1-char tokens are dropped.
    assert module.query_terms("Will the Fed cut rates") == ["fed", "cut", "rates"]
    assert module.query_terms("") == []


def test_term_in_uses_word_boundaries_for_short_terms():
    # Short terms (<=3 chars) match whole words only, so "fed" must not match
    # the substring inside "Federico" (the original false-positive bug).
    assert module.term_in("fed", "gianluca cadenasso vs federico cina") is False
    assert module.term_in("fed", "will the fed cut rates") is True
    assert module.term_in("cut", "haircut prices") is False
    # Longer terms (>=4 chars) allow a prefix so plurals still match.
    assert module.term_in("rate", "the fed rates rise") is True


def test_contains_query_rejects_substring_false_positive():
    # "fed" must not match the substring inside "Federico" (a tennis player),
    # which is why the pagination fallback used to surface irrelevant markets.
    federico = {"title": "Gianluca Cadenasso vs Federico Cina: Total Games"}
    # A market that uses "Fed" as a whole word still matches; "rate" (>=4 chars)
    # matches "rates" by prefix.
    fed_market = {"title": "Will the Fed cut rates in 2026?"}

    assert module.contains_query(federico, "fed") is False
    assert module.contains_query(fed_market, "fed rate cut") is True


def test_rank_kalshi_series_orders_by_title_match():
    series = [
        {"ticker": "KXRATECUT", "title": "Fed rate cut"},
        {"ticker": "KXFED", "title": "Fed funds rate"},
        {"ticker": "KXTENNIS", "title": "Federico Cina match"},
    ]

    ranked = module.rank_kalshi_series(series, "fed rate cut")

    # Returns (ticker, match_count) pairs, best match first; the tennis series
    # (zero term matches) is excluded.
    assert ranked == [("KXRATECUT", 3), ("KXFED", 2)]


def test_rank_kalshi_series_keeps_best_match_above_partial_and_drops_noise():
    # Regression for the rate-hike-outranks-rate-cut bug: a partial-match series
    # ("Next Fed rate hike" shares fed+rate) must rank below the complete match,
    # and a single-term noise series ("Mortgage rate") is dropped entirely.
    series = [
        {"ticker": "FEDHIKE", "title": "Next Fed rate hike"},
        {"ticker": "KXRATECUT", "title": "Fed rate cut"},
        {"ticker": "KXMORT", "title": "Mortgage rate"},
    ]

    ranked = module.rank_kalshi_series(series, "fed rate cut")
    tickers = [ticker for ticker, _ in ranked]

    assert ranked[0] == ("KXRATECUT", 3)
    assert tickers.index("KXRATECUT") < tickers.index("FEDHIKE")
    assert "KXMORT" not in tickers
