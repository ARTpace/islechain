import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


SCRIPT = r'''
import importlib
import os
import time
from pathlib import Path

home = Path(os.environ["ART_CANVAS_HOME"])
import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
core.user_paths.migrate_legacy_paths = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
from fastapi.testclient import TestClient
from routers.auth import hash_password

assert main.data_lifecycle_protected_paths() == []
main.CANVAS_TASKS["completed"] = {"status": "succeeded"}
assert main.data_lifecycle_protected_paths() == []
main.CANVAS_TASKS["active"] = {"status": "running"}
assert set(main.data_lifecycle_protected_paths()) == {
    str(Path(main.LOG_DIR)),
    str(Path(main.MEDIA_PREVIEW_DIR)),
}
main.CANVAS_TASKS.clear()
main._ACTIVE_COMFY_TASKS["active"] = {"backend": "127.0.0.1:8188"}
assert main.data_lifecycle_protected_paths()
main._ACTIVE_COMFY_TASKS.clear()
assert main.data_lifecycle_protected_paths() == []
import core.game_development_tasks as game_tasks
game_tasks.tasks.workers["active"] = object()
assert main.data_lifecycle_protected_paths()
game_tasks.tasks.workers.clear()
assert main.data_lifecycle_protected_paths() == []
main.CANVAS_TASKS["building"] = {"status": "building"}
assert main.data_lifecycle_protected_paths()
main.CANVAS_TASKS.clear()
cli_manager = importlib.import_module("routers.cli_manager")
cli_manager._TASKS["done"] = {"status": "done", "finalized": True, "proc": None}
assert main.data_lifecycle_protected_paths() == []
cli_manager._TASKS["verifying"] = {"status": "done", "finalized": False, "proc": None}
assert main.data_lifecycle_protected_paths()
cli_manager._TASKS.clear()
cli_manager._TASKS["broken"] = object()
try:
    main.data_lifecycle_protected_paths()
except RuntimeError:
    pass
else:
    raise AssertionError("malformed activity registry must fail closed")
cli_manager._TASKS.clear()
comfyui = importlib.import_module("routers.comfyui")
class RunningProcess:
    def poll(self):
        return None
process = RunningProcess()
comfyui._comfyui_process = process
comfyui._comfyui_launch = {"process": process}
assert main.data_lifecycle_protected_paths()
comfyui._comfyui_process = None
comfyui._comfyui_launch = None
assert main.data_lifecycle_protected_paths() == []
main.save_users({
    "admin": {"password": hash_password("admin-pass"), "is_admin": True, "token": "admin-token"},
    "user": {"password": hash_password("user-pass"), "is_admin": False, "token": "user-token"},
})
client = TestClient(main.app, base_url="http://127.0.0.1:7000")
admin = {"token": "admin-token"}
assert client.get("/api/data-lifecycle/plan", params={"categories": "logs"}).status_code == 401
assert client.get("/api/data-lifecycle/plan", params={"token": "user-token", "categories": "logs"}).status_code == 403
assert client.get("/api/data-lifecycle/plan", params={**admin, "categories": "logs"}, headers={"Origin": "https://evil.example"}).status_code == 403
client.cookies.set("xy_auth_token", "admin-token")
assert client.post("/api/data-lifecycle/cleanup", json={"categories": ["logs"]}, headers={"Origin": "http://127.0.0.1:7001"}).status_code == 403
original_activity_probe = main.data_lifecycle_protected_paths
def unavailable_activity():
    raise RuntimeError("activity registry unavailable")
main.data_lifecycle_protected_paths = unavailable_activity
assert client.get("/api/data-lifecycle/plan", params={**admin, "categories": "logs"}).status_code == 422
assert client.post("/api/data-lifecycle/cleanup", params=admin, json={"categories": ["logs"], "confirm": "CLEAN", "planId": "unused"}).status_code == 422
main.data_lifecycle_protected_paths = original_activity_probe

log = home / "logs" / "old.log"
log.parent.mkdir(parents=True, exist_ok=True)
log.write_text("old", encoding="utf-8")
timestamp = time.time() - 30 * 86400
os.utime(log, (timestamp, timestamp))
kept = home / "output" / "keep.txt"
kept.parent.mkdir(parents=True, exist_ok=True)
kept.write_text("generated", encoding="utf-8")
plan_response = client.get("/api/data-lifecycle/plan", params={**admin, "categories": "logs"})
assert plan_response.status_code == 200, plan_response.text
plan = plan_response.json()
assert plan["counts"]["files"] == 1 and plan["candidates"][0]["path"] == str(log)
dry_run = client.post("/api/data-lifecycle/cleanup", params=admin, json={"categories": ["logs"]})
assert dry_run.status_code == 200 and dry_run.json()["executed"] is False
assert log.exists()
wrong = client.post("/api/data-lifecycle/cleanup", params=admin, json={"categories": ["logs"], "confirm": "yes", "planId": plan["planId"]})
assert wrong.status_code == 422 and log.exists()
result = client.post("/api/data-lifecycle/cleanup", params=admin, json={"categories": ["logs"], "confirm": "CLEAN", "planId": plan["planId"]})
assert result.status_code == 200, result.text
assert result.json()["executed"] is True and result.json()["counts"]["files"] == 1
assert not log.exists() and kept.read_text(encoding="utf-8") == "generated"

lan = importlib.import_module("core.lan_sharing")
assert lan._host_only("/api/data-lifecycle/plan", "GET")
assert lan._host_only("/api/data-lifecycle/cleanup", "POST")
paths = main.app.openapi()["paths"]
assert "/api/data-lifecycle/plan" in paths and "/api/data-lifecycle/cleanup" in paths
print("DATA_LIFECYCLE_ROUTES_OK")
'''


class DataLifecycleRouteTests(unittest.TestCase):
    def test_local_admin_dry_run_and_confirmed_cleanup(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "run_data_lifecycle_routes.py"
            script.write_text(SCRIPT, encoding="utf-8")
            env = dict(os.environ)
            env["ART_CANVAS_HOME"] = str(Path(tmp) / "home")
            env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
            result = subprocess.run(
                [sys.executable, str(script)], cwd=str(root), env=env,
                capture_output=True, text=True, timeout=240,
            )
            self.assertIn("DATA_LIFECYCLE_ROUTES_OK", result.stdout,
                          (result.stdout[-4000:], result.stderr[-4000:]))


if __name__ == "__main__":
    unittest.main()
