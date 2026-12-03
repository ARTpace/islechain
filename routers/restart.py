"""路由模块（自 main.py 拆出，2026-10-22 P1-3 继续拆分）

前缀: /api/restart
"""
import asyncio, os, sys
from fastapi import APIRouter
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse


router = APIRouter()
_restart_pending = False


async def _restart_after_response():
    await asyncio.sleep(0.3)
    os.execv(sys.executable, [sys.executable] + sys.argv)


@router.get('/api/ready')
async def backend_ready():
    import main as _main
    from fastapi.responses import JSONResponse
    return JSONResponse({'ready': True, 'boot_id': _main.APP_BOOT_ID}, headers={'Cache-Control': 'no-store'})


@router.post("/api/restart")
async def restart_server():
    """重启后端服务(同窗口)"""
    global _restart_pending
    import main as _main
    data = {"message": "restarting", "status": "ok", "boot_id": _main.APP_BOOT_ID}
    if _restart_pending:
        return JSONResponse(data)
    _restart_pending = True
    return JSONResponse(data, background=BackgroundTask(_restart_after_response))
