"""Idle-gated connection health check (pure policy, no I/O).

Replaces SQLAlchemy's `pool_pre_ping`, which proves a connection alive on EVERY
checkout. Against the Supabase pooler that is three round trips (~385ms at the VPS's
~130ms RTT) paid before a request's own first query. A connection used a few seconds
ago does not need proving; only one that has sat idle long enough for the pooler (or a
NAT in between) to have dropped it does. `database.py` wires this to the pool's
checkin/checkout events.
"""


def needs_ping(*, last_checkin: float | None, now: float, idle_threshold_seconds: float) -> bool:
    """True when a pooled connection must be health-checked before it is handed out.

    `last_checkin` is the monotonic time the connection last went back to the pool;
    None means it was just opened (alive by construction). A threshold of 0 pings every
    reuse, which restores pre_ping-like behaviour. A `last_checkin` in the future of
    `now` (a bad caller value — monotonic clocks do not go back) is treated as idle so
    the health check fails safe rather than being skipped.
    """
    if last_checkin is None:
        return False
    idle = now - last_checkin
    return idle < 0 or idle >= idle_threshold_seconds
