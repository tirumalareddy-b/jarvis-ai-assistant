-- JARVIS V6 - Supabase schema
-- Run this once: Supabase Dashboard > SQL Editor > New query > paste > Run.

-- 1) Every chat message (one row per message: the user's and JARVIS's answer)
create table if not exists public.chat_history (
    id          bigint generated always as identity primary key,
    session_id  text        not null,                                   -- one id per JARVIS run
    source      text        not null default 'desktop'
                check (source in ('desktop', 'api')),                   -- where the message came from
    role        text        not null check (role in ('user', 'assistant')),
    content     text        not null,
    created_at  timestamptz not null default now()
);

-- 2) Every tool command JARVIS ran (open app, volume, search...)
create table if not exists public.command_log (
    id          bigint generated always as identity primary key,
    session_id  text        not null,
    tool        text        not null,                                   -- e.g. open_app
    args        jsonb       not null default '{}'::jsonb,               -- e.g. {"name": "spotify"}
    success     boolean     not null,
    result      text,
    created_at  timestamptz not null default now()
);

create index if not exists chat_history_session_idx on public.chat_history (session_id, id);
create index if not exists chat_history_created_idx on public.chat_history (created_at desc);
create index if not exists command_log_created_idx  on public.command_log  (created_at desc);

-- Security: Row Level Security ON with no public policies = the public (anon / publishable) key can read
-- and write NOTHING. Only JARVIS, using your SECRET key from .env, can touch these tables.
alter table public.chat_history enable row level security;
alter table public.command_log  enable row level security;

-- Make the API notice the new tables straight away.
notify pgrst, 'reload schema';
