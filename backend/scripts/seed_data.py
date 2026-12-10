"""Demo data shared by scripts/seed.py and the RLS integration tests."""

LEADER_EMAIL = "leader@planpilot.test"
CO_LEAD_EMAIL = "colead@planpilot.test"
MEMBER_EMAIL = "member@planpilot.test"
OUTSIDER_EMAIL = "outsider@planpilot.test"
UNJOINED_EMAIL = "huy@planpilot.test"

USERS = {
    LEADER_EMAIL: "Lan",
    CO_LEAD_EMAIL: "Cuong",
    MEMBER_EMAIL: "Minh",
    OUTSIDER_EMAIL: "Olivia",
}

PROJECT_NAME = "Demo: Student portal"

# Raw token of the demo invite for the not-yet-joined member (dev data only).
DEMO_INVITE_TOKEN = "demo-invite-token-for-huy"
