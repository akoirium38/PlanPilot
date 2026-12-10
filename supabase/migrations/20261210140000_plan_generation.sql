-- 3.4 / workflow 2.4: AI plan generation.
--
-- The Gemini calls happen in the backend between two short transactions:
--   1. start_plan_generation()  checks B, C, D, F and sets plan_status = generating
--   2. save_generated_plan()    replaces milestones + tasks and sets plan_status = ready
--      or cancel_plan_generation() puts plan_status back (E4, E5, E6)
-- All three run with the caller's own rights (security invoker), so RLS still applies.
-- Each generation is identified by its generation_started_at, so a run that was taken
-- over after the 5-minute stale limit (docs/db-design.md) can't save over a newer one.

-- ---------------------------------------------------------------------------
-- 1. Start
-- ---------------------------------------------------------------------------
create function public.start_plan_generation(p_project_id uuid, p_replace boolean)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_role public.member_role;
  v_project public.projects%rowtype;
  v_missing text[] := '{}';
  v_has_plan boolean;
  v_previous public.plan_status;
  v_started timestamptz := clock_timestamp();
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;

  -- B: leader or co-lead
  select pm.role into v_role
  from public.project_members pm
  where pm.project_id = p_project_id and pm.user_id = v_uid;
  if v_role is null then
    raise exception 'NOT_A_PROJECT_MEMBER' using errcode = 'P0001';
  end if;
  if v_role not in ('leader', 'co_lead') then
    raise exception 'EDITOR_ONLY' using errcode = 'P0001';
  end if;

  -- Lock the project row: a second click waits here, then sees "generating" (D).
  select * into v_project from public.projects where id = p_project_id for update;
  if not found then
    raise exception 'NOT_A_PROJECT_MEMBER' using errcode = 'P0001';
  end if;

  -- C: what the prompt needs
  if v_project.description is null or btrim(v_project.description) = '' then
    v_missing := v_missing || 'description';
  end if;
  if v_project.deadline < current_date then
    v_missing := v_missing || 'deadline';
  end if;
  if not exists (select 1 from public.project_members where project_id = p_project_id) then
    v_missing := v_missing || 'members';
  end if;
  if cardinality(v_missing) > 0 then
    raise exception 'PROJECT_INCOMPLETE' using errcode = 'P0001',
      detail = array_to_string(v_missing, ',');
  end if;

  -- D: already running (unless it is stale: the backend probably crashed)
  if v_project.plan_status = 'generating'
     and v_project.generation_started_at > now() - interval '5 minutes' then
    raise exception 'GENERATION_IN_PROGRESS' using errcode = 'P0001';
  end if;

  -- F: a plan exists and the caller hasn't confirmed replacing it (G)
  v_has_plan := exists (select 1 from public.milestones where project_id = p_project_id);
  if v_has_plan and not p_replace then
    raise exception 'PLAN_EXISTS' using errcode = 'P0001';
  end if;

  -- The status to go back to on failure
  v_previous := case when v_has_plan then 'ready' else 'none' end;

  update public.projects
  set plan_status = 'generating', generation_started_at = v_started
  where id = p_project_id;

  return jsonb_build_object(
    'started_at', v_started,
    'previous_status', v_previous,
    'name', v_project.name,
    'description', v_project.description,
    'goals', v_project.goals,
    'deadline', v_project.deadline
  );
end;
$$;

-- ---------------------------------------------------------------------------
-- 2. Save (O, P, Q): the old plan is only replaced if the whole new one inserts.
-- p_milestones: [{title, description, start_date, end_date,
--                 tasks: [{title, description, start_date, end_date,
--                          estimate_hours, assignee_member_id}]}]
-- The backend has validated it already; constraints and FKs check it again.
-- ---------------------------------------------------------------------------
create function public.save_generated_plan(
  p_project_id uuid,
  p_started_at timestamptz,
  p_milestones jsonb
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_milestone jsonb;
  v_m_pos bigint;
  v_task jsonb;
  v_t_pos bigint;
  v_milestone_id uuid;
  v_tasks int := 0;
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;
  if not exists (
    select 1 from public.project_members
    where project_id = p_project_id and user_id = v_uid and role in ('leader', 'co_lead')
  ) then
    raise exception 'EDITOR_ONLY' using errcode = 'P0001';
  end if;

  perform 1 from public.projects
  where id = p_project_id
    and plan_status = 'generating'
    and generation_started_at = p_started_at
  for update;
  if not found then
    -- Cancelled, or taken over by a newer generation after the stale limit
    raise exception 'GENERATION_SUPERSEDED' using errcode = 'P0001';
  end if;

  delete from public.milestones where project_id = p_project_id;  -- tasks cascade

  for v_milestone, v_m_pos in
    select value, ordinality from jsonb_array_elements(p_milestones) with ordinality
  loop
    insert into public.milestones (project_id, title, description, start_date, end_date, position)
    values (
      p_project_id,
      v_milestone ->> 'title',
      nullif(v_milestone ->> 'description', ''),
      (v_milestone ->> 'start_date')::date,
      (v_milestone ->> 'end_date')::date,
      v_m_pos
    )
    returning id into v_milestone_id;

    for v_task, v_t_pos in
      select value, ordinality from jsonb_array_elements(v_milestone -> 'tasks') with ordinality
    loop
      insert into public.tasks (
        project_id, milestone_id, assignee_member_id, title, description,
        start_date, end_date, estimate_hours, position
      )
      values (
        p_project_id,
        v_milestone_id,
        (v_task ->> 'assignee_member_id')::uuid,
        v_task ->> 'title',
        nullif(v_task ->> 'description', ''),
        (v_task ->> 'start_date')::date,
        (v_task ->> 'end_date')::date,
        (v_task ->> 'estimate_hours')::numeric,
        v_t_pos
      );
      v_tasks := v_tasks + 1;
    end loop;
  end loop;

  update public.projects
  set plan_status = 'ready', generation_started_at = null
  where id = p_project_id;

  return jsonb_build_object(
    'milestones', jsonb_array_length(p_milestones),
    'tasks', v_tasks
  );
end;
$$;

-- ---------------------------------------------------------------------------
-- 3. Cancel (E4, E5, E6): put plan_status back. Does nothing if this generation
-- is no longer the current one.
-- ---------------------------------------------------------------------------
create function public.cancel_plan_generation(
  p_project_id uuid,
  p_started_at timestamptz,
  p_previous_status public.plan_status
)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if p_previous_status = 'generating' then
    raise exception 'INVALID_INPUT' using errcode = 'P0001';
  end if;
  update public.projects
  set plan_status = p_previous_status, generation_started_at = null
  where id = p_project_id
    and plan_status = 'generating'
    and generation_started_at = p_started_at;
  return found;
end;
$$;

revoke execute on function public.start_plan_generation(uuid, boolean) from public, anon;
revoke execute on function public.save_generated_plan(uuid, timestamptz, jsonb) from public, anon;
revoke execute on function public.cancel_plan_generation(uuid, timestamptz, public.plan_status)
  from public, anon;
grant execute on function public.start_plan_generation(uuid, boolean) to authenticated;
grant execute on function public.save_generated_plan(uuid, timestamptz, jsonb) to authenticated;
grant execute on function public.cancel_plan_generation(uuid, timestamptz, public.plan_status)
  to authenticated;
