"""Print a login token for a demo user, to try the API by hand (dev only).

Run from backend/:
    uv run python -m scripts.get_token            # leader (Lan)
    uv run python -m scripts.get_token member     # leader | colead | member | outsider

Paste the token into the Authorize box at http://127.0.0.1:8000/docs.
Tokens expire after about an hour: run the script again for a new one.
"""

import sys

from supabase import ClientOptions, create_client

from app.config import get_settings
from scripts.seed_data import CO_LEAD_EMAIL, LEADER_EMAIL, MEMBER_EMAIL, OUTSIDER_EMAIL

USERS = {
    "leader": LEADER_EMAIL,
    "colead": CO_LEAD_EMAIL,
    "member": MEMBER_EMAIL,
    "outsider": OUTSIDER_EMAIL,
}


def main() -> None:
    who = sys.argv[1] if len(sys.argv) > 1 else "leader"
    if who not in USERS:
        sys.exit(f"Unknown user {who!r}. Choose one of: {', '.join(USERS)}")
    s = get_settings()
    if not (s.supabase_url and s.supabase_publishable_key and s.seed_user_password):
        sys.exit("SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and SEED_USER_PASSWORD are needed in .env")

    client = create_client(
        s.supabase_url,
        s.supabase_publishable_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
    session = client.auth.sign_in_with_password(
        {"email": USERS[who], "password": s.seed_user_password}
    ).session
    print(f"# {who} ({USERS[who]}), valid for about 1 hour", file=sys.stderr)
    print(session.access_token)


if __name__ == "__main__":
    main()
