"""0061 against a real migrated DB (pgtest.sh): replies are matched, kept and notified."""
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.api import authz, inbox
from src.repositories import enrollment_repo, inbox_repo, message_repo
from src.tasks import ai, whatsapp

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs TEST_DATABASE_URL (run via pgtest.sh)")


@pytest.fixture
def db(monkeypatch):
    """run(fn): fn gets a session factory; Celery sends are captured, never made."""
    sent = []
    for task in (ai.draft_followup, whatsapp.send_intent_alert, whatsapp.send_lead_message):
        monkeypatch.setattr(task, "delay", lambda *a, _n=task.name, **k: sent.append((_n, a)))

    def run(fn):
        async def wrapper():
            engine = create_async_engine(
                DB_URL.replace("postgresql://", "postgresql+asyncpg://"), connect_args={"ssl": False})
            factory = async_sessionmaker(engine, expire_on_commit=False)

            @asynccontextmanager
            async def session():
                async with factory() as s:
                    yield s

            for mod, name in ((ai, "make_task_session"), (inbox, "get_api_session"),
                              (inbox, "get_api_read_session")):
                monkeypatch.setattr(mod, name, session)
            try:
                return await fn(session)
            finally:
                await engine.dispose()
        return asyncio.run(wrapper())
    run.sent = sent
    return run


def _number() -> str:
    return "9" + str(uuid4().int)[:9]


async def _one(s, sql, **p):
    return (await s.execute(text(sql), p)).scalar_one_or_none()


async def _staff(s, role):
    return str(await _one(s, "insert into salespersons (name, whatsapp, role)"
                             " values ('S', :w, :r) returning id", w="+91" + _number(), r=role))


async def _customer(s, wa):
    _, cid = await enrollment_repo.enroll_customer(
        s, name="C", phone=None, wa_id=wa, primary_interest=None, face_tracking=False,
        personal_data=True, whatsapp_marketing=True)
    return str(cid)


async def _inbound(num, body="hello", wamid=None, **kw):
    return await ai._handle_inbound(
        "91" + num, body, wamid or f"wamid.{uuid4()}", datetime.now(timezone.utc).isoformat(), **kw)


def test_normalize_wa_id(db):
    async def go(session):
        async with session() as s:
            for raw, want in [("9426529230", "919426529230"), ("09426529230", "919426529230"),
                              ("91 94265 29230", "919426529230"), ("+919426529230", "919426529230"),
                              ("00919426529230", "919426529230"), ("14155550100", "14155550100"),
                              ("", None), (None, None)]:
                assert await _one(s, "select normalize_wa_id(cast(:r as text))", r=raw) == want, raw
    db(go)


@pytest.mark.parametrize("spelling", ["{n}", "0{n}", "91{n}", "+91 {n}"])
def test_a_reply_reaches_the_customer_however_the_number_was_saved(db, spelling):
    async def go(session):
        num = _number()
        async with session() as s:
            cid = await _customer(s, spelling.format(n=num))
            await s.commit()
        assert (await _inbound(num))["status"].startswith("logged")
        async with session() as s:
            assert await _one(s, "select wa_id from customers where id = :c", c=cid) == "91" + num
            assert await _one(s, "select count(*) from messages where customer_id = :c"
                                 " and direction = 'inbound'", c=cid) == 1
            assert await _one(s, "select count(*) from wa_threads where customer_id = :c", c=cid) == 1
    db(go)


def test_re_registering_in_another_spelling_does_not_duplicate(db):
    async def go(session):
        num = _number()
        async with session() as s:
            assert await _customer(s, num) == await _customer(s, "91" + num)
    db(go)


def test_unknown_sender_becomes_one_lead_even_for_a_burst(db):
    async def go(session):
        num = _number()
        results = await asyncio.gather(
            *[_inbound(num, f"line {i}", profile_name="Hemant", ad_detail="Ad: Sofas") for i in range(4)])
        assert len({r["lead_id"] for r in results}) == 1
        async with session() as s:
            row = (await s.execute(text(
                "select name, source, source_detail, status from leads where phone = :p"),
                {"p": "+91" + num})).one()
            assert tuple(row) == ("Hemant", "whatsapp", "Ad: Sofas", "new")
            assert await _one(s, "select count(*) from lead_messages where lead_id = :l",
                              l=results[0]["lead_id"]) == 4
    db(go)


def test_redelivery_is_stored_once_and_staff_are_not_leads(db):
    async def go(session):
        num = _number()
        await _inbound(num, wamid="wamid.same" + num)
        assert (await _inbound(num, wamid="wamid.same" + num))["status"] == "duplicate"
        async with session() as s:
            sid = await _staff(s, "salesperson")
            wa = await _one(s, "select whatsapp from salespersons where id = :i", i=sid)
            await s.commit()
        assert (await _inbound(wa[-10:]))["reason"] == "staff_number"
    db(go)


def test_media_is_kept_but_triggers_no_draft(db):
    async def go(session):
        num = _number()
        async with session() as s:
            await _customer(s, num)
            await s.commit()
        await _inbound(num, "[Photo]", has_text=False)
        assert db.sent == []
    db(go)


def _scope(role, me):
    return {"me": me, "scope": inbox._scope(authz.Caller(me, role))}


def test_who_is_notified_and_clearing_is_personal(db):
    async def go(session):
        num = _number()
        async with session() as s:
            ids = {r: await _staff(s, r) for r in
                   ("salesperson", "owner", "admin", "front_desk", "telecaller", "accounts")}
            other = await _staff(s, "salesperson")
            cid = await _customer(s, num)
            await s.execute(text("insert into customer_assignments (customer_id, salesperson_id, role, active)"
                                 " values (:c, :s, 'primary', true)"), {"c": cid, "s": ids["salesperson"]})
            await s.commit()
        await _inbound(num)
        lead = (await _inbound(_number()))["lead_id"]
        async with session() as s:
            async def sees(role, me):
                rows = await inbox_repo.list_notifications(s, **_scope(role, me))
                keys = {str(r["customer_id"] or r["lead_id"]) for r in rows}
                return cid in keys, lead in keys
            assert await sees("salesperson", ids["salesperson"]) == (True, False)
            assert await sees("salesperson", other) == (False, False)
            assert await sees("owner", ids["owner"]) == (True, True)
            assert await sees("admin", ids["admin"]) == (True, True)
            assert await sees("front_desk", ids["front_desk"]) == (False, True)
            assert await sees("telecaller", ids["telecaller"]) == (False, True)
            assert await sees("accounts", ids["accounts"]) == (False, False)

            await inbox_repo.clear_all(s, **_scope("owner", ids["owner"]))
            assert await sees("owner", ids["owner"]) == (False, False)
            assert await sees("salesperson", ids["salesperson"]) == (True, False)
            await s.commit()
        await _inbound(num, "again")
        async with session() as s:
            rows = await inbox_repo.list_notifications(s, **_scope("owner", ids["owner"]))
            assert [r["preview"] for r in rows if str(r["customer_id"]) == cid] == ["again"]
    db(go)


def test_failure_reason_is_saved_on_customer_and_lead_messages(db):
    async def go(session):
        lead = (await _inbound(_number()))["lead_id"]
        async with session() as s:
            cid = await _customer(s, _number())
            await message_repo.create_message(s, customer_id=cid, direction="outbound", content="x",
                                              sender_type="system", status="sent", wamid=f"w1{cid}")
            await inbox_repo.add_lead_message(s, lead_id=lead, direction="outbound", content="x",
                                              status="sent", wamid=f"w2{cid}")
            for table, w in (("messages", f"w1{cid}"), ("lead_messages", f"w2{cid}")):
                assert await message_repo.update_status_by_wamid(
                    s, w, "failed", error_code=131049, error_detail="why")
                row = (await s.execute(text(
                    f"select status, error_code, error_detail from {table} where wamid = :w"), {"w": w})).one()
                assert tuple(row) == ("failed", 131049, "why")
    db(go)


def test_convert_moves_the_chat(db):
    async def go(session):
        num = _number()
        lead = (await _inbound(num, "price?"))["lead_id"]
        async with session() as s:
            cid = await _customer(s, num)
            owner = await _staff(s, "owner")
            reply = await inbox_repo.add_lead_message(
                s, lead_id=lead, direction="outbound", content="hi", status="pending")
            await inbox_repo.move_thread_to_customer(s, lead, cid)
            rows = await inbox_repo.list_notifications(s, **_scope("owner", owner))
            assert [r["preview"] for r in rows if str(r["customer_id"]) == cid] == ["price?"], "still unread"
            # a reply that was mid-send still records its outcome
            assert await inbox_repo.is_unsent(s, reply)
            await inbox_repo.set_lead_message_result(s, reply, status="sent", wamid=f"w3{cid}")
            assert not await inbox_repo.is_unsent(s, reply)
            await s.execute(text("delete from messages where id = :i"), {"i": str(reply)})
            assert await _one(s, "select content from messages where customer_id = :c", c=cid) == "price?"
            assert await _one(s, "select last_inbound_at is not null from customers where id = :c", c=cid)
            assert await _one(s, "select count(*) from lead_messages where lead_id = :l", l=lead) == 0
    db(go)


def test_lead_reply_window_and_access(db, monkeypatch):
    async def go(session):
        lead = (await _inbound(_number()))["lead_id"]
        async with session() as s:
            ids = {r: await _staff(s, r) for r in ("front_desk", "salesperson")}
            await s.commit()

        def as_role(role):
            async def resolve(_s, _uid):
                return authz.Caller(ids[role], role)
            monkeypatch.setattr(authz, "resolve_caller", resolve)

        as_role("salesperson")
        with pytest.raises(HTTPException) as exc:
            await inbox.lead_messages(lead, auth_uid="u")
        assert exc.value.status_code == 403

        as_role("front_desk")
        req = inbox.LeadReply(content=" Sure ")
        assert (await inbox.reply_to_lead(lead, req, auth_uid="u"))["status"] == "pending"
        out = await inbox.lead_messages(lead, auth_uid="u")
        assert out["can_reply"] and [m["content"] for m in out["messages"]] == ["hello", "Sure"]
        name, args = db.sent[-1]
        assert name.endswith("send_lead_message") and args[0].startswith("91")

        async with session() as s:
            await s.execute(text("update lead_messages set created_at = :t where lead_id = :l"),
                            {"t": datetime.now(timezone.utc) - timedelta(hours=25), "l": lead})
            await s.commit()
        with pytest.raises(HTTPException) as exc:
            await inbox.reply_to_lead(lead, req, auth_uid="u")
        assert exc.value.status_code == 409
    db(go)


def test_phone_matches_only_a_customer_with_no_whatsapp_number(db):
    async def go(session):
        relative, own, bare = _number(), _number(), _number()
        async with session() as s:
            has_wa = await _customer(s, own)
            no_wa = await _customer(s, None)
            for cid, phone in ((has_wa, relative), (no_wa, bare)):
                await s.execute(text("update customers set phone = :p where id = :c"), {"p": phone, "c": cid})
            await s.commit()
        assert (await _inbound(relative))["status"] == "lead_created"
        assert (await _inbound(bare))["status"].startswith("logged")
        async with session() as s:
            assert await _one(s, "select wa_id from customers where id = :c", c=no_wa) == "91" + bare
    db(go)


def test_foreign_senders_keep_their_own_country_code(db):
    async def go(session):
        num = "65" + _number()[:8]
        now = datetime.now(timezone.utc).isoformat()
        first = await ai._handle_inbound(num, "hi", f"wamid.{uuid4()}", now)
        again = await ai._handle_inbound(num, "hi", f"wamid.{uuid4()}", now)
        assert first["lead_id"] == again["lead_id"]
        async with session() as s:
            assert (await inbox_repo.lead_last_inbound(s, first["lead_id"]))[1] == num
    db(go)
