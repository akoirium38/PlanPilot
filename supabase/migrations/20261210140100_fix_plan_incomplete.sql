-- 3.4 fix: start_plan_generation() reported an incomplete project as INVALID_INPUT.
-- `text[] || 'description'` makes Postgres read the untyped literal as an array
-- ("malformed array literal"); array_append() adds it as one element.
-- Same signature, so the grants from 20261210140000 stay as they are.

create or replace function public.start_plan_generation(p_project_id uuid, p_replace boolean)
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
    v_missing := array_append(v_missing, 'description');
  end if;
  if v_project.deadline < current_date then
    v_missing := array_append(v_missing, 'deadline');
  end if;
  if not exists (select 1 from public.project_members where project_id = p_project_id) then
    v_missing := array_append(v_missing, 'members');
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
