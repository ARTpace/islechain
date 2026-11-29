import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = r'''
import importlib
import os
from pathlib import Path

home = Path(os.environ["ART_CANVAS_HOME"])
import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
real_migrate = core.user_paths.migrate_legacy_paths
core.user_paths.migrate_legacy_paths = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
core.user_paths.migrate_legacy_paths = real_migrate
from fastapi.testclient import TestClient
from routers.auth import hash_password
from core import user_paths

main.save_users({
    "admin": {"password": hash_password("admin-pass"), "is_admin": True, "token": "admin-token"},
    "user": {"password": hash_password("user-pass"), "is_admin": False, "token": "user-token"},
})
client = TestClient(main.app, base_url="http://127.0.0.1:7000")
admin = {"token": "admin-token"}

assert client.get("/api/user-data/backups").status_code == 401
assert client.get("/api/user-data/backups", params={"token": "user-token"}).status_code == 403
assert client.post("/api/user-data/backups", params=admin, headers={"Origin": "https://evil.example"}).status_code == 403
client.cookies.set("xy_auth_token", "admin-token")
assert client.post("/api/user-data/backups", headers={"Origin": "http://127.0.0.1:7001"}).status_code == 403

(home / "output").mkdir(exist_ok=True)
(home / "output" / "keep.txt").write_text("stored", encoding="utf-8")
(home / "global_config.json").write_text("stored-config", encoding="utf-8")
created = client.post("/api/user-data/backups", params=admin)
assert created.status_code == 200, created.text
backup = created.json()
name = backup["name"]
assert backup["contentVerified"] is True and backup["containsSecrets"] is True
assert name in {item["name"] for item in client.get("/api/user-data/backups", params=admin).json()["backups"]}
assert client.get(f"/api/user-data/backups/{name}", params=admin).json()["contentVerified"] is True
assert client.get(f"/api/user-data/backups/{name}/download", params=admin).status_code == 200
assert client.get("/api/user-data/backups/%2e%2e%2fsecret.zip", params=admin).status_code in {404, 422}

(home / "global_config.json").write_text("user-config", encoding="utf-8")
(home / "output" / "keep.txt").unlink()
plan = client.get(f"/api/user-data/backups/{name}/restore-plan", params=admin)
assert plan.status_code == 200, plan.text
assert plan.json()["counts"]["new"] >= 1 and plan.json()["counts"]["conflict"] >= 1
restored = client.post(f"/api/user-data/backups/{name}/restore", params=admin)
assert restored.status_code == 200, restored.text
assert restored.json()["restored"] >= 1 and restored.json()["conflict"] >= 1
assert (home / "global_config.json").read_text(encoding="utf-8") == "user-config"
assert (home / "output" / "keep.txt").read_text(encoding="utf-8") == "stored"

source = home / "legacy-source.json"
source.write_text("legacy", encoding="utf-8")
destination = home / "migration-target.json"
destination.write_text("user", encoding="utf-8")
user_paths.migrate_legacy_paths("route-probe", [(source, destination)], home=home)
status = client.get("/api/migrations/conflicts", params=admin)
assert status.status_code == 200 and status.json()["total"] >= 1, status.text
destination.unlink()
retry = client.post("/api/migrations/route-probe/retry", params=admin)
assert retry.status_code == 200, retry.text
assert retry.json()["copied"] == ["migration-target.json"]
assert destination.read_text(encoding="utf-8") == "legacy"

module = importlib.import_module("routers.user_data")
original = module._is_local_request
module._is_local_request = lambda request: False
try:
    assert client.get("/api/user-data/backups", params=admin).status_code == 403
    assert client.get("/api/migrations/conflicts", params=admin).status_code == 403
finally:
    module._is_local_request = original

lan = importlib.import_module("core.lan_sharing")
assert lan._host_only("/api/user-data/backups", "GET")
assert lan._host_only("/api/migrations/conflicts", "GET")
paths = main.app.openapi()["paths"]
assert "/api/user-data/backups" in paths and "/api/migrations/conflicts" in paths
print("USER_DATA_ROUTES_OK")
'''


class UserDataRouteTests(unittest.TestCase):
    def test_local_admin_backup_restore_and_migration_routes(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "run_user_data_routes.py"
            script.write_text(SCRIPT, encoding="utf-8")
            env = dict(os.environ)
            env["ART_CANVAS_HOME"] = str(Path(tmp) / "home")
            env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
            result = subprocess.run(
                [sys.executable, str(script)], cwd=str(root), env=env,
                capture_output=True, text=True, timeout=240,
            )
            self.assertIn("USER_DATA_ROUTES_OK", result.stdout,
                          (result.stdout[-4000:], result.stderr[-4000:]))


if __name__ == "__main__":
    unittest.main()
