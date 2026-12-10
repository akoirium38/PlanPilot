-- 3.0.3 / 2.11 Security definer functions called as RPC by the API.
-- Each raises an exception whose message is the API error code (docs/api-design.md),
-- with errcode P0001, so the backend can map it directly.

-- ---------------------------------------------------------------------------
-- create_project (2.2): project + leader row in one transaction
-- ---------------------------------------------------------------------------
create function public.create_project(
  p_name text,
  p_description text,
  p_deadline date,
  p_goals text default null,
  p_leader_display_name text default null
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
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;
  if p_deadline is null or p_deadline < current_date then
    raise exception 'DEADLINE_IN_PAST' using errcode = 'P0001',
      detail = 'The deadline must be today or later.';
  end if;

  select * into v_profile from public.profiles where id = v_uid;
  if not found then
    raise exception 'AUTH_INVALID' using errcode = 'P0001', detail = 'No profile for this user.';
  end if;

  insert into public.projects (name, description, goals, deadline, created_by)
  values (trim(p_name), trim(p_description), nullif(trim(p_goals), ''), p_deadline, v_uid)
  returning id into v_project_id;

  insert into public.project_members (project_id, user_id, display_name, email, role)
  values (
    v_project_id,
    v_uid,
    coalesce(nullif(trim(p_leader_display_name), ''), v_profile.display_name),
    nullif(lower(v_profile.email), ''),
    'leader'
  );

  return v_project_id;
end;
$$;

-- ---------------------------------------------------------------------------
-- accept_invite (2.3 B): checks in the flowchart's order, then links the account
-- ---------------------------------------------------------------------------
create function public.accept_invite(p_token text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_email text := lower((select auth.jwt()) ->> 'email');
  v_invite public.invites%rowtype;
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;
  if p_token is null or char_length(p_token) = 0 or char_length(p_token) > 200 then
    raise exception 'INVITE_NOT_FOUND' using errcode = 'P0001';
  end if;

  -- E1: lock the invite so two tabs can't accept it at the same time
  select * into v_invite
  from public.invites
  where token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex')
  for update;
  if not found then
    raise exception 'INVITE_NOT_FOUND' using errcode = 'P0001';
  end if;

  -- E2, E3
  if v_invite.status <> 'pending' then
    raise exception 'INVITE_NO_LONGER_VALID' using errcode = 'P0001';
  end if;
  if v_invite.expires_at < now() then
    raise exception 'INVITE_EXPIRED' using errcode = 'P0001';
  end if;

  -- E4: the invite is for another email. Detail carries a masked hint, e.g. b***@x.com
  if v_email is distinct from v_invite.email then
    raise exception 'INVITE_EMAIL_MISMATCH' using errcode = 'P0001',
      detail = left(v_invite.email, 1) || '***@' || split_part(v_invite.email, '@', 2);
  end if;

  -- E5: already in this project -> mark the invite used
  if exists (
    select 1 from public.project_members
    where project_id = v_invite.project_id and user_id = v_uid
  ) then
    update public.invites
    set status = 'accepted', accepted_at = now(), accepted_by = v_uid
    where id = v_invite.id;
    return jsonb_build_object('project_id', v_invite.project_id, 'already_member', true);
  end if;

  -- I: link the account to the member row
  update public.project_members
  set user_id = v_uid
  where id = v_invite.member_id and user_id is null;
  if not found then
    raise exception 'MEMBER_ALREADY_JOINED' using errcode = 'P0001';
  end if;

  update public.invites
  set status = 'accepted', accepted_at = now(), accepted_by = v_uid
  where id = v_invite.id;

  return jsonb_build_object('project_id', v_invite.project_id, 'already_member', false);
end;
$$;

-- ---------------------------------------------------------------------------
-- set_member_role (2.9): leader promotes / demotes a co-lead
-- ---------------------------------------------------------------------------
create function public.set_member_role(
  p_project_id uuid,
  p_member_id uuid,
  p_role public.member_role
)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_caller_role public.member_role;
  v_target public.project_members%rowtype;
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;

  -- B: caller is the project leader
  select role into v_caller_role
  from public.project_members
  where project_id = p_project_id and user_id = v_uid;
  if not found then
    raise exception 'NOT_A_PROJECT_MEMBER' using errcode = 'P0001';
  end if;
  if v_caller_role <> 'leader' then
    raise exception 'LEADER_ONLY' using errcode = 'P0001';
  end if;

  if p_role is null or p_role not in ('member', 'co_lead') then
    raise exception 'INVALID_INPUT' using errcode = 'P0001',
      detail = 'role must be member or co_lead.';
  end if;

  -- C: target is in this project
  select * into v_target
  from public.project_members
  where id = p_member_id and project_id = p_project_id
  for update;
  if not found then
    raise exception 'MEMBER_NOT_FOUND' using errcode = 'P0001';
  end if;

  -- D, F, G
  if v_target.role = 'leader' then
    raise exception 'LEADER_ROLE_LOCKED' using errcode = 'P0001';
  end if;
  if v_target.user_id is null then
    raise exception 'MEMBER_NOT_JOINED' using errcode = 'P0001';
  end if;
  if v_target.role = p_role then
    return jsonb_build_object('member_id', v_target.id, 'role', v_target.role, 'changed', false);
  end if;

  update public.project_members set role = p_role where id = v_target.id;
  return jsonb_build_object('member_id', v_target.id, 'role', p_role, 'changed', true);
end;
$$;

-- Only logged-in users may call these (Supabase grants new public functions to anon by default).
revoke execute on function
  public.create_project(text, text, date, text, text),
  public.accept_invite(text),
  public.set_member_role(uuid, uuid, public.member_role)
from public, anon;

grant execute on function
  public.create_project(text, text, date, text, text),
  public.accept_invite(text),
  public.set_member_role(uuid, uuid, public.member_role)
to authenticated;
