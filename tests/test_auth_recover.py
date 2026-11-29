"""忘记密码（本机自助重置）的接口测试。

放在子进程里跑：main 的用户数据目录由 ART_CANVAS_HOME 指到临时目录，
既不碰真实 users.json / accounts，也能稳定断言「本机 / 非本机」两条分支。
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = r'''
import os
from pathlib import Path

home = Path(os.environ["ART_CANVAS_HOME"])
import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
from fastapi.testclient import TestClient
import importlib
auth = importlib.import_module("routers.auth")   # routers/__init__.py 里的 auth 是 router 对象，不是模块
from routers.auth import hash_password

client = TestClient(main.app, base_url="http://127.0.0.1:7000")

main.save_users({
    "admin": {"password": hash_password("old-pass"), "is_admin": True, "token": "old-token"},
})

# 1) 本机不用恢复码也能重设
res = client.post("/api/auth/recover", json={"username": "admin", "new_password": "new-pass"})
assert res.status_code == 200, (res.status_code, res.text)
assert res.json()["created"] is False, res.text

# 2) 旧 token 立刻失效，新密码能登录
assert client.get("/api/auth/me", params={"token": "old-token"}).status_code == 401
login = client.post("/api/auth/login", json={"username": "admin", "password": "new-pass"})
assert login.status_code == 200, (login.status_code, login.text)
assert login.json()["is_admin"] is True

# 3) 账号不存在：重建；admin 这名字仍拿管理员权限
created = client.post("/api/auth/recover", json={"username": "fresh", "new_password": "p1"})
assert created.status_code == 200 and created.json()["created"] is True, created.text
assert created.json()["is_admin"] is False, created.text

# 4) 跨站 Origin 被拒（防 CSRF）
evil = client.post("/api/auth/recover", json={"username": "admin", "new_password": "hacked"},
                   headers={"Origin": "http://evil.example.com"})
assert evil.status_code == 403, (evil.status_code, evil.text)
assert client.post("/api/auth/login", json={"username": "admin", "password": "new-pass"}).status_code == 200

# 5) 同源 Origin 放行
same = client.post("/api/auth/recover", json={"username": "admin", "new_password": "again"},
                   headers={"Origin": "http://127.0.0.1:7000"})
assert same.status_code == 200, (same.status_code, same.text)

# 5.1 同主机但不同端口或协议仍是跨站
for origin in ("http://127.0.0.1:7001", "https://127.0.0.1:7000"):
    blocked = client.post("/api/auth/recover", json={"username": "admin", "new_password": "hacked"},
                          headers={"Origin": origin})
    assert blocked.status_code == 403, (origin, blocked.status_code, blocked.text)

# 6) 填了恢复码但码不对：403，密码不变
code = __import__("core.recovery", fromlist=["x"]).ensure_recovery_code()
bad = client.post("/api/auth/recover", json={"username": "admin", "new_password": "hacked", "code": "ZZZZ-ZZZZ"})
assert bad.status_code == 403, (bad.status_code, bad.text)
ok_code = client.post("/api/auth/recover", json={"username": "admin", "new_password": "coded", "code": code.lower()})
assert ok_code.status_code == 200, (ok_code.status_code, ok_code.text)

# 7) 非本机（局域网访客）：403，且 info 不暴露路径
auth_local = auth._is_local_request
auth._is_local_request = lambda request: False
try:
    blocked = client.post("/api/auth/recover", json={"username": "admin", "new_password": "x"})
    assert blocked.status_code == 403, (blocked.status_code, blocked.text)
    info = client.get("/api/auth/recover/info")
    assert info.json()["local"] is False and info.json()["code_file"] == "", info.text
finally:
    auth._is_local_request = auth_local

# 8) 本机 info 报告 local=True
info = client.get("/api/auth/recover/info")
assert info.status_code == 200 and info.json()["local"] is True, info.text

# 9) 最后密码是最后那次重置的值
assert client.post("/api/auth/login", json={"username": "admin", "password": "coded"}).status_code == 200

print("OK")
'''


class AuthRecoverTests(unittest.TestCase):
    def test_recover_flow(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'run_recover.py'
            script.write_text(SCRIPT, encoding='utf-8')
            env = dict(os.environ)
            env['ART_CANVAS_HOME'] = str(Path(tmp) / 'home')
            env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
            result = subprocess.run(
                [sys.executable, str(script)], cwd=str(root), env=env,
                capture_output=True, text=True, timeout=180,
            )
            self.assertIn('OK', result.stdout, (result.stdout[-3000:], result.stderr[-3000:]))


if __name__ == '__main__':
    unittest.main()
