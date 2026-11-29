"""主机本机的数据生命周期预览与显式确认清理。"""
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

import main as _main
from core import data_lifecycle
from routers.user_data import _require_local_admin, _run

router = APIRouter()


class CleanupRequest(BaseModel):
    confirm: str = Field(default="", max_length=16)
    planId: str = Field(default="", max_length=64)
    categories: list[str] | None = Field(default=None, max_length=len(data_lifecycle.POLICIES))


@router.get("/api/data-lifecycle/plan")
def cleanup_plan(request: Request, token: str = "",
                 categories: list[str] | None = Query(default=None)):
    _require_local_admin(request, token)
    return _run(lambda: data_lifecycle.plan_cleanup(
        categories=categories,
        protected_paths=_main.data_lifecycle_protected_paths,
    ))


@router.post("/api/data-lifecycle/cleanup")
def cleanup(request: Request, payload: CleanupRequest | None = None):
    _require_local_admin(request, "")
    payload = payload or CleanupRequest()
    return _run(lambda: data_lifecycle.cleanup(
        categories=payload.categories,
        confirm=payload.confirm,
        plan_id=payload.planId,
        protected_paths=_main.data_lifecycle_protected_paths,
    ))
