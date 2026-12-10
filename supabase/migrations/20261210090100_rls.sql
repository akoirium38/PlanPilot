-- 3.0.3 / 2.11 Row-level security: helper functions, grants, policies, task guard trigger.
-- See docs/rls-policies.md.

-- ---------------------------------------------------------------------------
-- Helper functions (security definer, so policies on project_members don't recurse)
-- ---------------------------------------------------------------------------
create function private.member_project_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select project_id from public.project_members
  where user_id = (select auth.uid())
$$;

create function private.editor_project_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select project_id from public.project_members
  where user_id = (select auth.uid()) and role in ('leader', 'co_lead')
$$;

create function private.leader_project_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select project_id from public.project_members
  where user_id = (select auth.uid()) and role = 'leader'
$$;

create function private.my_member_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select id from public.project_members
  where user_id = (select auth.uid())
$$;

create function private.co_member_user_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select pm.user_id from public.project_members pm
  where pm.user_id is not null
    and pm.project_id in (
      select mine.project_id from public.project_members mine
      where mine.user_id = (select auth.uid())
    )
$$;

revoke all on schema private from public, anon;
revoke execute on all functions in schema private from public, anon, authenticated;
grant usage on schema private to authenticated;
grant execute on function
  private.member_project_ids(),
  private.editor_project_ids(),
  private.leader_project_ids(),
  private.my_member_ids(),
  private.co_member_user_ids()
to authenticated;

-- ---------------------------------------------------------------------------
-- Turn RLS on everywhere. No policy for an action = denied.
-- ---------------------------------------------------------------------------
alter table public.profiles enable row level security;
alter table public.projects enable row level security;
alter table public.project_members enable row level security;
alter table public.invites enable row level security;
alter table public.milestones enable row level security;
alter table public.tasks enable row level security;
alter table public.chat_messages enable row level security;

-- ---------------------------------------------------------------------------
-- Table and column grants. anon gets nothing; authenticated gets only what the
-- policies below need; column grants limit which fields can be updated.
-- ---------------------------------------------------------------------------
revoke all on all tables in schema public from anon, authenticated;

grant select on public.profiles to authenticated;
grant update (display_name) on public.profiles to authenticated;

grant select, delete on public.projects to authenticated;
grant update (name, description, goals, deadline, plan_status, generation_started_at)
  on public.projects to authenticated;

grant select, insert, delete on public.project_members to authenticated;
grant update (display_name, team_role, skills, email) on public.project_members to authenticated;

grant select, insert on public.invites to authenticated;
grant update (status) on public.invites to authenticated;

grant select, insert, update, delete on public.milestones to authenticated;
grant select, insert, update, delete on public.tasks to authenticated;

grant select, insert on public.chat_messages to authenticated;

grant all on all tables in schema public to service_role;

-- ---------------------------------------------------------------------------
-- profiles
-- ---------------------------------------------------------------------------
create policy "profiles: read own and teammates"
  on public.profiles for select to authenticated
  using (id = (select auth.uid()) or id in (select private.co_member_user_ids()));

create policy "profiles: update own"
  on public.profiles for update to authenticated
  using (id = (select auth.uid()))
  with check (id = (select auth.uid()));

-- ---------------------------------------------------------------------------
-- projects (insert only through public.create_project())
-- ---------------------------------------------------------------------------
create policy "projects: members read"
  on public.projects for select to authenticated
  using (id in (select private.member_project_ids()));

create policy "projects: editors update"
  on public.projects for update to authenticated
  using (id in (select private.editor_project_ids()))
  with check (id in (select private.editor_project_ids()));

create policy "projects: leader deletes"
  on public.projects for delete to authenticated
  using (id in (select private.leader_project_ids()));

-- ---------------------------------------------------------------------------
-- project_members (role / user_id change only through security definer functions)
-- ---------------------------------------------------------------------------
create policy "project_members: members read"
  on public.project_members for select to authenticated
  using (project_id in (select private.member_project_ids()));

create policy "project_members: editors add unjoined members"
  on public.project_members for insert to authenticated
  with check (
    project_id in (select private.editor_project_ids())
    and role = 'member'
    and user_id is null
  );

create policy "project_members: editors update"
  on public.project_members for update to authenticated
  using (project_id in (select private.editor_project_ids()))
  with check (project_id in (select private.editor_project_ids()));

create policy "project_members: editors remove members"
  on public.project_members for delete to authenticated
  using (project_id in (select private.editor_project_ids()) and role = 'member');

-- ---------------------------------------------------------------------------
-- invites (accepting goes through public.accept_invite())
-- ---------------------------------------------------------------------------
create policy "invites: editors read"
  on public.invites for select to authenticated
  using (project_id in (select private.editor_project_ids()));

create policy "invites: editors create"
  on public.invites for insert to authenticated
  with check (
    project_id in (select private.editor_project_ids())
    and created_by = (select auth.uid())
    and status = 'pending'
  );

create policy "invites: editors revoke"
  on public.invites for update to authenticated
  using (project_id in (select private.editor_project_ids()) and status = 'pending')
  with check (project_id in (select private.editor_project_ids()) and status = 'revoked');

-- ---------------------------------------------------------------------------
-- milestones
-- ---------------------------------------------------------------------------
create policy "milestones: members read"
  on public.milestones for select to authenticated
  using (project_id in (select private.member_project_ids()));

create policy "milestones: editors insert"
  on public.milestones for insert to authenticated
  with check (project_id in (select private.editor_project_ids()));

create policy "milestones: editors update"
  on public.milestones for update to authenticated
  using (project_id in (select private.editor_project_ids()))
  with check (project_id in (select private.editor_project_ids()));

create policy "milestones: editors delete"
  on public.milestones for delete to authenticated
  using (project_id in (select private.editor_project_ids()));

-- ---------------------------------------------------------------------------
-- tasks
-- ---------------------------------------------------------------------------
create policy "tasks: members read"
  on public.tasks for select to authenticated
  using (project_id in (select private.member_project_ids()));

create policy "tasks: editors insert"
  on public.tasks for insert to authenticated
  with check (project_id in (select private.editor_project_ids()));

create policy "tasks: editors update"
  on public.tasks for update to authenticated
  using (project_id in (select private.editor_project_ids()))
  with check (project_id in (select private.editor_project_ids()));

create policy "tasks: assignee updates own task"
  on public.tasks for update to authenticated
  using (assignee_member_id in (select private.my_member_ids()))
  with check (assignee_member_id in (select private.my_member_ids()));

create policy "tasks: editors delete"
  on public.tasks for delete to authenticated
  using (project_id in (select private.editor_project_ids()));

-- Non-editors may change only status; completed_at / completed_by are always set here (2.6).
create function private.guard_task_write()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
begin
  if tg_op = 'INSERT' then
    if new.status = 'done' then
      new.completed_at := coalesce(new.completed_at, now());
      new.completed_by := coalesce(new.completed_by, v_uid);
    else
      new.completed_at := null;
      new.completed_by := null;
    end if;
    return new;
  end if;

  -- v_uid is null for the service role / direct database access: no role check there.
  if v_uid is not null
     and not exists (
       select 1 from public.project_members pm
       where pm.project_id = old.project_id
         and pm.user_id = v_uid
         and pm.role in ('leader', 'co_lead')
     )
     and (new.project_id, new.milestone_id, new.assignee_member_id, new.title, new.description,
          new.start_date, new.end_date, new.estimate_hours, new.position)
         is distinct from
         (old.project_id, old.milestone_id, old.assignee_member_id, old.title, old.description,
          old.start_date, old.end_date, old.estimate_hours, old.position)
  then
    raise exception 'NOT_YOUR_TASK' using errcode = '42501',
      detail = 'Members can only change the status of their own tasks.';
  end if;

  if new.status is distinct from old.status then
    if new.status = 'done' then
      new.completed_at := now();
      new.completed_by := v_uid;
    else
      new.completed_at := null;
      new.completed_by := null;
    end if;
  else
    new.completed_at := old.completed_at;
    new.completed_by := old.completed_by;
  end if;
  return new;
end;
$$;

create trigger tasks_guard_write
  before insert or update on public.tasks
  for each row execute function private.guard_task_write();

-- ---------------------------------------------------------------------------
-- chat_messages (assistant / system messages are written by the backend's service role)
-- ---------------------------------------------------------------------------
create policy "chat_messages: editors read"
  on public.chat_messages for select to authenticated
  using (project_id in (select private.editor_project_ids()));

create policy "chat_messages: editors post own user messages"
  on public.chat_messages for insert to authenticated
  with check (
    project_id in (select private.editor_project_ids())
    and role = 'user'
    and author_id = (select auth.uid())
  );
