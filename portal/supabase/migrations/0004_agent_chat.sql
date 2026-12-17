-- Chat with an AI employee, straight to its own computer.
-- Calstead stores no messages. It only (1) keeps the agent's current chat address
-- and (2) hands out one-time sign-in tickets so the agent's computer can check
-- that the person chatting is a member of that client.

alter table public.agents
  add column chat_url text check (chat_url ~ '^https://[A-Za-z0-9.-]+(:[0-9]+)?$');

create table private.chat_tickets (
  ticket_hash text primary key,
  agent_id uuid not null references public.agents on delete cascade,
  email text not null,
  name text,
  expires_at timestamptz not null default now() + interval '2 minutes'
);

-- The portal asks for a ticket for one agent. Members of that client (or Gabe) only.
create or replace function public.new_chat_ticket(p_agent uuid) returns text
language plpgsql security definer set search_path = '' as $$
declare a public.agents; t text; who text := auth.jwt() ->> 'email'; nm text;
begin
  select * into a from public.agents where id = p_agent;
  if a.id is null or not (private.is_member(a.client_id) or private.is_admin()) then raise exception 'not allowed'; end if;
  if a.chat_url is null then raise exception 'chat is not set up for this AI employee'; end if;
  select m.name into nm from public.members m where m.client_id = a.client_id and m.user_id = auth.uid() limit 1;
  delete from private.chat_tickets where expires_at < now();
  t := 'cct_' || encode(extensions.gen_random_bytes(24), 'hex');
  insert into private.chat_tickets (ticket_hash, agent_id, email, name)
    values (encode(extensions.digest(t, 'sha256'), 'hex'), a.id, coalesce(who, 'unknown'), nm);
  return t;
end $$;

-- The agent's computer trades a ticket for who it belongs to. One use, two minutes,
-- and only for the agent the ticket was made for.
create or replace function public.redeem_chat_ticket(p_key text, p_ticket text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare aid uuid; t private.chat_tickets;
begin
  select ak.agent_id into aid from private.agent_keys ak
   where ak.key_hash = encode(extensions.digest(coalesce(p_key,''), 'sha256'), 'hex');
  if aid is null then raise exception 'unknown agent key'; end if;
  delete from private.chat_tickets
   where ticket_hash = encode(extensions.digest(coalesce(p_ticket,''), 'sha256'), 'hex')
     and agent_id = aid and expires_at > now()
  returning * into t;
  if t.ticket_hash is null then raise exception 'ticket not valid'; end if;
  return jsonb_build_object('email', t.email, 'name', t.name);
end $$;

-- The agent's computer says where it can be reached (its tunnel address changes on restart).
create or replace function public.set_chat_url(p_key text, p_url text) returns text
language plpgsql security definer set search_path = '' as $$
declare aid uuid; u text := rtrim(coalesce(p_url,''), '/');
begin
  select ak.agent_id into aid from private.agent_keys ak
   where ak.key_hash = encode(extensions.digest(coalesce(p_key,''), 'sha256'), 'hex');
  if aid is null then raise exception 'unknown agent key'; end if;
  if u = '' then u := null; end if;
  update public.agents set chat_url = u where id = aid;
  return coalesce(u, 'cleared');
end $$;

revoke execute on function public.new_chat_ticket(uuid) from public, anon;
grant execute on function public.new_chat_ticket(uuid) to authenticated;
revoke execute on function public.redeem_chat_ticket(text, text), public.set_chat_url(text, text) from public;
grant execute on function public.redeem_chat_ticket(text, text), public.set_chat_url(text, text) to anon, authenticated;
