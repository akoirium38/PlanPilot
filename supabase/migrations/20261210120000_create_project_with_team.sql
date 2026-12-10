-- 3.2 / workflow 2.2: create the project, the leader row and the team in ONE call,
-- so a project is never saved without its team.
-- Replaces create_project(text, text, date, text, text) from 20261210090200.
-- Also applies the 2.2 rule "deadline after today" (was "today or later").

drop function if exists public.create_project(text, text, date, text, text);

create function public.create_project(
  p_name text,
  p_description text,
  p_deadline date,
  p_members jsonb,
  p_goals text default null,
  p_leader_display_name text default null,
  p_leader_team_role text default null,
  p_leader_skills text[] default '{}'
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_profile public.profiles%rowtype;
  v_project_id uuid;
  v_leader_name text;
  v_count int;
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;

  -- 2.2 D: deadline after today
  if p_deadline is null or p_deadline <= current_date then
    raise exception 'DEADLINE_NOT_IN_FUTURE' using errcode = 'P0001',
      detail = 'The deadline must be after today.';
  end if;

  -- 2.2 L: at least one team member (besides the leader); a sane upper limit
  if p_members is null or jsonb_typeof(p_members) <> 'array' then
    raise exception 'MEMBERS_REQUIRED' using errcode = 'P0001',
      detail = 'Add at least one team member.';
  end if;
  v_count := jsonb_array_length(p_members);
  if v_count = 0 then
    raise exception 'MEMBERS_REQUIRED' using errcode = 'P0001',
      detail = 'Add at least one team member.';
  end if;
  if v_count > 50 then
    raise exception 'TOO_MANY_MEMBERS' using errcode = 'P0001',
      detail = 'A team can have at most 50 members.';
  end if;

  select * into v_profile from public.profiles where id = v_uid;
  if not found then
    raise exception 'AUTH_INVALID' using errcode = 'P0001', detail = 'No profile for this user.';
  end if;
  v_leader_name := coalesce(nullif(trim(p_leader_display_name), ''), v_profile.display_name);

  -- 2.2 I: no duplicate names in the team (case-insensitive, leader included)
  if exists (
    select lower(trim(name))
    from (
      select m ->> 'display_name' as name from jsonb_array_elements(p_members) as m
      union all
      select v_leader_name
    ) as names
    group by lower(trim(name))
    having count(*) > 1
  ) then
    raise exception 'DUPLICATE_MEMBER' using errcode = 'P0001',
      detail = 'Two team members have the same name.';
  end if;

  insert into public.projects (name, description, goals, deadline, created_by)
  values (trim(p_name), trim(p_description), nullif(trim(p_goals), ''), p_deadline, v_uid)
  returning id into v_project_id;

  insert into public.project_members
    (project_id, user_id, display_name, email, role, team_role, skills)
  values (
    v_project_id,
    v_uid,
    v_leader_name,
    nullif(lower(v_profile.email), ''),
    'leader',
    nullif(trim(p_leader_team_role), ''),
    coalesce(p_leader_skills, '{}')
  );

  -- Team members start without an account (2.3) and with role 'member'.
  -- Column checks (name length, team_role length) still apply and abort everything.
  insert into public.project_members (project_id, display_name, role, team_role, skills)
  select
    v_project_id,
    trim(m ->> 'display_name'),
    'member',
    nullif(trim(m ->> 'team_role'), ''),
    coalesce(
      (select array_agg(trim(s)) from jsonb_array_elements_text(m -> 'skills') as s
       where trim(s) <> ''),
      '{}'
    )
  from jsonb_array_elements(p_members) as m;

  return v_project_id;
end;
$$;

revoke execute on function
  public.create_project(text, text, date, jsonb, text, text, text, text[])
from public, anon;

grant execute on function
  public.create_project(text, text, date, jsonb, text, text, text, text[])
to authenticated;
