-- Zonneveld group game (balance-lab.nl/zonneveld/).
-- No names or emails are stored: players are random ids made in the browser.
-- The public key cannot read or write these tables directly (RLS on, no policies).
-- Everything goes through the four functions below. Groups are removed after 7 days.

create table if not exists public.zv_sessions (
  code text primary key check (code ~ '^[A-Z0-9-]{3,20}$'),
  host_key text not null check (host_key ~ '^[a-z0-9]{6,40}$'),
  phase text not null default 'lobby' check (phase in ('lobby','vote','reveal','done')),
  stage int not null default 0 check (stage between 0 and 9),
  deadline timestamptz,
  time_up boolean not null default false,
  res jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create table if not exists public.zv_players (
  code text not null references public.zv_sessions(code) on delete cascade,
  player text not null check (player ~ '^[a-z0-9]{6,40}$'),
  joined_at timestamptz not null default now(),
  primary key (code, player)
);
create table if not exists public.zv_votes (
  code text not null references public.zv_sessions(code) on delete cascade,
  player text not null check (player ~ '^[a-z0-9]{6,40}$'),
  stage int not null check (stage between 0 and 9),
  choice int not null check (choice between 0 and 2),
  primary key (code, player, stage)
);
alter table public.zv_sessions enable row level security;
alter table public.zv_players enable row level security;
alter table public.zv_votes enable row level security;
revoke all on public.zv_sessions, public.zv_players, public.zv_votes from anon, authenticated;

-- Count the votes for one stage. w is the winning option, or -1 for a tie or no votes.
create or replace function public.zv_tally(p_code text, p_stage int)
returns jsonb language sql stable security definer set search_path = '' as $$
  with c as (
    select count(*) filter (where choice = 0)::int as a,
           count(*) filter (where choice = 1)::int as b,
           count(*) filter (where choice = 2)::int as c
    from public.zv_votes where code = p_code and stage = p_stage
  )
  select jsonb_build_object(
    'c', jsonb_build_array(a, b, c),
    'w', case when a > b and a > c then 0 when b > a and b > c then 1 when c > a and c > b then 2 else -1 end
  ) from c;
$$;

-- End the game when the 10 minutes are over, counting votes on the open stage.
create or replace function public.zv_expire(p_code text)
returns void language plpgsql security definer set search_path = '' as $$
declare s public.zv_sessions; t jsonb;
begin
  select * into s from public.zv_sessions where code = p_code for update;
  if not found or s.phase not in ('vote','reveal') or s.deadline is null or s.deadline > now() then return; end if;
  if s.phase = 'vote' then
    t := public.zv_tally(p_code, s.stage);
    if (t->'c'->>0)::int + (t->'c'->>1)::int + (t->'c'->>2)::int > 0 then
      s.res := s.res || jsonb_build_object(s.stage::text, t);
    end if;
  end if;
  update public.zv_sessions set phase = 'done', time_up = true, res = s.res where code = p_code;
end;
$$;

-- What a player or the host sees. Also adds a new player to the group.
create or replace function public.zv_state(p_code text, p_player text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare s public.zv_sessions; host boolean; n int;
begin
  if p_code is null or p_player is null or p_player !~ '^[a-z0-9]{6,40}$' then return jsonb_build_object('found', false); end if;
  select * into s from public.zv_sessions where code = p_code;
  if not found then return jsonb_build_object('found', false); end if;
  if s.phase in ('vote','reveal') and s.deadline is not null and s.deadline <= now() then
    perform public.zv_expire(p_code);
    select * into s from public.zv_sessions where code = p_code;
  end if;
  host := (s.host_key = p_player);
  if not host and s.phase <> 'done' then
    select count(*) into n from public.zv_players where code = p_code;
    if n < 500 then
      insert into public.zv_players(code, player) values (p_code, p_player) on conflict do nothing;
    end if;
  end if;
  return jsonb_build_object(
    'found', true, 'phase', s.phase, 'stage', s.stage, 'time_up', s.time_up, 'res', s.res, 'is_host', host,
    'left_ms', case when s.deadline is null then null else (extract(epoch from (s.deadline - now())) * 1000)::bigint end,
    'players', (select count(*) from public.zv_players where code = p_code),
    'voted', (select count(*) from public.zv_votes where code = p_code and stage = s.stage),
    'my', (select choice from public.zv_votes where code = p_code and stage = s.stage and player = p_player)
  );
end;
$$;

-- The host sets up a group. Returns ok, yours (already set up by this host) or taken.
create or replace function public.zv_create(p_code text, p_host text)
returns text language plpgsql security definer set search_path = '' as $$
declare k text; n int;
begin
  if p_code is null or p_code !~ '^[A-Z0-9-]{3,20}$' or p_host is null or p_host !~ '^[a-z0-9]{6,40}$' then return 'invalid'; end if;
  delete from public.zv_sessions where created_at < now() - interval '7 days';
  select host_key into k from public.zv_sessions where code = p_code;
  if found then return case when k = p_host then 'yours' else 'taken' end; end if;
  select count(*) into n from public.zv_sessions where created_at > now() - interval '1 hour';
  if n >= 100 then return 'busy'; end if;
  insert into public.zv_sessions(code, host_key) values (p_code, p_host);
  return 'ok';
end;
$$;

-- A player votes, or changes their vote, while the stage is open.
create or replace function public.zv_vote(p_code text, p_player text, p_stage int, p_choice int)
returns boolean language plpgsql security definer set search_path = '' as $$
declare s public.zv_sessions;
begin
  if p_player is null or p_player !~ '^[a-z0-9]{6,40}$' or p_choice is null or p_choice not between 0 and 2 then return false; end if;
  select * into s from public.zv_sessions where code = p_code;
  if not found or s.phase <> 'vote' or s.stage <> p_stage or s.host_key = p_player or (s.deadline is not null and s.deadline <= now()) then return false; end if;
  if not exists (select 1 from public.zv_players where code = p_code and player = p_player) then return false; end if;
  insert into public.zv_votes(code, player, stage, choice) values (p_code, p_player, p_stage, p_choice)
    on conflict (code, player, stage) do update set choice = excluded.choice;
  return true;
end;
$$;

-- The host moves the game on: start, close (the vote) or next.
create or replace function public.zv_host(p_code text, p_host text, p_action text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare s public.zv_sessions;
begin
  select * into s from public.zv_sessions where code = p_code for update;
  if not found or p_host is null or s.host_key <> p_host then return jsonb_build_object('found', false); end if;
  if p_action = 'start' and s.phase = 'lobby' then
    delete from public.zv_votes where code = p_code;
    update public.zv_sessions set phase = 'vote', stage = 0, deadline = now() + interval '10 minutes', time_up = false, res = '{}'::jsonb where code = p_code;
  elsif p_action = 'close' and s.phase = 'vote' then
    update public.zv_sessions set phase = 'reveal', res = s.res || jsonb_build_object(s.stage::text, public.zv_tally(p_code, s.stage)) where code = p_code;
  elsif p_action = 'next' and s.phase = 'reveal' then
    if s.stage >= 9 then update public.zv_sessions set phase = 'done', time_up = false where code = p_code;
    else update public.zv_sessions set phase = 'vote', stage = s.stage + 1 where code = p_code; end if;
  end if;
  return public.zv_state(p_code, p_host);
end;
$$;

revoke all on function public.zv_tally(text, int), public.zv_expire(text), public.zv_state(text, text), public.zv_create(text, text), public.zv_vote(text, text, int, int), public.zv_host(text, text, text) from public, anon, authenticated;
grant execute on function public.zv_state(text, text), public.zv_create(text, text), public.zv_vote(text, text, int, int), public.zv_host(text, text, text) to anon, authenticated;
