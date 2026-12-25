-- Topaz CRM — 0061 · WhatsApp replies are never dropped
--
-- (0060 is reserved for the pending 0054 — see CLAUDE.md.)
--
--  1. customers.wa_id is stored in ONE format. Meta sends senders as 919426529230; ~95%
--     of rows held 9426529230 / 09426529230 / "91 94265 29230", so the exact-match lookup
--     discarded the reply. normalize_wa_id() + a trigger make every write path agree.
--  2. messages.error_code / error_detail — Meta's reason for a failed send.
--  3. lead_messages — the WhatsApp thread of a sender who is not a customer yet.
--  4. wa_threads / wa_thread_reads — the bell: one row per conversation, and each staff
--     member clears it for THEMSELVES (an owner's "Clear all" must not hide a reply from
--     the salesperson it is for).
--
-- 3 and 4 are API-only: RLS on, no policies, no browser grants.
-- ════════════════════════════════════════════════════════════════════════════

-- Digits only; an Indian mobile in any common spelling becomes 91XXXXXXXXXX. Anything
-- else keeps its digits — guessing a country code would message a stranger.
create or replace function normalize_wa_id(raw text)
returns text language sql immutable parallel safe set search_path = public as $$
    select case
        when d ~ '^[6-9][0-9]{9}$'         then '91' || d
        when d ~ '^0[6-9][0-9]{9}$'        then '91' || right(d, 10)
        when d ~ '^(0|00)91[6-9][0-9]{9}$' then right(d, 12)
        else nullif(d, '')
    end
    from (select regexp_replace(coalesce(raw, ''), '[^0-9]', '', 'g') as d) x;
$$;

create or replace function customers_normalize_wa_id()
returns trigger language plpgsql set search_path = public as $$
begin
    new.wa_id := normalize_wa_id(new.wa_id);
    return new;
end;
$$;

-- Backfill before the trigger exists. Where two customers share a number, only the best
-- row (claimed first, then newest) takes the canonical form; the other keeps its old
-- spelling for a person to review — merging customers is not a migration's call.
alter table customers disable trigger customers_set_updated_at;
with ranked as (
    select id, normalize_wa_id(wa_id) as canonical,
           row_number() over (
               partition by normalize_wa_id(wa_id)
               order by (wa_id = normalize_wa_id(wa_id)) desc,
                        customer_has_active_primary(id) desc, created_at desc
           ) as rn
    from customers where wa_id is not null
)
update customers c set wa_id = r.canonical
  from ranked r
 where r.id = c.id and r.rn = 1 and c.wa_id is distinct from r.canonical;
alter table customers enable trigger customers_set_updated_at;

drop trigger if exists customers_normalize_wa_id on customers;
create trigger customers_normalize_wa_id
    before insert or update of wa_id on customers
    for each row execute function customers_normalize_wa_id();

create index if not exists customers_wa_id_normalized_idx on customers (normalize_wa_id(wa_id));
create index if not exists customers_phone_normalized_idx on customers (normalize_wa_id(phone));

alter table messages
    add column if not exists error_code integer,
    add column if not exists error_detail text;
comment on column messages.error_code is 'Meta error code for a failed send (0061).';

create table if not exists lead_messages (
    id                    uuid primary key default gen_random_uuid(),
    lead_id               uuid not null references leads(id) on delete cascade,
    direction             text not null check (direction in ('inbound', 'outbound')),
    content               text not null,
    wamid                 text unique,
    -- Inbound: exactly who wrote, as Meta sent it. Replies go here, never to whatever
    -- was typed in leads.phone.
    sender_wa_id          text,
    status                text not null default 'pending'
                              check (status in ('pending', 'sent', 'delivered', 'read', 'failed')),
    error_code            integer,
    error_detail          text,
    sender_salesperson_id uuid references salespersons(id) on delete set null,
    created_at            timestamptz not null default now()
);
create index if not exists lead_messages_lead_idx on lead_messages (lead_id, created_at);

create table if not exists wa_threads (
    id          uuid primary key default gen_random_uuid(),
    customer_id uuid unique references customers(id) on delete cascade,
    lead_id     uuid unique references leads(id) on delete cascade,
    preview     text not null,
    last_at     timestamptz not null default now(),
    check (num_nonnulls(customer_id, lead_id) = 1)
);
create index if not exists wa_threads_last_idx on wa_threads (last_at desc);

create table if not exists wa_thread_reads (
    thread_id      uuid not null references wa_threads(id) on delete cascade,
    salesperson_id uuid not null references salespersons(id) on delete cascade,
    cleared_at     timestamptz not null default now(),
    primary key (thread_id, salesperson_id)
);

alter table lead_messages   enable row level security;
alter table wa_threads      enable row level security;
alter table wa_thread_reads enable row level security;
revoke all on lead_messages, wa_threads, wa_thread_reads from anon, authenticated;
