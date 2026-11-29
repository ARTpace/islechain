"""路由模块（自 main.py 拆出，2026-10-22 P1-3 继续拆分）

前缀: /api/restart
"""
import asyncio, os, sys
from fastapi import APIRouter


router = APIRouter()


@router.get('/api/ready')
async def backend_ready():
    import main as _main
    from fastapi.responses import JSONResponse
    return JSONResponse({'ready': True, 'boot_id': _main.APP_BOOT_ID}, headers={'Cache-Control': 'no-store'})


@router.post("/api/restart")
async def restart_server():
    """重启后端服务(同窗口)"""
    async def _restart():
        await asyncio.sleep(1)
        os.execv(sys.executable, [sys.executable] + sys.argv)
    asyncio.create_task(_restart())
    import main as _main
    return {"message": "restarting", "status": "ok", "boot_id": _main.APP_BOOT_ID}
