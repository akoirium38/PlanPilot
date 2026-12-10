"""All /api/v1 routes. Each feature adds its router here."""

from fastapi import APIRouter

from app.api.v1 import health, invites, me, members, plans, projects

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(projects.router)
api_router.include_router(invites.router)
api_router.include_router(members.router)
api_router.include_router(plans.router)
