-- "Needs you": the portal shows how many items wait for a person on each agent.
-- Only the number is stored. The items themselves stay on the agent's computer.

alter table public.agents add column waiting_count int not null default 0 check (waiting_count between 0 and 100000);

drop function if exists public.agent_controls(text);
create or replace function public.agent_controls(p_key text, p_waiting int default null) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare a public.agents;
begin
  select ag.* into a from private.agent_keys ak join public.agents ag on ag.id = ak.agent_id
   where ak.key_hash = encode(extensions.digest(coalesce(p_key,''), 'sha256'), 'hex');
  if a.id is null then raise exception 'unknown agent key'; end if;
  if p_waiting is not null and (p_waiting < 0 or p_waiting > 100000) then raise exception 'bad count'; end if;
  update public.agents set last_seen_at = now(), waiting_count = coalesce(p_waiting, waiting_count) where id = a.id;
  return jsonb_build_object('paused', a.status = 'paused', 'status', a.status, 'settings', private.effective_settings(a));
end $$;
revoke execute on function public.agent_controls(text, int) from public;
grant execute on function public.agent_controls(text, int) to anon, authenticated;
