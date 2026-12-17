"""Async SQLAlchemy 2.0 engine factory for Supabase Postgres.

Two modes, and the difference is load-bearing:

  - **API engine** (`get_api_session`) — ONE long-lived pooled engine for the
    FastAPI process. Every HTTP route uses this. A pooled connection is reused
    across requests, so a write costs one round-trip set, not a TCP connect +
    TLS handshake + Postgres auth first.
  - **Task engine** (`make_task_session`, NullPool) — a fresh engine per Celery
    task, disposed on exit. Required, not preference: each task runs
    `asyncio.run()` in its own event loop, and an asyncpg connection is bound to
    the loop that opened it — reusing a pooled one across loops corrupts it.

WHY THE SPLIT MATTERS (perf): the API routes used to call `make_task_session()`,
so every dashboard save/update/status change paid a full connect + TLS handshake
to the Supabase pooler (~150-400ms on Railway → ap-south-1) before doing any
work, then threw the connection away. Under concurrency it also opened one
pooler connection per in-flight request, which is how a session-mode pooler runs
out of slots. Routes now share a small pool.

**Never call `get_api_session()` from a Celery task** and never call
`make_task_session()` from a request path.

IMPORTANT: The API engine is created at module import time (thread-safe eager
init). Connections themselves are opened lazily, inside the event loop that
first needs one — which is the server's loop, as required.

Worker pool requirement: Celery workers MUST use --pool=prefork (or solo/threads).
gevent/eventlet monkey-patching breaks asyncio.run() inside tasks.
"""

import ssl
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from sqlalchemy import event, exc
from sqlalchemy.util import await_only
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from .config import get_settings
from .db_ping import needs_ping

# Supabase's pooler serves a cert chain rooted at its own private CA
# ("Supabase Root 2021 CA"), not a publicly-trusted root — no public CA
# bundle (system or certifi) will ever verify it. Pinning Supabase's own
# published root CA (downloaded from their dashboard) keeps full
# certificate verification instead of disabling it. A plain SSLContext
# also makes asyncpg skip its default client-cert auto-probe at
# ~/.postgresql/postgresql.{crt,key}, which raises PermissionError
# (instead of a clean "not found") on Railway's sandboxed root filesystem.
_SUPABASE_CA = Path(__file__).parent.parent / "certs" / "supabase-prod-ca-2021.crt"
_SSL_CONTEXT = ssl.create_default_context(cafile=_SUPABASE_CA)


def _make_app_engine():
    """Pooled engine for the API process. Sizing and recycling come from config —
    a session-mode pooler has a finite client-connection budget shared with the
    workers, so this is a deployment fact, not a constant."""
    settings = get_settings()
    connect_args: dict = {"ssl": _SSL_CONTEXT}
    if settings.DB_DISABLE_PREPARED_STATEMENT_CACHE:
        # Required against a TRANSACTION-mode pooler once connections are reused —
        # see the setting's comment in config.py for the failure it prevents.
        connect_args["prepared_statement_cache_size"] = 0
    return create_async_engine(
        settings.DATABASE_URL,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        # Waiting forever for a pooled connection turns a saturated pool into a
        # hung dashboard. Fail fast so the route returns a real error instead.
        pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
        # Supabase closes idle connections and the pooler is restarted on their
        # side without notice; both leave a stale socket in the pool that fails
        # the NEXT request. `pool_recycle` plus the idle-gated ping below absorb both.
        #
        # NOT `pool_pre_ping=True`: that proves every connection alive on every
        # checkout, ~3 round trips each. Measured on the VPS (128ms RTT to the pooler)
        # a one-query request took 772ms with it and 387ms without — the ping was half
        # of every request. See `_install_idle_ping`.
        pool_recycle=settings.DB_POOL_RECYCLE_SECONDS,
        connect_args=connect_args,
    )


_LAST_CHECKIN_KEY = "topaz_last_checkin"
# A dead socket can hang until the OS gives up; a stuck ping must not stall the request.
_PING_TIMEOUT_SECONDS = 5.0


def _install_idle_ping(engine: AsyncEngine, idle_threshold_seconds: float) -> None:
    """Health-check a pooled connection only when it has sat idle.

    A connection returned to the pool moments ago is alive; one idle for a minute may
    have been dropped by the pooler. Raising DisconnectionError from a pool `checkout`
    listener makes SQLAlchemy discard that connection and transparently check out a
    fresh one, which is exactly what `pool_pre_ping` did — just not on every request.
    """
    sync_engine = engine.sync_engine

    @event.listens_for(sync_engine, "connect")
    def _on_connect(dbapi_connection, connection_record):  # pragma: no cover - needs a DB
        connection_record.info.pop(_LAST_CHECKIN_KEY, None)

    @event.listens_for(sync_engine, "checkin")
    def _on_checkin(dbapi_connection, connection_record):  # pragma: no cover - needs a DB
        connection_record.info[_LAST_CHECKIN_KEY] = time.monotonic()

    @event.listens_for(sync_engine, "checkout")
    def _on_checkout(dbapi_connection, connection_record, connection_proxy):  # pragma: no cover
        if not needs_ping(
            last_checkin=connection_record.info.get(_LAST_CHECKIN_KEY),
            now=time.monotonic(),
            idle_threshold_seconds=idle_threshold_seconds,
        ):
            return
        try:
            # The raw asyncpg connection, one simple-protocol round trip. The dialect's
            # own `do_ping` wraps the query in BEGIN / prepare / ROLLBACK — four round
            # trips (~500ms here) — which would make the rare idle ping cost more than
            # the request it guards. `select 1`, not `;`: asyncpg cannot decode the
            # command tag of an empty query and raises on a perfectly healthy connection.
            await_only(
                connection_record.driver_connection.execute("select 1", timeout=_PING_TIMEOUT_SECONDS)
            )
        except Exception as err:  # noqa: BLE001 - any ping failure means "do not reuse"
            raise exc.DisconnectionError(f"idle connection failed its ping: {err}") from err


# Eager init at module load — avoids the M-1 check-and-set race under threaded servers.
_app_engine = _make_app_engine()
_install_idle_ping(_app_engine, get_settings().DB_PING_IDLE_SECONDS)
_app_session_factory = async_sessionmaker(_app_engine, expire_on_commit=False)


@asynccontextmanager
async def get_api_session() -> AsyncGenerator[AsyncSession, None]:
    """Pooled session for a FastAPI request. Use this in every HTTP route.

    Same contract as `make_task_session` (caller commits explicitly; an exception
    rolls back on close), so it is a drop-in swap — only the connection lifetime
    differs.
    """
    async with _app_session_factory() as session:
        yield session


@asynccontextmanager
async def get_api_read_session() -> AsyncGenerator[AsyncSession, None]:
    """Pooled session for a READ-ONLY request: one round trip per statement, no more.

    A normal session sends BEGIN, then each statement, then COMMIT/ROLLBACK — two extra
    round trips (~256ms at the VPS's 128ms RTT) around every request that only reads.
    This session runs in AUTOCOMMIT: no BEGIN, nothing to end. Measured one-query
    request: 387ms on `get_api_session`, 129ms here.

    ONLY for routes that never write. Every statement commits immediately and there is
    no rollback, so a write through this session cannot be undone, and several reads
    no longer share one snapshot. A route that writes anything — even an audit row —
    uses `get_api_session`.
    """
    async with _app_session_factory() as session:
        # Must be the first thing on the session: it fixes the connection's
        # isolation level before SQLAlchemy begins a transaction on it.
        await session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        yield session


# Historical name kept so nothing that already imported it breaks.
get_session = get_api_session


async def dispose_api_engine() -> None:
    """Close the API pool. Called from the FastAPI shutdown hook so a redeploy
    hands connections back to the pooler instead of leaving them to time out."""
    await _app_engine.dispose()


@asynccontextmanager
async def make_task_session() -> AsyncGenerator[AsyncSession, None]:
    """Context manager yielding a NullPool session for use inside a Celery task.

    Creates a fresh engine per invocation and disposes it on exit (C-1 fix).
    Celery workers run in their own event loops; NullPool ensures no connection
    is shared across event loop boundaries. Requires --pool=prefork/solo/threads.

    NOT for request paths — see the module docstring.
    """
    settings = get_settings()
    engine = create_async_engine(
        settings.DATABASE_URL, poolclass=NullPool, connect_args={"ssl": _SSL_CONTEXT}
    )
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()
