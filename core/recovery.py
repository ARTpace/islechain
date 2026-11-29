"""本机账号恢复码 —— 「忘记密码」的自助通道。

没有邮箱/短信，忘记密码只能靠本机凭证。恢复码在服务启动时生成，落在
用户数据目录（`<USER_DATA_DIR>/recovery-code.txt`，权限 0600），同时打印在
启动窗口。登录页填对恢复码就能给任意账号重设密码；账号不存在时顺手建回来
（账号数据目录 `accounts/<用户名>` 一直都在，只是用户表被覆盖过）。

安全边界：
- 恢复码只在主机文件系统里，局域网访客拿不到；
- 接口还额外要求请求来自本机直连（复用 `core.lan_sharing._is_local`），
  并把路径挂进 `_host_only`，就算恢复码泄漏，远端也调不通。
"""
import hmac
import os
import secrets
import threading

CODE_FILENAME = "recovery-code.txt"
# 去掉易混字符（0/O、1/I/L），读屏念出来也不会错
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
GROUPS = 2
GROUP_SIZE = 4

_LOCK = threading.Lock()


def recovery_code_path() -> str:
    """恢复码文件路径；按当前 USER_DATA_DIR 解析，方便测试改道。"""
    import main as _m
    return os.path.join(_m.USER_DATA_DIR, CODE_FILENAME)


def _normalize(value: str) -> str:
    return "".join(ch for ch in (value or "").upper() if ch in ALPHABET)


def ensure_recovery_code() -> str:
    """读现有恢复码；没有就生成一个写盘（0600）。返回带横杠的形式。"""
    path = recovery_code_path()
    with _LOCK:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                existing = _normalize(handle.read())
            if len(existing) >= GROUP_SIZE * GROUPS:
                return "-".join(
                    existing[i:i + GROUP_SIZE] for i in range(0, GROUP_SIZE * GROUPS, GROUP_SIZE)
                )
        except OSError:
            pass
        raw = "".join(secrets.choice(ALPHABET) for _ in range(GROUP_SIZE * GROUPS))
        code = "-".join(raw[i:i + GROUP_SIZE] for i in range(0, len(raw), GROUP_SIZE))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(code + "\n")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        return code


def verify_recovery_code(value: str) -> bool:
    """比对恢复码；大小写、空格、横杠都不敏感。"""
    stored = _normalize(ensure_recovery_code())
    supplied = _normalize(value)
    return bool(supplied) and hmac.compare_digest(supplied, stored)


def announce() -> str:
    """启动时打印用的一行文字（含文件位置，不含明文以外的额外信息）。"""
    code = ensure_recovery_code()
    return f"[auth] 忘记密码用的本机恢复码：{code}（也存于 {recovery_code_path()}）"
