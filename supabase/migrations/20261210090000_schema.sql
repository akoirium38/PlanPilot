-- 3.0.3 / 2.10 Database design: enums, tables, constraints, indexes, base triggers.
-- See docs/db-design.md.

create schema if not exists private;

-- ---------------------------------------------------------------------------
-- Enum types
-- ---------------------------------------------------------------------------
create type public.member_role as enum ('leader', 'co_lead', 'member');
create type public.plan_status as enum ('none', 'generating', 'ready');
create type public.invite_status as enum ('pending', 'accepted', 'revoked');
create type public.task_status as enum ('todo', 'done');
create type public.chat_role as enum ('user', 'assistant', 'system');

-- ---------------------------------------------------------------------------
-- Shared trigger: keep updated_at current
-- ---------------------------------------------------------------------------
create function private.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- profiles: one row per Supabase Auth user
-- ---------------------------------------------------------------------------
create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  email text not null,
  display_name text not null check (char_length(display_name) between 1 and 100),
  created_at timestamptz not null default now()
);

-- Create the profile at sign-up. Name: metadata display_name/name, else the email's local part.
create function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, email, display_name)
  values (
    new.id,
    coalesce(new.email, ''),
    left(
      coalesce(
        nullif(trim(new.raw_user_meta_data ->> 'display_name'), ''),
        nullif(trim(new.raw_user_meta_data ->> 'name'), ''),
        nullif(split_part(coalesce(new.email, ''), '@', 1), ''),
        'User'
      ),
      100
    )
  );
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function private.handle_new_user();

-- Keep profiles.email in step when a user changes their email.
create function private.handle_user_email_change()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  update public.profiles set email = coalesce(new.email, '') where id = new.id;
  return new;
end;
$$;

create trigger on_auth_user_email_changed
  after update of email on auth.users
  for each row
  when (old.email is distinct from new.email)
  execute function private.handle_user_email_change();

-- ---------------------------------------------------------------------------
-- projects
-- ---------------------------------------------------------------------------
create table public.projects (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(name) between 1 and 120),
  description text not null check (char_length(description) between 1 and 5000),
  goals text check (char_length(goals) <= 5000),
  deadline date not null,
  plan_status public.plan_status not null default 'none',
  generation_started_at timestamptz,
  created_by uuid not null references public.profiles (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint projects_generation_started_matches_status
    check ((plan_status = 'generating') = (generation_started_at is not null))
);

create index projects_created_by_idx on public.projects (created_by);

create trigger projects_set_updated_at
  before update on public.projects
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------------
-- project_members: the team (leader, co-leads, members; joined or not yet)
-- ---------------------------------------------------------------------------
create table public.project_members (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid references public.profiles (id) on delete set null,
  display_name text not null check (char_length(display_name) between 1 and 100),
  email text check (char_length(email) between 3 and 320),
  role public.member_role not null default 'member',
  team_role text check (char_length(team_role) <= 50),
  skills text[] not null default '{}',
  created_at timestamptz not null default now(),
  constraint project_members_id_project_key unique (id, project_id),
  -- 2.9: only a member who has joined can be leader or co-lead
  constraint project_members_editors_have_joined check (role = 'member' or user_id is not null)
);

-- At most one leader per project; create_project() makes sure there is one.
create unique index project_members_one_leader_idx
  on public.project_members (project_id) where role = 'leader';
-- 2.3: one account joins a project only once
create unique index project_members_user_once_idx
  on public.project_members (project_id, user_id) where user_id is not null;
-- 2.3: an email is used by one member per project
create unique index project_members_email_once_idx
  on public.project_members (project_id, lower(email)) where email is not null;
create index project_members_user_id_idx on public.project_members (user_id);

-- The leader row can't be deleted and no role change may involve 'leader' (2.9).
-- Deleting the whole project still works: the cascade runs after the project row is gone.
create function private.guard_leader_row()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'DELETE' then
    if old.role = 'leader'
       and exists (select 1 from public.projects p where p.id = old.project_id) then
      raise exception 'LEADER_ROLE_LOCKED' using errcode = 'P0001',
        detail = 'The project leader can''t be removed.';
    end if;
    return old;
  end if;

  if old.role is distinct from new.role and (old.role = 'leader' or new.role = 'leader') then
    raise exception 'LEADER_ROLE_LOCKED' using errcode = 'P0001',
      detail = 'The leader role can''t be changed.';
  end if;
  return new;
end;
$$;

create trigger project_members_guard_leader
  before update or delete on public.project_members
  for each row execute function private.guard_leader_row();

-- ---------------------------------------------------------------------------
-- invites (the raw token is never stored, only its SHA-256 hex hash)
-- ---------------------------------------------------------------------------
create table public.invites (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  member_id uuid not null,
  email text not null check (email = lower(email) and char_length(email) between 3 and 320),
  token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
  status public.invite_status not null default 'pending',
  expires_at timestamptz not null default (now() + interval '7 days'),
  created_by uuid not null references public.profiles (id),
  created_at timestamptz not null default now(),
  accepted_at timestamptz,
  accepted_by uuid references public.profiles (id),
  constraint invites_member_fk foreign key (member_id, project_id)
    references public.project_members (id, project_id) on delete cascade,
  constraint invites_accepted_fields_match_status
    check ((status = 'accepted') = (accepted_at is not null and accepted_by is not null))
);

-- 2.3: one live invite per member
create unique index invites_one_pending_per_member_idx
  on public.invites (member_id) where status = 'pending';
create index invites_project_id_idx on public.invites (project_id);

-- ---------------------------------------------------------------------------
-- milestones
-- ---------------------------------------------------------------------------
create table public.milestones (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  title text not null check (char_length(title) between 1 and 200),
  description text check (char_length(description) <= 5000),
  start_date date not null,
  end_date date not null,
  position int not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint milestones_dates_ordered check (start_date <= end_date),
  constraint milestones_id_project_key unique (id, project_id)
);

create index milestones_project_position_idx on public.milestones (project_id, position);

create trigger milestones_set_updated_at
  before update on public.milestones
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------------
-- tasks (project_id is stored so the composite FKs keep everything in one project)
-- ---------------------------------------------------------------------------
create table public.tasks (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  milestone_id uuid not null,
  assignee_member_id uuid,
  title text not null check (char_length(title) between 1 and 200),
  description text check (char_length(description) <= 5000),
  start_date date not null,
  end_date date not null,
  estimate_hours numeric(6, 1) check (estimate_hours > 0),
  status public.task_status not null default 'todo',
  completed_at timestamptz,
  completed_by uuid references public.profiles (id) on delete set null,
  position int not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint tasks_milestone_fk foreign key (milestone_id, project_id)
    references public.milestones (id, project_id) on delete cascade,
  -- Column-list SET NULL (Postgres 15+): only the assignee is cleared, not project_id.
  constraint tasks_assignee_fk foreign key (assignee_member_id, project_id)
    references public.project_members (id, project_id) on delete set null (assignee_member_id),
  constraint tasks_dates_ordered check (start_date <= end_date),
  constraint tasks_completed_matches_status check ((status = 'done') = (completed_at is not null))
);

create index tasks_project_id_idx on public.tasks (project_id);
create index tasks_milestone_position_idx on public.tasks (milestone_id, position);
create index tasks_assignee_idx on public.tasks (assignee_member_id);

create trigger tasks_set_updated_at
  before update on public.tasks
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------------
-- chat_messages (append-only)
-- ---------------------------------------------------------------------------
create table public.chat_messages (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  role public.chat_role not null,
  author_id uuid references public.profiles (id) on delete set null,
  content text not null check (char_length(content) between 1 and 8000),
  tool_calls jsonb,
  created_at timestamptz not null default now(),
  constraint chat_messages_user_message_has_author check (role <> 'user' or author_id is not null)
);

create index chat_messages_project_created_idx
  on public.chat_messages (project_id, created_at desc);
