import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from core import workspace_files

ability_packs = import_module("routers.ability_packs")


class WorkspaceFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_paths_stay_inside_workspace(self):
        (self.root / "notes").mkdir()
        self.assertEqual(workspace_files.list_dir(".", root=self.root)["path"], ".")
        for bad in ("../outside.txt", "..\\outside.txt", "C:/Windows/win.ini", "/etc/passwd"):
            with self.assertRaises(ValueError):
                workspace_files._resolve(bad, root=self.root)

    def test_write_read_edit_roundtrip(self):
        saved = workspace_files.write_file("notes/brief.md", "第一行\n第二行\n", root=self.root)
        self.assertTrue(saved["created"])
        read = workspace_files.read_file("notes/brief.md", root=self.root)
        self.assertIn("2\t第二行", read["text"])
        workspace_files.edit_file("notes/brief.md", "第二行", "第二行（改）", root=self.root)
        self.assertIn("第二行（改）", (self.root / "notes/brief.md").read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            workspace_files.edit_file("notes/brief.md", "不存在", "x", root=self.root)

    def test_edit_refuses_ambiguous_text(self):
        workspace_files.write_file("dup.txt", "同一句\n同一句\n", root=self.root)
        with self.assertRaises(ValueError):
            workspace_files.edit_file("dup.txt", "同一句", "改", root=self.root)

    def test_glob_and_grep_skip_dependency_dirs(self):
        workspace_files.write_file("src/app.py", "def run():\n    return 1024\n", root=self.root)
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "dep.py").write_text("return 1024\n", encoding="utf-8")
        files = workspace_files.glob_files("**/*.py", root=self.root)["files"]
        self.assertEqual(files, ["src/app.py"])
        hits = workspace_files.grep_files("1024", "*.py", root=self.root)["hits"]
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0].startswith("src/app.py:2:"))

    def test_binary_and_unsupported_preview_are_rejected(self):
        (self.root / "tool.exe").write_bytes(b"MZ\x00\x00")
        with self.assertRaises(ValueError):
            workspace_files.read_file("tool.exe", root=self.root)
        (self.root / "page.html").write_text("<h1>hi</h1>", encoding="utf-8")
        self.assertIn("workspace-preview.html", workspace_files.preview_url("page.html", root=self.root)["url"])
        with self.assertRaises(ValueError):
            workspace_files.preview_url("tool.exe", root=self.root)


class WorkspaceMemoryToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_role_memory_write_and_forget(self):
        saved = ability_packs.add_role_memory("custom:tool", "用户喜欢先看结论", account=self.root)
        self.assertEqual(saved["saved"]["text"], "用户喜欢先看结论")
        again = ability_packs.add_role_memory("custom:tool", "用户喜欢先看结论", account=self.root)
        self.assertTrue(again.get("duplicate"))
        work = ability_packs.add_role_memory(
            "custom:tool", "出图默认 1024x1024，steps 28", track="work", kind="param",
            value="1024x1024, steps 28", account=self.root)["saved"]
        self.assertEqual(work["track"], "work")
        self.assertEqual(work["scope"], "image")
        forgotten = ability_packs.forget_role_memory("custom:tool", "1024", account=self.root)
        self.assertEqual(forgotten["disabled"], 1)
        entries = ability_packs.read_persona_facts(ability_packs.memory_path("custom:tool", self.root))
        self.assertFalse(entries[work["id"]]["enabled"])

    def test_memory_write_scrubs_secrets(self):
        saved = ability_packs.add_role_memory(
            "custom:scrub", "联系 test@example.com 或 13800138000", account=self.root)["saved"]
        self.assertNotIn("test@example.com", saved["text"])
        self.assertNotIn("13800138000", saved["text"])

    def test_global_rule_and_workdir_are_global(self):
        with patch.object(ability_packs, "_library_dir", return_value=self.root):
            first = ability_packs.add_global_rule("回答先给结论")["saved"]
            self.assertEqual(first["id"], "g-01")
            second = ability_packs.add_global_rule("不要长篇分节")["saved"]
            self.assertEqual(second["id"], "g-02")
            with self.assertRaises(ValueError):
                ability_packs.update_workdir(str(self.root / "missing"))
            saved = ability_packs.update_workdir(str(self.root))
            self.assertEqual(saved["workdir"], str(self.root))
            self.assertEqual(ability_packs.read_workspace_settings()["workdir"], str(self.root))

class PersonaToolDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        from core import checkpoints

        # 分发路径不传 root，快照会落到真实数据目录；测试里换到临时目录
        self._ck = patch.object(checkpoints, "root", lambda base_dir=None: self.root / "checkpoints")
        self._ck.start()

    def tearDown(self):
        self._ck.stop()
        self.tmp.cleanup()

    async def test_fs_tools_are_wired_into_persona_dispatch(self):
        from core.agent_runtime import _persona_tool_result
        with patch.object(workspace_files, "workspace_root", return_value=self.root):
            written = json.loads(await _persona_tool_result(
                "fs_write", {"path": "demo/a.txt", "content": "你好\n"}, {}, {}))
            self.assertTrue(written["created"])
            listed = json.loads(await _persona_tool_result("fs_list", {"path": "."}, {}, {}))
            self.assertIn("demo", [item["name"] for item in listed["items"]])

    async def test_only_captain_can_write_global_rules(self):
        from core.agent_runtime import _persona_tool_result
        from core.mcp_tools import MCPError

        with patch.object(ability_packs, "_library_dir", return_value=self.root):
            with self.assertRaises(MCPError) as denied:
                await _persona_tool_result(
                    "global_rule_write", {"text": "队员不许改全局"}, {"captain": False}, {})
            self.assertIn("只有主控", str(denied.exception))
            saved = json.loads(await _persona_tool_result(
                "global_rule_write", {"text": "主控写的规则"}, {"captain": True}, {}))
            self.assertEqual(saved["saved"]["text"], "主控写的规则")

    async def test_mutating_file_tool_needs_approval(self):
        from core.agent_runtime import _persona_tool_result
        from core.mcp_tools import MCPError

        asked = []

        async def deny(request):
            asked.append(request["tool"])
            return {"granted": False}

        with patch.object(workspace_files, "workspace_root", return_value=self.root):
            with self.assertRaises(MCPError):
                await _persona_tool_result(
                    "fs_write", {"path": "blocked.txt", "content": "x"}, {"persona_id": "custom:p"}, {}, approve=deny)
            self.assertFalse((self.root / "blocked.txt").exists())
            self.assertEqual(asked, ["fs_write"])

            async def allow(request):
                return {"granted": True, "remember": True}

            await _persona_tool_result(
                "fs_write", {"path": "ok.txt", "content": "x"}, {"persona_id": "custom:p"}, {}, approve=allow)
            self.assertTrue((self.root / "ok.txt").exists())

    def test_persona_update_only_accepts_human_fields(self):
        captured = {}

        def fake_save(item, updates):
            captured.update(updates)
            return {**item, **updates}

        item = {"id": "game:x", "name": "旧名", "prompt": "旧心性"}
        with patch.object(ability_packs, "resolve_persona", return_value=item), \
                patch.object(ability_packs, "_save_persona_edit", side_effect=fake_save):
            saved = ability_packs.update_persona_fields(
                "game:x", {"name": "新名", "trusted_tools": ["bash"], "server_ids": ["s1"]})
            self.assertEqual(saved["name"], "新名")
            self.assertEqual(set(captured), {"name"})
            with self.assertRaises(ValueError):
                ability_packs.update_persona_fields("game:x", {"trusted_tools": ["bash"]})

    def test_provider_options_hide_secrets(self):
        rows = [{"id": "freeapi", "name": "FreeAPI", "enabled": True,
                 "chat_models": ["m1", "m2"], "image_models": ["i1"],
                 "api_key": "sk-secret", "base_url": "http://127.0.0.1:31415"}]
        with patch.object(ability_packs._main, "load_api_providers", return_value=rows):
            data = ability_packs.provider_options()
        self.assertEqual(data["providers"][0]["chat_models"], ["m1", "m2"])
        self.assertNotIn("sk-secret", json.dumps(data))

    def test_model_preference_validates_and_saves(self):
        captured = {}

        def fake_save(item, updates):
            captured.update(updates)
            return {**item, **updates}

        with patch.object(ability_packs, "resolve_persona", return_value={"id": "game:x"}), \
                patch.object(ability_packs, "_preferred_model",
                             return_value={"provider": "freeapi", "model": "m1"}), \
                patch.object(ability_packs, "_save_persona_edit", side_effect=fake_save):
            ability_packs.set_model_preference("game:x", "chat", "freeapi", "m1")
        self.assertEqual(captured["preferred_chat_model"], {"provider": "freeapi", "model": "m1"})

        from fastapi import HTTPException

        with patch.object(ability_packs, "resolve_persona", return_value={"id": "game:x"}), \
                patch.object(ability_packs, "_preferred_model",
                             side_effect=HTTPException(422, "出图模型不在清单里")):
            with self.assertRaises(ValueError):
                ability_packs.set_model_preference("game:x", "image", "auto", "不存在")

    def test_mcp_toggle_only_flips_enabled(self):
        from types import SimpleNamespace
        from core import mcp_tools

        saved = {}

        def fake_save(value):
            saved.update(value)
            return SimpleNamespace(id=value["id"], enabled=value["enabled"])

        fake = [SimpleNamespace(id="s1", transport="http", enabled=True, enabledTools=["a"])]
        with patch.object(mcp_tools, "servers", return_value=fake), \
                patch.object(mcp_tools, "save_server", side_effect=fake_save):
            out = ability_packs.toggle_mcp_server("s1", False)
        self.assertEqual(saved, {"id": "s1", "enabled": False})
        self.assertFalse(out["enabled"])
        with patch.object(mcp_tools, "servers", return_value=fake):
            with self.assertRaises(ValueError):
                ability_packs.toggle_mcp_server("missing", True)

    def test_workspace_access_defaults_to_workspace_and_keeps_workdir(self):
        with patch.object(ability_packs, "_library_dir", return_value=self.root):
            self.assertEqual(ability_packs.read_workspace_settings()["access"], "workspace")
            ability_packs.write_workspace_settings(str(self.root), "full")
            self.assertEqual(ability_packs.read_workspace_settings()["access"], "full")
            # 只切档位不该把工作目录清空
            ability_packs.write_workspace_settings(None, "workspace")
            settings = ability_packs.read_workspace_settings()
            self.assertEqual(settings["workdir"], str(self.root))
            self.assertEqual(settings["access"], "workspace")
            ability_packs.write_workspace_settings("", "bogus")
            self.assertEqual(ability_packs.read_workspace_settings()["access"], "workspace")

    def test_absolute_paths_need_full_access(self):
        outside = self.root / "abs.txt"
        outside.write_text("x", encoding="utf-8")
        with patch("routers.ability_packs.access_level", return_value="workspace"):
            with self.assertRaises(ValueError):
                workspace_files.read_file(str(outside), root=None)
        with patch("routers.ability_packs.access_level", return_value="full"):
            data = workspace_files.read_file(str(outside), root=None)
            self.assertIn("x", data["text"])

    def test_shell_and_fetch_require_full_access(self):
        from core import terminal_tools

        with patch("routers.ability_packs.access_level", return_value="workspace"):
            with self.assertRaises(ValueError):
                terminal_tools.run_shell("echo hi")
            with self.assertRaises(ValueError):
                terminal_tools.fetch_url("https://example.com")

        with patch("routers.ability_packs.access_level", return_value="full"), \
                patch.object(workspace_files, "workspace_root", return_value=self.root):
            result = terminal_tools.run_shell("Write-Output isle-ok", timeout=60)
            self.assertEqual(result["exit_code"], 0)
            self.assertIn("isle-ok", result["stdout"])
            with self.assertRaises(ValueError):
                terminal_tools.fetch_url("file:///C:/Windows/win.ini")
