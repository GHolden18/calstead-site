-- Calstead client portal: schema, privacy rules and the agent counts endpoint.
-- Rule: Calstead never holds client data. Agents report counts only (numbers and
-- catch types from a fixed list per agent), never names, files, emails or free text.

create extension if not exists pgcrypto with schema extensions;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

-- Businesses Calstead works for.
create table public.clients (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  hourly_value numeric not null default 50,        -- used for "est. labor value"
  stripe_customer_id text unique,                  -- cus_..., set by Gabe once Stripe exists
  created_at timestamptz not null default now()
);

-- People at a client who may sign in. Added by email; linked to their login on first sign-in.
create table public.members (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  email text not null check (email = lower(email)),
  name text,
  title text,
  can_pay boolean not null default false,
  user_id uuid references auth.users on delete set null,
  created_at timestamptz not null default now(),
  unique (client_id, email)
);
create index on public.members (user_id);

-- Calstead staff (Gabe). Matched by login email.
create table public.admins (
  email text primary key check (email = lower(email))
);

create table public.agents (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  name text not null,                              -- "The quote prepper"
  job text not null default '',                    -- one sentence
  runs_on text not null default 'Runs on your own cloud computer',
  status text not null default 'training' check (status in ('working','training','paused')),
  unit text not null default 'tasks',              -- what "done" counts: quotes, emails...
  minutes_per_task numeric not null default 5,     -- agreed at kickoff; hours saved = done x this
  catch_types text[] not null default '{}',        -- the only labels allowed in caught_by_type
  started_on date not null default current_date,
  sort int not null default 0,
  created_at timestamptz not null default now()
);
create index on public.agents (client_id);

-- One row per agent per day. Counts only.
create table public.daily_summaries (
  agent_id uuid not null references public.agents on delete cascade,
  client_id uuid not null references public.clients on delete cascade,
  day date not null,
  done int not null default 0 check (done >= 0),
  caught int not null default 0 check (caught >= 0),
  caught_by_type jsonb not null default '{}',
  uptime_pct numeric check (uptime_pct between 0 and 100),
  source text not null default 'agent' check (source in ('agent','manual')),
  updated_at timestamptz not null default now(),
  primary key (agent_id, day)
);
create index on public.daily_summaries (client_id, day);

-- Gabe's own notes: what he tuned, when. Shown in Recent activity and reports.
create table public.agent_notes (
  id uuid primary key default gen_random_uuid(),
  agent_id uuid not null references public.agents on delete cascade,
  client_id uuid not null references public.clients on delete cascade,
  day date not null default current_date,
  note text not null,
  created_at timestamptz not null default now()
);
create index on public.agent_notes (client_id);

-- Monthly report: the numbers come from daily_summaries; this holds Gabe's summary line and notes.
create table public.reports (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  month date not null check (extract(day from month) = 1),
  headline text not null default '',
  notes text not null default '',
  published boolean not null default false,
  unique (client_id, month)
);

create table public.invoices (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  number text not null,
  period text not null default '',
  description text not null default 'Managed AI employees',
  amount_cents int not null check (amount_cents >= 0),
  status text not null default 'open' check (status in ('draft','open','paid','void','uncollectible')),
  due_date date,
  paid_at timestamptz,
  hosted_url text,                                  -- Stripe's pay page
  pdf_url text,
  stripe_invoice_id text unique,
  created_at timestamptz not null default now()
);
create index on public.invoices (client_id);

-- What the client pays vendors directly (Microsoft, Orgo, Anthropic). Display only.
create table public.vendor_costs (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  vendor text not null,
  amount text not null,
  billed_by text not null default '',
  sort int not null default 0
);

-- "Ask for a change" messages from clients.
create table public.change_requests (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients on delete cascade,
  agent_id uuid references public.agents on delete set null,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  body text not null check (length(body) between 1 and 4000),
  done boolean not null default false,
  created_at timestamptz not null default now()
);

-- Agent keys: only a hash is stored. Not reachable through the API.
create table private.agent_keys (
  agent_id uuid primary key references public.agents on delete cascade,
  key_hash text not null unique,
  created_at timestamptz not null default now()
);

-- Helpers ------------------------------------------------------------------

create or replace function private.is_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.admins a join auth.users u on lower(u.email) = a.email
    where u.id = (select auth.uid())
  );
$$;

create or replace function private.is_member(c uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.members m where m.client_id = c and m.user_id = (select auth.uid()));
$$;

create or replace function private.can_pay(c uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.members m where m.client_id = c and m.user_id = (select auth.uid()) and m.can_pay);
$$;

grant usage on schema private to authenticated;
grant execute on function private.is_admin(), private.is_member(uuid), private.can_pay(uuid) to authenticated;

-- Link a new login to the member rows that carry its email.
create or replace function private.link_member() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  update public.members set user_id = new.id
  where email = lower(new.email) and user_id is null;
  return new;
end $$;

create trigger link_member_on_signup
  after insert or update of email on auth.users
  for each row execute function private.link_member();

-- And when Gabe adds a member whose login already exists.
create or replace function private.link_existing_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  new.email := lower(trim(new.email));
  if new.user_id is null or (tg_op = 'UPDATE' and new.email <> old.email) then
    select u.id into new.user_id from auth.users u where lower(u.email) = new.email limit 1;
  end if;
  return new;
end $$;

create trigger link_existing_user before insert or update of email on public.members
  for each row execute function private.link_existing_user();

-- Keep client_id on child rows in step with their agent.
create or replace function private.agent_client() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  select a.client_id into new.client_id from public.agents a where a.id = new.agent_id;
  return new;
end $$;
create trigger summaries_client before insert or update on public.daily_summaries
  for each row execute function private.agent_client();
create trigger notes_client before insert or update on public.agent_notes
  for each row execute function private.agent_client();

-- Row-level security --------------------------------------------------------

alter table public.clients enable row level security;
alter table public.members enable row level security;
alter table public.admins enable row level security;
alter table public.agents enable row level security;
alter table public.daily_summaries enable row level security;
alter table public.agent_notes enable row level security;
alter table public.reports enable row level security;
alter table public.invoices enable row level security;
alter table public.vendor_costs enable row level security;
alter table public.change_requests enable row level security;

-- Members read their own client's rows; Gabe reads and writes everything.
create policy read_own on public.clients for select to authenticated
  using ((select private.is_member(id)) or (select private.is_admin()));
create policy admin_all on public.clients for all to authenticated
  using ((select private.is_admin())) with check ((select private.is_admin()));

create policy admin_read on public.admins for select to authenticated using ((select private.is_admin()));

do $$
declare t text;
begin
  foreach t in array array['members','agents','daily_summaries','agent_notes','invoices','vendor_costs'] loop
    execute format('create policy read_own on public.%I for select to authenticated using ((select private.is_member(client_id)) or (select private.is_admin()))', t);
    execute format('create policy admin_all on public.%I for all to authenticated using ((select private.is_admin())) with check ((select private.is_admin()))', t);
  end loop;
end $$;

-- Reports: clients see published ones only.
create policy read_own on public.reports for select to authenticated
  using (((select private.is_member(client_id)) and published) or (select private.is_admin()));
create policy admin_all on public.reports for all to authenticated
  using ((select private.is_admin())) with check ((select private.is_admin()));

-- Change requests: members send and read their client's; Gabe reads and closes them.
create policy read_own on public.change_requests for select to authenticated
  using ((select private.is_member(client_id)) or (select private.is_admin()));
create policy send_own on public.change_requests for insert to authenticated
  with check ((select private.is_member(client_id)) and user_id = (select auth.uid()));
create policy admin_all on public.change_requests for all to authenticated
  using ((select private.is_admin())) with check ((select private.is_admin()));

revoke all on all tables in schema public from anon;

-- Agent endpoint ------------------------------------------------------------

-- Gabe makes a key for an agent. Returns it once; only its hash is kept.
create or replace function public.new_agent_key(p_agent uuid) returns text
language plpgsql security definer set search_path = '' as $$
declare k text;
begin
  if not private.is_admin() then raise exception 'not allowed'; end if;
  k := 'cak_' || encode(extensions.gen_random_bytes(24), 'hex');
  insert into private.agent_keys (agent_id, key_hash)
    values (p_agent, encode(extensions.digest(k, 'sha256'), 'hex'))
    on conflict (agent_id) do update set key_hash = excluded.key_hash, created_at = now();
  return k;
end $$;
revoke execute on function public.new_agent_key(uuid) from public, anon;
grant execute on function public.new_agent_key(uuid) to authenticated;

-- An agent reports one day's counts. Called with the project's publishable key plus the agent key.
-- Accepts only numbers, and catch labels from the agent's own fixed list.
create or replace function public.report_counts(
  p_key text, p_day date, p_done int, p_caught int default 0,
  p_by_type jsonb default '{}', p_uptime numeric default null
) returns text
language plpgsql security definer set search_path = '' as $$
declare a public.agents; clean jsonb := '{}'; k text; v jsonb;
begin
  select ag.* into a from private.agent_keys ak join public.agents ag on ag.id = ak.agent_id
   where ak.key_hash = encode(extensions.digest(coalesce(p_key,''), 'sha256'), 'hex');
  if a.id is null then raise exception 'unknown agent key'; end if;
  if p_day is null or p_day > current_date + 1 or p_day < current_date - 62 then raise exception 'day out of range'; end if;
  if p_done is null or p_done < 0 or p_done > 1000000 or coalesce(p_caught,0) < 0 or p_caught > 1000000 then raise exception 'bad count'; end if;
  if jsonb_typeof(coalesce(p_by_type,'{}')) <> 'object' then raise exception 'p_by_type must be an object'; end if;
  for k, v in select * from jsonb_each(coalesce(p_by_type,'{}')) loop
    if not (k = any(a.catch_types)) then raise exception 'catch type % is not on this agent''s list', k; end if;
    if jsonb_typeof(v) <> 'number' or (v::text)::numeric < 0 then raise exception 'catch counts must be numbers'; end if;
    clean := clean || jsonb_build_object(k, (v::text)::int);
  end loop;
  insert into public.daily_summaries (agent_id, client_id, day, done, caught, caught_by_type, uptime_pct, source, updated_at)
    values (a.id, a.client_id, p_day, p_done, coalesce(p_caught,0), clean, p_uptime, 'agent', now())
    on conflict (agent_id, day) do update set done = excluded.done, caught = excluded.caught,
      caught_by_type = excluded.caught_by_type, uptime_pct = excluded.uptime_pct, source = 'agent', updated_at = now();
  return 'ok';
end $$;
revoke execute on function public.report_counts(text, date, int, int, jsonb, numeric) from public;
grant execute on function public.report_counts(text, date, int, int, jsonb, numeric) to anon, authenticated;

-- Table grants for the API roles (RLS still decides which rows).
grant select, insert, update, delete on all tables in schema public to authenticated;

-- Small checks the pages and functions ask.
create or replace function public.am_admin() returns boolean
language sql stable security definer set search_path = '' as $$ select private.is_admin(); $$;
create or replace function public.can_pay_for(p_client uuid) returns boolean
language sql stable security definer set search_path = '' as $$ select private.can_pay(p_client) or private.is_admin(); $$;
revoke execute on function public.am_admin(), public.can_pay_for(uuid) from public, anon;
grant execute on function public.am_admin(), public.can_pay_for(uuid) to authenticated;
grant usage on schema public to service_role;
grant all on all tables in schema public to service_role;
