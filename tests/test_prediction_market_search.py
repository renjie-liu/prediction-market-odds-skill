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
