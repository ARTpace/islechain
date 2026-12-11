"""WebGate 网关接入：进程控制、状态监测、WebUI 同源代理。

约定：WebGate（旧名 webai2api）由自身 Supervisor 常驻，本模块只做控制面和
透明代理，不接管它的 IPC 管道，不改写它的业务接口。
"""
import asyncio
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

# 目录名从 webai2api 改成了 WebGate；两个都探测，谁在就用谁，避免换机器/未改名时崩。
_GATEWAY_ROOTS = (r"H:/AI-Tools/WebGate", r"H:/AI-Tools/webai2api")


def _gateway_root() -> Path:
    for cand in _GATEWAY_ROOTS:
        if Path(cand).is_dir():
            return Path(cand)
    return Path(_GATEWAY_ROOTS[0])


ROOT = Path(os.environ.get("WEBAI2API_ROOT") or _gateway_root())
CONFIG_FILE = ROOT / "data" / "config.yaml"
SUPERVISOR = ROOT / "supervisor.js"
LOG_FILE = Path(os.environ.get("ISLECHAIN_LOG_DIR", r"H:/AI-Tools/islechain/logs")) / "webgate.log"

router = APIRouter(prefix="/api/webai2api", tags=["webai2api"])
proxy_router = APIRouter()

_PROCESS = None
_PROXY_CLIENT = None
_CONTROL_CLIENT = None
_CONTROL_CLIENT_TOKEN = None
_LAST_OK = None       # {"at": ts, "data": {...}} 最近一次探测成功，用于抑制假掉线
# 嵌入页有多个消费者（首屏鉴权、仪表盘、控制面）同时轮询 /admin/status，
# 而 islechain 事件循环会被宿主负载偶发卡住 7~17s。短 TTL 让并发请求复用结果。
_STATUS_CACHE = {"at": 0.0, "body": None, "status": 200}
_STATUS_TTL = 3.0
# 常驻守护：网关掉线（崩溃、被杀、机器重启后没起）时自动拉起，
# 让它像 ComfyUI 一样始终挂在后台。用户主动点「停止」则暂停守护。
_GUARD = {"enabled": True, "fails": 0, "hung": 0, "last_start": 0.0, "starting": False}
_START_LOCK = None


def _lock():
    global _START_LOCK
    if _START_LOCK is None:
        _START_LOCK = asyncio.Lock()
    return _START_LOCK
_HOP_HEADERS = {
    "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade", "content-length", "content-encoding",
}


def _config():
    port, token = 3005, ""
    try:
        text = CONFIG_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"port": port, "token": token, "base": f"http://127.0.0.1:{port}"}
    in_server = False
    server_text = []
    for line in text.splitlines():
        if line.strip().startswith("server:"):
            in_server = True
            continue
        if in_server and line and not line[0].isspace():
            break
        if in_server:
            server_text.append(line)
    block = "\n".join(server_text)
    m = re.search(r"^\s*port:\s*(\d+)", block, re.M)
    if m:
        port = int(m.group(1))
    m = re.search(r"^\s*auth:\s*['\"]?([^\s'\"#]+)", block, re.M)
    if m:
        token = m.group(1)
    return {"port": port, "token": token, "base": f"http://127.0.0.1:{port}"}


def _client(timeout=6.0):
    # httpx AsyncClient 在本机创建一次约 1.3 秒；每次状态轮询都新建会阻塞
    # islechain 的事件循环，进而让 WebUI 的 5 秒连接检测误判「后端连接断开」。
    global _CONTROL_CLIENT, _CONTROL_CLIENT_TOKEN
    cfg = _config()
    if _CONTROL_CLIENT is None or _CONTROL_CLIENT_TOKEN != cfg["token"]:
        headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg["token"] else {}
        _CONTROL_CLIENT = httpx.AsyncClient(timeout=8.0, trust_env=False, headers=headers)
        _CONTROL_CLIENT_TOKEN = cfg["token"]
    return _CONTROL_CLIENT


def _port_pid(port):
    try:
        import psutil
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr.port == port and conn.status == "LISTEN" and conn.pid:
                return conn.pid
    except Exception:
        pass
    if os.name == "nt":
        try:
            out = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], text=True, errors="replace")
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
                    pid = int(parts[4])
                    if pid > 0:
                        return pid
        except Exception:
            pass
    return None


async def _probe():
    cfg = _config()
    try:
        client = _client()
        resp = await client.get(cfg["base"] + "/admin/status")
        if resp.status_code == 200:
            return True, resp.json()
        return False, {"error": f"HTTP {resp.status_code}"}
    except Exception as exc:
        return False, {"error": str(exc)}


async def _probe_deep(timeout=25.0):
    """慢速探测：只在怀疑网关卡住时用，避免把「正在忙、只是慢」误判成挂死。"""
    cfg = _config()

    def _build():
        headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg["token"] else {}
        return httpx.AsyncClient(timeout=timeout, trust_env=False, headers=headers)

    try:
        client = await asyncio.to_thread(_build)   # 建 client 会阻塞事件循环，放到线程里
        try:
            resp = await client.get(cfg["base"] + "/admin/status")
            return resp.status_code == 200
        finally:
            await client.aclose()
    except Exception:
        return False


def _last_log_error(max_lines=60):
    """取网关日志里最后一条 [ERRO]，让前端能看到掉线的真实原因。"""
    try:
        if not LOG_FILE.is_file():
            return None
        size = LOG_FILE.stat().st_size
        with open(LOG_FILE, "rb") as fh:
            if size > 60_000:
                fh.seek(size - 60_000)
            text = fh.read().decode("utf-8", errors="replace")
        for line in reversed(text.splitlines()[-max_lines:]):
            if "[ERRO]" in line:
                return line.strip()
    except Exception:
        return None
    return None


@router.get("/status")
async def status():
    global _LAST_OK
    cfg = _config()
    reachable, data = await _probe()
    pid = await asyncio.to_thread(_port_pid, cfg["port"])
    stale = False
    if reachable:
        _LAST_OK = {"at": time.time(), "data": data if isinstance(data, dict) else {}}
    elif pid is not None and _LAST_OK and time.time() - _LAST_OK["at"] < 90:
        # 网关正在跑重任务，/admin/status 偶尔超过 8 秒没回；90 秒内有成功记录
        # 就不对外报"断线"，避免前端红一下又绿一下的假掉线。
        reachable, stale = True, True
        data = _LAST_OK["data"]
    result = {
        "running": reachable or pid is not None,
        "reachable": reachable,
        "stale": stale,
        "pid": pid,
        "port": cfg["port"],
        "base_url": cfg["base"],
        "process_pid": _PROCESS.pid if _PROCESS and _PROCESS.poll() is None else None,
    }
    if reachable and isinstance(data, dict):
        for key in ("status", "version", "uptime", "cpuUsage", "memoryUsage", "safeMode"):
            if key in data:
                result[key] = data[key]
    elif isinstance(data, dict):
        result["error"] = data.get("error")
    result["guard"] = {
        "enabled": _GUARD["enabled"], "fails": _GUARD["fails"],
        "hung": _GUARD["hung"], "lastStart": _GUARD["last_start"],
    }
    if not reachable:
        # 掉线时把日志里最后一条错误带出来，前端不用翻日志就知道为什么
        result["lastLogError"] = await asyncio.to_thread(_last_log_error)
    return result


@router.post("/start")
async def start():
    async with _lock():
        return await _start_unlocked()


async def _start_unlocked():
    cfg = _config()
    reachable, _ = await _probe()
    if reachable:
        return {"status": "already_running", "port": cfg["port"]}
    occupied = await asyncio.to_thread(_port_pid, cfg["port"])
    if occupied:
        raise HTTPException(status_code=409, detail=f"端口 {cfg['port']} 被其他进程占用: PID {occupied}")

    node = shutil.which("node")
    if not node:
        raise HTTPException(status_code=500, detail="未找到 node，请确认 Node 22 已加入 PATH")
    try:
        raw = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        major = int(raw.lstrip("v").split(".")[0])
    except Exception:
        major = 0
    if major < 22:
        raise HTTPException(status_code=500, detail=f"Node 版本过低: {raw or '未知'}，需要 22+（better-sqlite3 ABI 127）")
    if not SUPERVISOR.is_file():
        raise HTTPException(status_code=500, detail=f"未找到 {SUPERVISOR}")

    global _PROCESS
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG_FILE, "ab", buffering=0)
    # DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP：网关必须是独立进程，
    # islechain 重启、退出或被 taskkill /T 树杀时都不能带走它。
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        _PROCESS = subprocess.Popen(
            [node, str(SUPERVISOR)], cwd=str(ROOT), stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
        )
        # 立即脱离：不 join、不等回收，让它像 ComfyUI 一样自己常驻
        _GUARD["enabled"] = True
        _GUARD["last_start"] = time.time()
        log.close()
    except Exception as exc:
        log.close()
        raise HTTPException(status_code=500, detail=f"启动失败: {exc}")

    for _ in range(20):
        await asyncio.sleep(0.5)
        ok, _ = await _probe()
        if ok:
            return {"status": "started", "pid": _PROCESS.pid, "reachable": True}
        if _PROCESS.poll() is not None:
            raise HTTPException(status_code=500, detail=f"启动后退出，退出码 {_PROCESS.returncode}，查看日志 {LOG_FILE}")
    return {"status": "starting", "pid": _PROCESS.pid, "reachable": False, "log": str(LOG_FILE)}


def _kill_port(port):
    pid = _port_pid(port)
    if not pid:
        return []
    killed = []
    try:
        import psutil
        proc = psutil.Process(pid)
        targets = [p for p in proc.parents() if "supervisor.js" in " ".join(p.cmdline())]
        targets.append(proc)
        for item in targets:
            item.terminate()
            item.wait(timeout=5)
            killed.append(item.pid)
    except Exception:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
            killed.append(pid)
    return killed


@router.post("/restart")
async def restart():
    cfg = _config()
    try:
        client = _client()
        resp = await client.post(cfg["base"] + "/admin/restart", json={})
        if resp.status_code == 200:
            return {"status": "restarting", "detail": resp.json()}
    except Exception:
        pass
    # HTTP 不可达时退回本地进程级重启。
    killed = _kill_port(cfg["port"])
    await asyncio.sleep(1)
    result = await start()
    return {"status": "restarted_local", "killed": killed, "detail": result}


@router.post("/stop")
async def stop():
    cfg = _config()
    # 用户主动停止：暂停自动守护，否则 20 秒后又被拉起来
    _GUARD["enabled"] = False
    try:
        client = _client()
        resp = await client.post(cfg["base"] + "/admin/stop", json={})
        if resp.status_code == 200:
            return {"status": "stopping", "detail": resp.json()}
    except Exception:
        pass
    killed = _kill_port(cfg["port"])
    return {"status": "stopped_local" if killed else "not_running", "killed": killed}


@router.get("/logs")
async def logs(lines: int = 200, max_bytes: int = 300_000):
    if not LOG_FILE.is_file():
        return {"path": str(LOG_FILE), "content": "(暂无日志)"}
    size = LOG_FILE.stat().st_size
    with open(LOG_FILE, "rb") as fh:
        if size > max_bytes:
            fh.seek(size - max_bytes)
        data = fh.read()
    text = data.decode("utf-8", errors="replace")
    parts = text.splitlines()
    return {"path": str(LOG_FILE), "size": size, "content": "\n".join(parts[-lines:])}


def _proxy_client():
    # 复用连接，避免每次状态轮询都重建 AsyncClient（之前单次请求要 1~2.6 秒，
    # WebUI 的 5 秒连接检测会误判成「后端连接断开」）。
    global _PROXY_CLIENT
    if _PROXY_CLIENT is None:
        _PROXY_CLIENT = httpx.AsyncClient(
            timeout=60.0,
            trust_env=False,
            limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
        )
    return _PROXY_CLIENT


async def _proxy(request: Request, strip_prefix: str):
    cfg = _config()
    path = request.url.path
    if strip_prefix and path.startswith(strip_prefix):
        path = path[len(strip_prefix):] or "/"
    query = request.url.query
    # 状态查询短缓存：命中时直接返回，避免刷新页面时被事件循环抖动拖住首屏
    if request.method == "GET" and path == "/admin/status":
        now = time.monotonic()
        if _STATUS_CACHE["body"] is not None and now - _STATUS_CACHE["at"] < _STATUS_TTL:
            return Response(
                content=_STATUS_CACHE["body"],
                status_code=_STATUS_CACHE["status"],
                media_type="application/json",
            )
    target = cfg["base"] + path + (("?" + query) if query else "")

    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_HEADERS}
    headers["Host"] = request.headers.get("host", f"127.0.0.1:{cfg['port']}")
    # 嵌入页免登录：WebAI2API 的会话只存内存，重启即失效；这里由控制面统一补上
    # config.yaml 的 server.auth，覆盖浏览器里可能残留的旧会话 token。
    if cfg["token"] and (path.startswith("/admin") or path.startswith("/v1")):
        for key in [k for k in headers if k.lower() == "authorization"]:
            headers.pop(key, None)
        headers["Authorization"] = f"Bearer {cfg['token']}"
    body = await request.body()
    client = _proxy_client()
    try:
        resp = await client.request(request.method, target, headers=headers, content=body)
    except Exception as exc:
        # 网关刚重启时 keep-alive 复用旧连接会被拒绝，重建 client 重试一次
        global _PROXY_CLIENT
        _PROXY_CLIENT = None
        try:
            resp = await _proxy_client().request(request.method, target, headers=headers, content=body)
        except Exception as exc2:
            raise HTTPException(status_code=502, detail=f"WebAI2API 代理失败: {exc2}")

    out_headers = {
        k: v for k, v in resp.headers.items()
        if k.lower() not in _HOP_HEADERS and k.lower() not in ("set-cookie", "date", "server")
    }
    content = resp.content
    content_type = resp.headers.get("content-type", "")
    # WebGate 是 history 路由，刷新 /webai2api/tools/request 这类子路径时后端也返回 index.html，
    # 同样要改写资源前缀，否则子路由刷新后 JS/CSS 走根路径 404。
    if "text/html" in content_type and (strip_prefix or path == "/" or path.endswith("index.html")):
        text = content.decode("utf-8", errors="replace")
        text = (text.replace('src="/assets/', 'src="/webai2api/assets/')
                    .replace('href="/assets/', 'href="/webai2api/assets/')
                    .replace('href="/favicon.png"', 'href="/webai2api/favicon.png"'))
        # 主 JS 内容变了，加戳避免浏览器沿用缓存的旧版本。
        text = re.sub(
            r'(src|href)="/webai2api/assets/([^"?]+)"',
            lambda m: f'{m.group(1)}="/webai2api/assets/{m.group(2)}?v=proxy4"',
            text,
        )
        content = text.encode("utf-8")
    elif "javascript" in content_type or "text/css" in content_type:
        # Vite 的动态预加载把依赖拼成 "/" + "assets/xxx"，会落到 islechain 的
        # /assets 图片路由而 404。只改这一处拼接，动态 import 的相对路径不动。
        text = content.decode("utf-8", errors="replace")
        fixed = text.replace('return"/"+e', 'return"/webai2api/"+e')
        fixed = fixed.replace('"/assets/', '"/webai2api/assets/')
        if fixed != text:
            content = fixed.encode("utf-8")
    # 静态资源之前没有缓存头，浏览器每次刷新都要重新下载 1.5MB 主包；
    # HTML 里的 ?v=proxy3 是版本戳，前端更新时 bump 它即可失效。
    if content_type and any(t in content_type for t in ("javascript", "text/css", "image/")):
        out_headers["Cache-Control"] = "public, max-age=3600"
    if request.method == "GET" and path == "/admin/status" and resp.status_code == 200:
        _STATUS_CACHE.update(at=time.monotonic(), body=content, status=resp.status_code)
    return Response(content=content, status_code=resp.status_code, headers=out_headers, media_type=content_type or None)


@proxy_router.api_route("/admin/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_admin(request: Request, path: str):
    return await _proxy(request, "")


@proxy_router.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_v1(request: Request, path: str):
    return await _proxy(request, "")


@proxy_router.api_route("/webai2api", methods=["GET"])
async def proxy_webui_root(request: Request):
    return await _proxy(request, "/webai2api")


@proxy_router.api_route("/webai2api/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_webui(request: Request, path: str):
    return await _proxy(request, "/webai2api")


# --------------------------------------------------------------- 常驻守护循环
async def _guard_tick():
    """网关不可达就自动拉起；正在启动/用户已停止时不动。"""
    if not _GUARD["enabled"] or _GUARD["starting"]:
        return
    cfg = _config()
    ok, _ = await _probe()
    if ok:
        _GUARD["fails"] = 0
        _GUARD["hung"] = 0
        return
    pid = await asyncio.to_thread(_port_pid, cfg["port"])
    if pid is not None:
        # 端口还在监听但 HTTP 一直不通：可能是网关卡住（事件循环被浏览器任务堵死）。
        # 连续 12 次（约 120s）后用 25s 慢探测再确认一次，确认真挂了才强杀重拉，
        # 避免把"正在忙、只是慢"的网关误杀。
        _GUARD["fails"] = 0
        _GUARD["hung"] += 1
        if _GUARD["hung"] < 12:
            return
        if await _probe_deep():
            _GUARD["hung"] = 0
            return
        print(f"[webai2api] 端口 {cfg['port']} 有进程但 2 分钟无响应，判定挂死，强制重启")
        _GUARD["hung"] = 0
        _GUARD["last_start"] = 0.0          # 允许立刻重新拉起
        await asyncio.to_thread(_kill_port, cfg["port"])
        await asyncio.sleep(1)
    else:
        _GUARD["hung"] = 0
        _GUARD["fails"] += 1
        # 连续两次（约 20s）都没人监听才拉起，避开重启瞬间的竞态
        if _GUARD["fails"] < 2:
            return
        # Supervisor 还活着（子服务在自愈/在报配置错误）时先别叠一个，
        # 否则每次失败都多一个 supervisor，node 进程越堆越多。
        if _PROCESS is not None and _PROCESS.poll() is None:
            if time.time() - _GUARD["last_start"] < 180:
                return
            print("[webai2api] Supervisor 180s 未能起服务，回收后重拉")
            try:
                _PROCESS.terminate()
            except Exception:
                pass
            _GUARD["last_start"] = 0.0
        if time.time() - _GUARD["last_start"] < 60:
            return
    _GUARD["starting"] = True
    _GUARD["fails"] = 0
    try:
        print(f"[webai2api] 守护检测到网关掉线，自动拉起 (port {cfg['port']})")
        async with _lock():
            await _start_unlocked()
    except Exception as exc:
        print(f"[webai2api] 守护自动拉起失败: {exc}")
    finally:
        _GUARD["starting"] = False


async def guard_loop():
    """由 main.lifespan 启动；islechain 重启后会自动把网关带回运行态。"""
    await asyncio.sleep(8)
    while True:
        try:
            await _guard_tick()
        except Exception as exc:
            print(f"[webai2api] 守护循环异常: {exc}")
        await asyncio.sleep(10)
