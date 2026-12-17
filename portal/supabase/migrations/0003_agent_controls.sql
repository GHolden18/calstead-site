-- Agent controls: clients can pause/resume an AI employee and change the settings
-- Gabe allows. The agent asks for its controls at the start of each run.

alter table public.agents
  -- What the client may change. A list of
  --   {"key":"label_newsletters","label":"Label newsletters","type":"bool","default":true}
  --   {"key":"tone","label":"Tone","type":"choice","options":["Friendly","Formal"],"default":"Friendly"}
  add column settings_spec jsonb not null default '[]' check (jsonb_typeof(settings_spec) = 'array'),
  add column settings jsonb not null default '{}' check (jsonb_typeof(settings) = 'object'),
  add column paused_at timestamptz,
  add column paused_by text,
  add column last_seen_at timestamptz;          -- last time the agent asked for its controls

-- Settings with defaults filled in, keeping only keys that are in the spec.
create or replace function private.effective_settings(a public.agents) returns jsonb
language sql stable set search_path = '' as $$
  select coalesce(jsonb_object_agg(s->>'key', coalesce(a.settings -> (s->>'key'), s->'default')), '{}'::jsonb)
  from jsonb_array_elements(a.settings_spec) s where s ? 'key';
$$;

-- A member pauses or resumes. Training agents stay with Gabe.
create or replace function public.set_agent_paused(p_agent uuid, p_paused boolean) returns text
language plpgsql security definer set search_path = '' as $$
declare a public.agents; who text := coalesce(auth.jwt() ->> 'email', 'someone');
begin
  select * into a from public.agents where id = p_agent;
  if a.id is null or not (private.is_member(a.client_id) or private.is_admin()) then raise exception 'not allowed'; end if;
  if a.status = 'training' and not private.is_admin() then raise exception 'It is still in training. Ask Gabe to pause it.'; end if;
  if p_paused is null then raise exception 'say pause or resume'; end if;
  if (a.status = 'paused') = p_paused then return a.status; end if;
  update public.agents set status = case when p_paused then 'paused' else 'working' end,
    paused_at = case when p_paused then now() else null end,
    paused_by = case when p_paused then who else null end
   where id = a.id;
  insert into public.change_requests (client_id, agent_id, user_id, body, done)
    values (a.client_id, a.id, auth.uid(), case when p_paused then 'Paused it from the portal.' else 'Turned it back on from the portal.' end, true);
  return case when p_paused then 'paused' else 'working' end;
end $$;

-- A member changes one setting. Only keys and values the spec allows.
create or replace function public.set_agent_setting(p_agent uuid, p_key text, p_value jsonb) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare a public.agents; s jsonb; shown text;
begin
  select * into a from public.agents where id = p_agent;
  if a.id is null or not (private.is_member(a.client_id) or private.is_admin()) then raise exception 'not allowed'; end if;
  select x into s from jsonb_array_elements(a.settings_spec) x where x->>'key' = p_key limit 1;
  if s is null then raise exception 'that setting is not available'; end if;
  if s->>'type' = 'bool' then
    if jsonb_typeof(p_value) <> 'boolean' then raise exception 'must be on or off'; end if;
    shown := case when p_value = 'true'::jsonb then 'on' else 'off' end;
  elsif s->>'type' = 'choice' then
    if jsonb_typeof(p_value) <> 'string' or not (s->'options' @> jsonb_build_array(p_value)) then raise exception 'not one of the choices'; end if;
    shown := p_value #>> '{}';
  else raise exception 'that setting can''t be changed here';
  end if;
  update public.agents set settings = settings || jsonb_build_object(p_key, p_value) where id = a.id;
  insert into public.change_requests (client_id, agent_id, user_id, body, done)
    values (a.client_id, a.id, auth.uid(), format('Set "%s" to %s from the portal.', s->>'label', shown), true);
  select * into a from public.agents where id = p_agent;
  return private.effective_settings(a);
end $$;

-- The agent asks for its controls, with its own key (same key as report_counts).
create or replace function public.agent_controls(p_key text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare a public.agents;
begin
  select ag.* into a from private.agent_keys ak join public.agents ag on ag.id = ak.agent_id
   where ak.key_hash = encode(extensions.digest(coalesce(p_key,''), 'sha256'), 'hex');
  if a.id is null then raise exception 'unknown agent key'; end if;
  update public.agents set last_seen_at = now() where id = a.id;
  return jsonb_build_object('paused', a.status = 'paused', 'status', a.status, 'settings', private.effective_settings(a));
end $$;

revoke execute on function public.set_agent_paused(uuid, boolean), public.set_agent_setting(uuid, text, jsonb) from public, anon;
grant execute on function public.set_agent_paused(uuid, boolean), public.set_agent_setting(uuid, text, jsonb) to authenticated;
revoke execute on function public.agent_controls(text) from public;
grant execute on function public.agent_controls(text) to anon, authenticated;
revoke execute on function private.effective_settings(public.agents) from public, anon, authenticated;
