"""Idle-gated connection health check — the policy that replaced `pool_pre_ping`.

`pool_pre_ping=True` cost 3 round trips on EVERY checkout. The API is ~130ms from the
Supabase pooler, so that was ~385ms added to every request (measured on the VPS:
one-query request 772ms with it, 387ms without). A connection that was used moments
ago does not need proving alive; only one that sat idle long enough for the pooler to
have dropped it does.
"""
from src.db_ping import needs_ping


def test_fresh_connection_is_never_pinged():
    # last_checkin None = the pool just opened it; it is alive by construction.
    assert needs_ping(last_checkin=None, now=100.0, idle_threshold_seconds=30.0) is False


def test_recently_used_connection_is_not_pinged():
    assert needs_ping(last_checkin=95.0, now=100.0, idle_threshold_seconds=30.0) is False


def test_idle_connection_is_pinged():
    assert needs_ping(last_checkin=60.0, now=100.0, idle_threshold_seconds=30.0) is True


def test_exactly_at_threshold_is_pinged():
    assert needs_ping(last_checkin=70.0, now=100.0, idle_threshold_seconds=30.0) is True


def test_zero_threshold_pings_every_reuse():
    # The escape hatch: DB_PING_IDLE_SECONDS=0 restores pre_ping-like behaviour.
    assert needs_ping(last_checkin=99.9, now=100.0, idle_threshold_seconds=0.0) is True


def test_clock_going_backwards_is_treated_as_idle():
    # time.monotonic() cannot go back, but a bad caller value must fail safe (ping),
    # not skip the health check.
    assert needs_ping(last_checkin=200.0, now=100.0, idle_threshold_seconds=30.0) is True
