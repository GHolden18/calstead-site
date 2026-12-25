-- Outreach: logos, a checklist on every card, better filters, and a client side.
-- A company is a prospect until its stage is 'won'; from then on its card is on the Clients side.
alter table public.crm_companies
  add itar text not null default 'unclear' check (itar in ('clear','unclear','likely')),   -- defense or ITAR work, from their own site
  add slug text unique,                                -- a readable id, used to match scripts and file names
  add script jsonb,                                    -- the video script: {part, part_url, sections: [...], facts: [...]}
  add logo text check (logo ~ '^https://'),            -- from their own website; the page falls back to their site icon, then initials
  add makes text,                                      -- what kind of shop, for the filter: Sheet metal, Machining...
  add demo_part text,                                  -- a part they'd really make, for their custom video
  add batch text,                                      -- the outreach round: First 10, Next 50
  add checks jsonb not null default '{}' check (jsonb_typeof(checks) = 'object'),   -- checklist key -> the day it was ticked
  add plan text,                                       -- the rest is for clients
  add client_since date,
  add agents int check (agents >= 0),
  add billing text check (billing in ('Free month','Paying','Late','Paused')),
  add client_next text,
  add portal_client uuid references public.clients on delete set null;

-- The checklist itself: [{k, t, auto}]. auto = ticked by logging, never by hand.
alter table public.crm_settings add shared_script jsonb;     -- script sections recorded once and used in every video
alter table public.crm_settings add checklist jsonb not null default '[
  {"k":"research","t":"Researched, with a real contact"},
  {"k":"part","t":"Demo part picked"},
  {"k":"script","t":"Script ready","auto":true},
  {"k":"recorded","t":"Voice recorded"},
  {"k":"video","t":"Custom video made"},
  {"k":"draft","t":"Email drafted"},
  {"k":"approved","t":"Gabe approved it"},
  {"k":"sent","t":"First email sent","auto":true},
  {"k":"f1","t":"Day 3 follow-up","auto":true},
  {"k":"f2","t":"Day 7 follow-up","auto":true},
  {"k":"f3","t":"Day 14 follow-up","auto":true},
  {"k":"reply","t":"They replied","auto":true},
  {"k":"call","t":"Call booked"},
  {"k":"demo","t":"Demo done"},
  {"k":"trial","t":"Free month started"},
  {"k":"paid","t":"First payment"}]';

create function private.crm_tick(p_company uuid, p_key text, p_day date) returns void language sql set search_path = '' as $$
  update public.crm_companies set checks = jsonb_build_object(p_key, p_day) || checks where id = p_company and not checks ? p_key;
$$;
create function private.crm_log_ticks() returns trigger language plpgsql set search_path = '' as $$
begin
  if new.kind = 'email' then perform private.crm_tick(new.company_id, case when new.draft then 'draft' else 'sent' end, private.ct_day(new.at));
  elsif new.kind = 'reply' then perform private.crm_tick(new.company_id, 'reply', private.ct_day(new.at));
  elsif new.kind in ('call','meeting') and not new.draft then perform private.crm_tick(new.company_id, 'call', private.ct_day(new.at));
  end if;
  return new;
end $$;
create trigger crm_log_ticks after insert on public.crm_activity for each row execute function private.crm_log_ticks();
create function private.crm_followup_ticks() returns trigger language plpgsql set search_path = '' as $$
begin
  perform private.crm_tick(new.company_id, 'f' || new.step, private.ct_day(now()));
  return new;
end $$;
create trigger crm_followup_ticks after update of status on public.crm_followups for each row
  when (new.status = 'done' and old.status <> 'done' and new.step > 0) execute function private.crm_followup_ticks();

create or replace function private.crm_company_changed() returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  if new.do_not_contact and not old.do_not_contact then new.stage := 'lost'; end if;
  if old.stage is distinct from new.stage then
    if new.stage in ('won','lost') then
      update public.crm_followups set status = 'skipped', closed_at = now() where company_id = new.id and status = 'open';
    end if;
    if new.stage = 'won' then new.client_since := coalesce(new.client_since, private.ct_day(now())); end if;
    if new.stage = 'trial' then new.checks := jsonb_build_object('trial', private.ct_day(now())) || new.checks; end if;
  end if;
  if new.script is not null and old.script is null then new.checks := jsonb_build_object('script', private.ct_day(now())) || new.checks; end if;
  return new;
end $$;

-- Files on a card: recordings, videos, decks. The files themselves sit in a private bucket. No company = shared by every video.
create table public.crm_files (
  id uuid primary key default gen_random_uuid(),
  company_id uuid references public.crm_companies on delete cascade,
  kind text not null check (kind in ('recording','video','draft','deck','other')),
  section text,                                        -- which script section a recording is for
  name text not null check (length(name) between 1 and 200),
  path text unique, link text check (link ~ '^https?://'),
  size bigint,
  created_at timestamptz not null default now(),
  check (num_nonnulls(path, link) = 1)
);
create index on public.crm_files (company_id, created_at desc);
alter table public.crm_files enable row level security;
revoke all on public.crm_files from public, anon, authenticated;
grant select, insert, update, delete on public.crm_files to authenticated;
create policy "Calstead admins only" on public.crm_files for all to authenticated using ((select private.is_admin())) with check ((select private.is_admin()));

insert into storage.buckets (id, name, public, file_size_limit) values ('outreach', 'outreach', false, 52428800);
create policy "Calstead admins only, outreach files" on storage.objects for all to authenticated
  using (bucket_id = 'outreach' and (select private.is_admin())) with check (bucket_id = 'outreach' and (select private.is_admin()));

create function private.crm_file_ticks() returns trigger language plpgsql set search_path = '' as $$
declare c public.crm_companies;
begin
  if new.company_id is null then return new; end if;
  if new.kind = 'video' then perform private.crm_tick(new.company_id, 'video', private.ct_day(now()));
  elsif new.kind = 'recording' then      -- recorded once every line that is only for this company has a recording
    select * into c from public.crm_companies where id = new.company_id;
    if c.script is not null and not exists (
      select 1 from jsonb_array_elements(c.script->'sections') s where s->>'record' = 'company'
        and not exists (select 1 from public.crm_files f where f.company_id = c.id and f.kind = 'recording' and f.section = s->>'key'))
    then perform private.crm_tick(c.id, 'recorded', private.ct_day(now())); end if;
  end if;
  return new;
end $$;
create trigger crm_file_ticks after insert on public.crm_files for each row execute function private.crm_file_ticks();

drop view public.crm_board;
create view public.crm_board with (security_invoker = true) as
select c.*, p.id contact_id, p.name contact_name, p.email contact_email,
  coalesce(private.crm_opted_out(p.email), false) opted_out,
  f.id followup_id, f.due next_due, f.step next_step, f.label next_label,
  a.at last_at, a.kind last_kind,
  (select count(*) from public.crm_activity x where x.company_id = c.id and x.kind = 'email' and not x.draft)::int emails_sent,
  (select count(*) from public.crm_activity x where x.company_id = c.id and x.kind = 'video' and not x.draft)::int videos_sent,
  (select count(*) from public.crm_activity x where x.company_id = c.id and x.draft)::int drafts
from public.crm_companies c
left join lateral (select * from public.crm_contacts where company_id = c.id order by (email is null), created_at, id limit 1) p on true
left join lateral (select * from public.crm_followups where company_id = c.id and status = 'open' order by due, step limit 1) f on true
left join lateral (select * from public.crm_activity where company_id = c.id and not draft order by at desc limit 1) a on true;
revoke all on public.crm_board from public, anon, authenticated;
grant select on public.crm_board to authenticated;

create or replace function public.crm_add_from_market(p_id int) returns uuid language plpgsql set search_path = '' as $$
declare m public.crm_market; r uuid;
begin
  select * into m from public.crm_market where id = p_id;
  if m.id is null then raise exception 'No such company.'; end if;
  insert into public.crm_companies (name, website, phone, city, state, industry, staff, pitch, makes, source, market_id, itar, watch_out)
    values (m.name, m.website, m.phone, m.city, m.state, m.industry, m.staff,
      case when m.naics = '332312' then 'Steel bid reader' when m.fit then 'Drawing reader' end,
      case when m.naics = '332322' then 'Sheet metal' when m.naics = '332312' then 'Structural steel' when m.naics = '332313' then 'Heavy fabrication'
        when m.naics like '3327%' then 'Machining' when m.naics like '33211%' then 'Stamping' when m.naics like '3324%' then 'Tanks and process equipment' end,
      'US manufacturer database', m.id, case when m.defense then 'likely' else 'unclear' end, case when m.defense then 'May do defense work. Never pitch for ITAR drawings.' end)
    on conflict (market_id) do update set market_id = excluded.market_id returning id into r;
  return r;
end $$;

revoke execute on function private.crm_tick(uuid, text, date), private.crm_log_ticks(), private.crm_followup_ticks(), private.crm_file_ticks() from public, anon, authenticated;
grant execute on function private.crm_tick(uuid, text, date) to authenticated;
