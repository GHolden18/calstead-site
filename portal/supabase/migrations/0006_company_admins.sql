-- Company admins: people at a client who manage their own team's sign-ins.
-- Calstead's admins (public.admins) still manage every client.
-- All changes go through the two functions below, so a company admin can never
-- reach another client's people, and a client can never lose its last admin.

alter table public.members
  add column role text not null default 'member' check (role in ('admin', 'member')),
  add column added_by text;

-- People who already pay the invoices become their company's admins.
update public.members set role = 'admin' where can_pay;

create or replace function private.is_company_admin(c uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.members m
    where m.client_id = c and m.user_id = (select auth.uid()) and m.role = 'admin');
$$;
revoke execute on function private.is_company_admin(uuid) from public, anon;
grant execute on function private.is_company_admin(uuid) to authenticated;

-- Add a person, or change one who is already on the team (matched by email).
create or replace function public.team_save(
  p_client uuid, p_email text, p_name text default null, p_title text default null,
  p_role text default 'member', p_can_pay boolean default false
) returns public.members
language plpgsql security definer set search_path = '' as $$
declare em text := lower(trim(coalesce(p_email, ''))); old public.members; m public.members;
  who text := coalesce(auth.jwt() ->> 'email', 'someone'); boss boolean := private.is_admin();
begin
  if not (boss or private.is_company_admin(p_client)) then raise exception 'Only a company admin can change the team.'; end if;
  if em !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' or length(em) > 254 then raise exception 'That email address doesn''t look right.'; end if;
  if p_role is null or p_role not in ('admin', 'member') then raise exception 'Pick admin or member.'; end if;
  if length(coalesce(p_name, '')) > 120 or length(coalesce(p_title, '')) > 120 then raise exception 'That name or title is too long.'; end if;
  perform 1 from public.clients where id = p_client for update;   -- one team change at a time
  if not found then raise exception 'No such client.'; end if;
  select * into old from public.members where client_id = p_client and email = em;
  if old.id is null then
    if not boss and (select count(*) from public.members where client_id = p_client) >= 200 then
      raise exception 'Your team is at 200 people. Ask Calstead to raise the limit.';
    end if;
    insert into public.members (client_id, email, name, title, role, can_pay, added_by)
      values (p_client, em, nullif(trim(p_name), ''), nullif(trim(p_title), ''), p_role, coalesce(p_can_pay, false), who)
      returning * into m;
  else
    if old.role = 'admin' and p_role <> 'admin' and not exists (
      select 1 from public.members where client_id = p_client and role = 'admin' and id <> old.id) then
      raise exception 'A company needs at least one admin. Make someone else an admin first.';
    end if;
    update public.members set name = nullif(trim(p_name), ''), title = nullif(trim(p_title), ''),
      role = p_role, can_pay = coalesce(p_can_pay, false)
      where id = old.id returning * into m;
  end if;
  insert into public.change_requests (client_id, user_id, body, done) values (p_client, auth.uid(),
    case when old.id is null then format('Added %s to the team as %s.', em, p_role)
         when old.role <> p_role then format('Changed %s to %s.', em, p_role)
         else format('Updated %s.', em) end, true);
  return m;
end $$;

create or replace function public.team_remove(p_member uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare m public.members;
begin
  select * into m from public.members where id = p_member;
  if m.id is null or not (private.is_admin() or private.is_company_admin(m.client_id)) then
    raise exception 'Only a company admin can change the team.';
  end if;
  perform 1 from public.clients where id = m.client_id for update;
  if m.role = 'admin' and not exists (
    select 1 from public.members where client_id = m.client_id and role = 'admin' and id <> m.id) then
    raise exception 'A company needs at least one admin. Make someone else an admin first.';
  end if;
  delete from public.members where id = m.id;
  insert into public.change_requests (client_id, user_id, body, done)
    values (m.client_id, auth.uid(), format('Removed %s from the team.', m.email), true);
end $$;

revoke execute on function public.team_save(uuid, text, text, text, text, boolean), public.team_remove(uuid) from public, anon;
grant execute on function public.team_save(uuid, text, text, text, text, boolean), public.team_remove(uuid) to authenticated;
