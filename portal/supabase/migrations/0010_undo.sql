-- Undo for client records: every delete and edit keeps the old values for 90 days, and a client can't be deleted by accident.
-- Look:  select * from private.recent_deletes;          Put back: select private.undo(tx)  (tx from that list)
-- This is for mistakes. It lives in the same database, so it does not replace the nightly backup (portal/ops/README.md).

create table private.history (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  tx bigint not null default txid_current(),
  who text not null,
  tbl text not null,
  op text not null check (op in ('delete','update')),
  key jsonb not null,           -- the row's primary key
  old jsonb not null,           -- delete: the whole row. update: only the columns that changed, as they were.
  undone_at timestamptz
);
create index on private.history (tx);
create index on private.history (at);
alter table private.history enable row level security;
revoke all on private.history from public, anon, authenticated;

-- Trigger arguments: columns that change all day on their own (check-ins) and aren't worth keeping.
create function private.keep_old() returns trigger language plpgsql security definer set search_path = '' as $$
declare o jsonb := to_jsonb(old); d jsonb := o; k jsonb;
begin
  if tg_op = 'UPDATE' then
    select coalesce(jsonb_object_agg(e.key, e.value), '{}') into d from jsonb_each(o) e
      where e.value is distinct from (to_jsonb(new) -> e.key) and e.key <> all (coalesce(tg_argv, '{}'));
    if d = '{}' then return null; end if;
  end if;
  select jsonb_object_agg(a.attname, o -> a.attname::text) into k from pg_catalog.pg_index i
    join pg_catalog.pg_attribute a on a.attrelid = i.indrelid and a.attnum = any (i.indkey)
    where i.indrelid = tg_relid and i.indisprimary;
  insert into private.history (who, tbl, op, key, old)
    values (coalesce(auth.jwt() ->> 'email', session_user::text), tg_table_name, lower(tg_op), k, d);
  return null;
end $$;

create function private.no_truncate() returns trigger language plpgsql set search_path = '' as $$
begin raise exception 'Emptying % is blocked. Delete the rows you mean, so they can be put back.', tg_table_name; end $$;

do $$
declare t text;
begin
  foreach t in array array['clients','members','agent_notes','reports','invoices','vendor_costs','change_requests',
                           'crm_contacts','crm_followups','crm_activity','crm_files','crm_templates','crm_settings'] loop
    execute format('create trigger keep_old after update or delete on public.%I for each row execute function private.keep_old()', t);
  end loop;
  create trigger keep_old after update or delete on public.agents for each row execute function private.keep_old('last_seen_at','chat_url','waiting_count');
  create trigger keep_old after update or delete on public.crm_companies for each row execute function private.keep_old('updated_at');
  create trigger keep_old after delete on public.daily_summaries for each row execute function private.keep_old();   -- counts change all day
  foreach t in array array['clients','members','agents','daily_summaries','agent_notes','reports','invoices','vendor_costs','change_requests',
                           'crm_companies','crm_contacts','crm_followups','crm_activity','crm_files','crm_templates','crm_settings'] loop
    execute format('create trigger no_truncate before truncate on public.%I for each statement execute function private.no_truncate()', t);
  end loop;
end $$;

-- Deleting a client takes its people, AI employees, counts, reports and invoices with it, so it needs a deliberate second step.
create function private.guard_client() returns trigger language plpgsql set search_path = '' as $$
begin
  if coalesce(current_setting('calstead.delete_client', true), '') <> old.id::text and (
       exists (select 1 from public.agents where client_id = old.id) or exists (select 1 from public.members where client_id = old.id)
    or exists (select 1 from public.invoices where client_id = old.id) or exists (select 1 from public.reports where client_id = old.id)) then
    raise exception 'This client still has records, so it can''t be deleted here. Pause its AI employees and remove its people instead.'
      using hint = 'To really delete it, in one transaction: set local calstead.delete_client = ''<client id>''; then delete.';
  end if;
  return old;
end $$;
create trigger guard_client before delete on public.clients for each row execute function private.guard_client();

create view private.recent_deletes as
  select tx, min(at) as at, min(who) as who, string_agg(distinct tbl, ', ') as tables, count(*) as rows,
         (array_agg(coalesce(old ->> 'name', old ->> 'email', old ->> 'number', left(old ->> 'body', 60), key::text) order by id))[1:3] as some
  from private.history where op = 'delete' and undone_at is null group by tx order by min(at) desc;

-- Puts back everything one transaction deleted or changed. Rows that exist again are left alone.
-- Columns edited since then go back to the old value too, so look at private.history first.
create function private.undo(p_tx bigint) returns text language plpgsql set search_path = '' as $$
declare h private.history; t text; todo bigint[]; again bigint[]; back int := 0; edits int := 0; n int; cols text; cond text;
begin
  for t in select distinct tbl from private.history where tx = p_tx and undone_at is null loop
    execute format('alter table public.%I disable trigger user', t);     -- or a restored email would plan new follow-ups
  end loop;
  todo := array(select id from private.history where tx = p_tx and op = 'delete' and undone_at is null order by id);
  loop    -- a child waits for its parent, so go round until nothing more goes in
    again := '{}';
    for h in select * from private.history where id = any (todo) order by id loop
      begin
        execute format('insert into public.%I overriding system value select * from jsonb_populate_record(null::public.%I, $1) on conflict do nothing', h.tbl, h.tbl) using h.old;
        get diagnostics n = row_count; back := back + n;
        update private.history set undone_at = now() where id = h.id;
      exception when foreign_key_violation then again := again || h.id;
      end;
    end loop;
    exit when again = '{}' or cardinality(again) = cardinality(todo);
    todo := again;
  end loop;
  for h in select * from private.history where tx = p_tx and op = 'update' and undone_at is null order by id desc loop
    select string_agg(format('%I = r.%I', c, c), ', ') into cols from jsonb_object_keys(h.old) c;
    select string_agg(format('x.%I = k.%I', c, c), ' and ') into cond from jsonb_object_keys(h.key) c;
    execute format('update public.%I x set %s from jsonb_populate_record(null::public.%I, $1) r, jsonb_populate_record(null::public.%I, $2) k where %s', h.tbl, cols, h.tbl, h.tbl, cond) using h.old, h.key;
    get diagnostics n = row_count; edits := edits + n;
    update private.history set undone_at = now() where id = h.id;
  end loop;
  for t in select distinct tbl from private.history where tx = p_tx loop
    execute format('alter table public.%I enable trigger user', t);
  end loop;
  return format('%s rows put back, %s edits reversed, %s could not go back because something they belong to is gone.', back, edits, cardinality(again));
end $$;

revoke execute on function private.keep_old(), private.no_truncate(), private.guard_client(), private.undo(bigint) from public, anon, authenticated;
revoke all on private.recent_deletes from public, anon, authenticated;

-- Old values are cleared after 90 days.
create extension if not exists pg_cron;
select cron.schedule('history-90-days', '17 9 * * *', $$delete from private.history where at < now() - interval '90 days'$$);
