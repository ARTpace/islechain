"""主机本机的用户数据备份、恢复与迁移冲突入口。"""
import zipfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

import main as _main
from core import user_backups
from core.user_paths import migration_conflicts, retry_migration
from routers.auth import _is_local_request, _same_origin

router = APIRouter()


def _require_local_admin(request: Request, token: str) -> None:
    if not _is_local_request(request):
        raise HTTPException(status_code=403, detail="只能在主机本机管理用户数据")
    if not _same_origin(request):
        raise HTTPException(status_code=403, detail="跨站请求被拒绝")
    token = _main.request_auth_token(request, token)
    if not token:
        raise HTTPException(status_code=401, detail="请先使用管理员账号登录")
    if not _main.is_admin_by_token(token):
        raise HTTPException(status_code=403, detail="仅管理员可管理用户数据")


def _run(operation):
    try:
        return operation()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except user_backups.BackupTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (user_backups.BackupError, ValueError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)[:300]) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="用户数据操作失败，请检查目录权限和磁盘空间") from exc


@router.get("/api/user-data/backups")
def backups(request: Request, token: str = ""):
    _require_local_admin(request, token)
    return {"backups": user_backups.list_backups(), "mode": "merge",
            "notice": "备份包含账号与接口密钥，请妥善保管；恢复只补缺失文件，不覆盖现有数据。"}


@router.post("/api/user-data/backups")
def create_backup(request: Request, token: str = ""):
    _require_local_admin(request, token)
    return _run(user_backups.create_backup)


@router.get("/api/user-data/backups/{name}")
def inspect_backup(name: str, request: Request, token: str = ""):
    _require_local_admin(request, token)
    return _run(lambda: user_backups.inspect_backup(name))


@router.get("/api/user-data/backups/{name}/download")
def download_backup(name: str, request: Request, token: str = ""):
    _require_local_admin(request, token)
    path = _run(lambda: user_backups.backup_path(name))
    return FileResponse(path, media_type="application/zip", filename=name)


@router.get("/api/user-data/backups/{name}/restore-plan")
def restore_plan(name: str, request: Request, token: str = ""):
    _require_local_admin(request, token)
    return _run(lambda: user_backups.plan_restore(name))


@router.post("/api/user-data/backups/{name}/restore")
def restore_backup(name: str, request: Request, token: str = ""):
    _require_local_admin(request, token)
    return _run(lambda: user_backups.restore_backup(name))


@router.get("/api/migrations/conflicts")
def conflicts(request: Request, module: str = "", token: str = ""):
    _require_local_admin(request, token)
    return _run(lambda: migration_conflicts(module or None))


@router.post("/api/migrations/{module}/retry")
def retry_conflict(module: str, request: Request, token: str = ""):
    _require_local_admin(request, token)
    return _run(lambda: retry_migration(module))
