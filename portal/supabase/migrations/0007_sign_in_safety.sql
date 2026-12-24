-- Sign-in safety. The portal signs people in with emailed codes only.

-- 1. Only people on a team get a login. Supabase calls this before it makes one, so strangers can't fill the
-- user list or use up our sign-in emails. It has to be switched on in the dashboard:
-- Authentication > Hooks > Before User Created > Postgres > public.only_invited.
create or replace function public.only_invited(event jsonb) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare em text := lower(coalesce(event -> 'user' ->> 'email', ''));
begin
  if exists (select 1 from public.members where email = em) or exists (select 1 from public.admins where email = em) then
    return '{}'::jsonb;
  end if;
  return jsonb_build_object('error', jsonb_build_object('http_code', 403,
    'message', 'This email isn''t on a client account yet. Ask your company''s admin or Calstead to add it.'));
end $$;
revoke execute on function public.only_invited(jsonb) from public, anon, authenticated;
grant execute on function public.only_invited(jsonb) to supabase_auth_admin;

-- 2. At most 20 change requests an hour from one person. Pausing and settings changes are logged as done, so they don't count.
create or replace function private.request_limit() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if not new.done and (select count(*) from public.change_requests
      where user_id = new.user_id and not done and created_at > now() - interval '1 hour') >= 20 then
    raise exception 'That''s a lot of requests in an hour. Email founder@calsteadstudios.com instead.';
  end if;
  return new;
end $$;
revoke execute on function private.request_limit() from public, anon, authenticated;
create trigger request_limit before insert on public.change_requests
  for each row execute function private.request_limit();
