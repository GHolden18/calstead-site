-- Outreach: Calstead's own list of companies to win as clients. Admin only.
-- Companies, the people there, everything sent or received, and follow-up reminders.
-- The company data itself never goes in this repo: it's public, the database isn't.
-- Nothing here sends email. It records what Gabe sent and says who is due next.

create table public.crm_market (                    -- US manufacturers with 20 to 250 staff, a list to search
  id int primary key,
  name text not null,
  city text, state text, zip text, address text,
  staff int, staff_year int,                         -- from 2020-21 loan records, so rough
  industry text, naics text,
  fit boolean not null default false,                -- a shop that quotes from drawings
  defense boolean not null default false,            -- maybe ITAR: never pitch
  retail boolean not null default false,
  website text, site_ok boolean not null default false,
  phone text, status text, category text, other_names text,
  score int not null default 0,                      -- 0 to 100, how good a target it looks on paper
  skip_reason text                                   -- set when a closer look ruled it out
);
create index on public.crm_market (score desc, id);

create table public.crm_companies (
  id uuid primary key default gen_random_uuid(),
  name text not null check (length(trim(name)) between 1 and 200),
  website text, phone text, city text, state text, industry text,
  staff int check (staff >= 0),
  pitch text,                                        -- what we'd sell them: Drawing reader, Steel bid reader...
  stage text not null default 'target' check (stage in ('target','contacted','replied','meeting','trial','won','lost')),
  priority int not null default 2 check (priority between 1 and 3),   -- 1 is best
  monthly int check (monthly >= 0),                  -- what they'd pay a month
  about text not null default '',                    -- who they are and why they fit
  watch_out text,                                    -- something to check before writing
  source text not null default 'Added by hand',
  market_id int unique references public.crm_market on delete set null,
  do_not_contact boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.crm_contacts (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.crm_companies on delete cascade,
  name text, title text,
  email text check (email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  phone text,
  note text,                                         -- where the address came from
  created_at timestamptz not null default now()
);
create index on public.crm_contacts (company_id);

create table public.crm_followups (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.crm_companies on delete cascade,
  due date not null,
  step int not null default 0 check (step between 0 and 3),   -- 1, 2, 3 = day 3, 7, 14; 0 = set by hand or a reply to answer
  label text not null default 'Follow up',
  status text not null default 'open' check (status in ('open','done','skipped')),
  closed_at timestamptz,
  created_at timestamptz not null default now()
);
create index on public.crm_followups (company_id);
create index on public.crm_followups (due) where status = 'open';

create table public.crm_activity (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references public.crm_companies on delete cascade,
  at timestamptz not null default now(),
  kind text not null check (kind in ('email','deck','video','call','meeting','reply','note')),
  draft boolean not null default false,              -- written but not sent
  subject text not null default '',
  body text not null default '',
  to_email text,
  link text check (link ~ '^https?://'),
  followup_id uuid references public.crm_followups on delete set null,  -- the reminder this answered
  created_at timestamptz not null default now()
);
create index on public.crm_activity (company_id, at desc);

create table public.crm_templates (                  -- wording for each email; {company}, {tool}, {tooldoes} and {proof} are filled in
  step int primary key check (step between 0 and 3),
  subject text not null,
  body text not null
);
create table public.crm_settings (
  id int primary key default 1 check (id = 1),
  pitches jsonb not null default '{}',               -- pitch name -> {tool, subject, does, proof}, the words that fill the templates
  footer text not null default ''                    -- name, mailing address and the "no thanks" line, required on sales email
);
insert into public.crm_settings default values;

-- ---------- rules ----------
create function private.weekday(d date) returns date language sql immutable set search_path = '' as $$
  select d + case extract(isodow from d)::int when 6 then 2 when 7 then 1 else 0 end;   -- weekends move to Monday
$$;
create function private.ct_day(t timestamptz) returns date language sql stable set search_path = '' as $$
  select (t at time zone 'America/Chicago')::date;
$$;

-- What happens when something is logged. The page and Claude both just insert a row.
create function private.crm_logged() returns trigger language plpgsql set search_path = '' as $$
declare d date := private.ct_day(new.at); f public.crm_followups; c public.crm_companies; late int;
begin
  if new.draft then return new; end if;
  select * into c from public.crm_companies where id = new.company_id for update;

  if new.kind = 'reply' then
    update public.crm_followups set status = 'skipped', closed_at = now() where company_id = c.id and status = 'open';
    if not c.do_not_contact then
      insert into public.crm_followups (company_id, due, label) values (c.id, private.weekday(greatest(d, private.ct_day(now()))), 'Answer their reply');
    end if;
    update public.crm_companies set stage = 'replied' where id = c.id and stage in ('target','contacted','lost') and not do_not_contact;

  elsif new.kind = 'meeting' then
    update public.crm_followups set status = 'skipped', closed_at = now() where company_id = c.id and status = 'open' and step > 0;
    update public.crm_companies set stage = 'meeting' where id = c.id and stage in ('target','contacted','replied');

  elsif new.kind in ('email','call') then
    -- It answers the reminder it names, or else the oldest one that is due by then.
    select * into f from public.crm_followups where company_id = c.id and status = 'open'
      and (id = new.followup_id or (new.followup_id is null and due <= d + 1)) order by due, step limit 1;
    if f.id is not null then
      update public.crm_followups set status = 'done', closed_at = now() where id = f.id;
      late := greatest(0, d - f.due);
      if f.step > 0 and late > 0 then     -- sent late: the next ones move too, so they don't pile up
        update public.crm_followups set due = private.weekday(due + late) where company_id = c.id and status = 'open' and step > f.step;
      end if;
    elsif new.kind = 'email' and not c.do_not_contact and c.stage in ('target','contacted')
      and not exists (select 1 from public.crm_followups where company_id = c.id and (status = 'open' or (step > 0 and created_at > now() - interval '30 days'))) then
      insert into public.crm_followups (company_id, due, step, label)
        select c.id, private.weekday(d + n), s, 'Follow-up ' || s || ' of 3'
        from (values (1, 3), (2, 7), (3, 14)) v (s, n);
    end if;
    if new.kind = 'email' then update public.crm_companies set stage = 'contacted' where id = c.id and stage = 'target'; end if;
  end if;
  return new;
end $$;
create trigger crm_logged after insert on public.crm_activity for each row execute function private.crm_logged();

create function private.crm_company_changed() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  if new.do_not_contact and not old.do_not_contact then new.stage := 'lost'; end if;
  if new.stage in ('won','lost') and old.stage is distinct from new.stage then
    update public.crm_followups set status = 'skipped', closed_at = now() where company_id = new.id and status = 'open';
  end if;
  return new;
end $$;
create trigger crm_company_changed before update on public.crm_companies for each row execute function private.crm_company_changed();

-- "No thanks" is one list for everything Calstead sends (InternSignal's mail reads it too).
create function private.crm_opted_out(em text) returns boolean language sql stable security definer set search_path = '' as $$
  select (private.is_admin() or session_user = 'postgres') and exists (select 1 from public.email_optouts where email = lower(em));
$$;
create function public.crm_no_thanks(p_company uuid) returns void language plpgsql security definer set search_path = '' as $$
begin
  if not (private.is_admin() or session_user = 'postgres') then raise exception 'Only Calstead can do that.'; end if;
  update public.crm_companies set do_not_contact = true where id = p_company;
  if not found then raise exception 'No such company.'; end if;
  insert into public.email_optouts (email, note)
    select distinct lower(e), 'Calstead outreach' from (
      select email e from public.crm_contacts where company_id = p_company
      union select to_email from public.crm_activity where company_id = p_company and not draft) x
    where e is not null on conflict do nothing;
end $$;

-- One row per card: the company, who to write to, what's next and what was sent.
create view public.crm_board with (security_invoker = true) as
select c.*, p.id contact_id, p.name contact_name, p.email contact_email,
  coalesce(private.crm_opted_out(p.email), false) opted_out,
  f.id followup_id, f.due next_due, f.step next_step, f.label next_label,
  a.at last_at, a.kind last_kind,
  (select count(*) from public.crm_activity x where x.company_id = c.id and x.kind = 'email' and not x.draft)::int emails_sent,
  (select count(*) from public.crm_activity x where x.company_id = c.id and x.draft)::int drafts
from public.crm_companies c
left join lateral (select * from public.crm_contacts where company_id = c.id order by (email is null), created_at, id limit 1) p on true
left join lateral (select * from public.crm_followups where company_id = c.id and status = 'open' order by due, step limit 1) f on true
left join lateral (select * from public.crm_activity where company_id = c.id and not draft order by at desc limit 1) a on true;

-- Search the 54,644 companies, best targets first.
create function public.crm_find(q text default '', p_state text default null, p_kind text default null,
  p_min int default 20, p_max int default 250, p_all boolean default false, p_skip int default 0)
returns table (id int, name text, city text, state text, staff int, staff_year int, industry text, website text, site_ok boolean, phone text,
  defense boolean, status text, score int, skip_reason text, company_id uuid, total bigint)
language sql stable set search_path = '' as $$
  select m.id, m.name, m.city, m.state, m.staff, m.staff_year, m.industry, m.website, m.site_ok, m.phone, m.defense, m.status, m.score, m.skip_reason,
    c.id, count(*) over ()
  from public.crm_market m left join public.crm_companies c on c.market_id = m.id
  where (coalesce(trim(q), '') = '' or position(lower(trim(q)) in lower(concat_ws(' ', m.name, m.other_names, m.city, m.industry, m.website))) > 0)
    and (p_state is null or m.state = p_state)
    and (p_kind is null or m.naics like any (string_to_array(p_kind, ',')))
    and m.staff between p_min and p_max
    and (p_all or (not m.defense and m.skip_reason is null and m.status not in ('Listed as closed', 'Loan charged off')))
  order by m.score desc, m.id offset greatest(p_skip, 0) limit 50;
$$;

create function public.crm_add_from_market(p_id int) returns uuid language plpgsql set search_path = '' as $$
declare m public.crm_market; r uuid;
begin
  select * into m from public.crm_market where id = p_id;
  if m.id is null then raise exception 'No such company.'; end if;
  insert into public.crm_companies (name, website, phone, city, state, industry, staff, pitch, source, market_id, watch_out)
    values (m.name, m.website, m.phone, m.city, m.state, m.industry, m.staff,
      case when m.naics = '332312' then 'Steel bid reader' when m.fit then 'Drawing reader' end,
      'US manufacturer database', m.id, case when m.defense then 'May do defense work. Never pitch for ITAR drawings.' end)
    on conflict (market_id) do update set market_id = excluded.market_id returning id into r;
  return r;
end $$;

-- ---------- who can see it: Calstead admins only ----------
do $$ declare t text; begin
  foreach t in array array['crm_market','crm_companies','crm_contacts','crm_followups','crm_activity','crm_templates','crm_settings'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from public, anon, authenticated', t);
    execute format('grant select, insert, update, delete on public.%I to authenticated', t);
    execute format('create policy "Calstead admins only" on public.%I for all to authenticated using ((select private.is_admin())) with check ((select private.is_admin()))', t);
  end loop;
end $$;
revoke all on public.crm_board from public, anon, authenticated;
grant select on public.crm_board to authenticated;
revoke execute on function private.weekday(date), private.ct_day(timestamptz), private.crm_logged(), private.crm_company_changed(), private.crm_opted_out(text),
  public.crm_no_thanks(uuid), public.crm_find(text, text, text, int, int, boolean, int), public.crm_add_from_market(int) from public, anon, authenticated;
grant execute on function private.weekday(date), private.ct_day(timestamptz), private.crm_opted_out(text),
  public.crm_no_thanks(uuid), public.crm_find(text, text, text, int, int, boolean, int), public.crm_add_from_market(int) to authenticated;
