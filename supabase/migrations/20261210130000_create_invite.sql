-- 3.3 / workflow 2.3 A: create an invite in ONE transaction.
-- Saves the email on the member, revokes the member's old pending invite and
-- inserts the new one. SECURITY INVOKER: it runs with the caller's rights, so the
-- RLS policies and column grants from 2.11 still decide what is allowed.
-- The raw token never reaches the database: the API sends only its SHA-256 hash.

create function public.create_invite(
  p_project_id uuid,
  p_member_id uuid,
  p_email text,
  p_token_hash text
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_uid uuid := (select auth.uid());
  v_email text := lower(trim(p_email));
  v_member public.project_members%rowtype;
  v_invite public.invites%rowtype;
begin
  if v_uid is null then
    raise exception 'AUTH_MISSING' using errcode = 'P0001';
  end if;

  -- B: caller is leader or co-lead (RLS would also block the writes below)
  if not exists (
    select 1 from public.project_members
    where project_id = p_project_id and user_id = v_uid and role in ('leader', 'co_lead')
  ) then
    raise exception 'EDITOR_ONLY' using errcode = 'P0001';
  end if;

  -- D: email format
  if v_email is null or v_email !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' or char_length(v_email) > 320 then
    raise exception 'INVALID_EMAIL' using errcode = 'P0001';
  end if;

  -- Lock the member row so two invites for the same member run one after the other.
  select * into v_member
  from public.project_members
  where id = p_member_id and project_id = p_project_id
  for update;
  if not found then
    raise exception 'MEMBER_NOT_FOUND' using errcode = 'P0001';
  end if;

  -- F: already linked to an account
  if v_member.user_id is not null then
    raise exception 'MEMBER_ALREADY_JOINED' using errcode = 'P0001';
  end if;

  -- G: email used by another member of this project (the unique index backs this up)
  if exists (
    select 1 from public.project_members
    where project_id = p_project_id and id <> p_member_id and lower(email) = v_email
  ) then
    raise exception 'EMAIL_IN_PROJECT' using errcode = 'P0001';
  end if;

  update public.project_members set email = v_email where id = p_member_id;

  -- H / I: inviting again replaces the old pending invite
  update public.invites
  set status = 'revoked'
  where member_id = p_member_id and status = 'pending';

  -- J: new invite, expires in 7 days (column default)
  insert into public.invites (project_id, member_id, email, token_hash, created_by)
  values (p_project_id, p_member_id, v_email, p_token_hash, v_uid)
  returning * into v_invite;

  return jsonb_build_object('invite_id', v_invite.id, 'expires_at', v_invite.expires_at);
end;
$$;

revoke execute on function public.create_invite(uuid, uuid, text, text) from public, anon;
grant execute on function public.create_invite(uuid, uuid, text, text) to authenticated;
