from app.logging_utils import count_tokens, estimate_cost


def test_estimate_cost_known_and_prefix(settings):
    assert estimate_cost(settings, "gpt-4o-mini", 1_000_000, 1_000_000) == 0.75
    assert estimate_cost(settings, "gpt-4o-mini-2024-07-18", 1_000_000, 0) == 0.15
    assert estimate_cost(settings, "unknown-model", 1000, 1000) == 0.0


def test_count_tokens_positive():
    assert count_tokens("Quy trình xin nghỉ phép", "text-embedding-3-small") > 0
