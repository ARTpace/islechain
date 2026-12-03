"""Isolated integration coverage for Agent entry-point policy boundaries."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager, contextmanager
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.getcwd())

import httpx

from core import agent_runtime as canvas_agent, mcp_tools
from core.agent_contracts import PolicyContext, ToolCallStatus
from core.agent_runs import RunRecorder
from core.agent_store import AgentStore

mcp_routes = import_module("routers.mcp_tools")


SERVER_ID = "fixture"
META_TOOL_NAMES = frozenset({"list_capabilities", "get_capability", "call_capability", "job_status"})
TOOL_NAME = "write"
TOOL_ALIAS = mcp_tools.tool_alias(SERVER_ID, TOOL_NAME)


def make_tool_fixture(risk="mutating", parameters=None):
    schema = parameters or {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }
    session = object()
    tools = [{
        "type": "function",
        "function": {
            "name": TOOL_ALIAS,
            "description": "Isolated fake MCP tool",
            "parameters": schema,
        },
    }]
    calls = {TOOL_ALIAS: (session, TOOL_NAME, SERVER_ID, risk)}
    return tools, calls, session


def assistant_tool_call(arguments, call_id="call-1"):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": call_id,
            "type": "function",
            "function": {
                "name": TOOL_ALIAS,
                "arguments": json.dumps(arguments),
            },
        }],
    }


def final_message():
    return {"role": "assistant", "content": "完成。"}


@contextmanager
def model_transport(messages):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        index = len(requests) - 1
        if index >= len(messages):
            raise AssertionError("model received an unexpected extra request")
        return httpx.Response(200, json={
            "choices": [{"message": messages[index]}],
            "usage": {"total_tokens": 1},
        })

    original_client = httpx.AsyncClient
    with patch.object(
        canvas_agent.httpx,
        "AsyncClient",
        side_effect=lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    ):
        yield requests


class ServerAuthorizationTests(unittest.TestCase):
    def test_omitted_server_ids_use_enabled_role_defaults(self):
        role_scope = ["beta", "disabled", "alpha", "beta"]
        enabled = {"alpha", "beta", "other"}
        self.assertEqual(
            mcp_routes._authorized_server_ids(None, role_scope, enabled),
            ["beta", "alpha"],
        )

    def test_explicit_empty_server_ids_do_not_fall_back(self):
        self.assertEqual(
            mcp_routes._authorized_server_ids([], ["alpha"], {"alpha"}),
            [],
        )

    def test_requested_ids_are_filtered_deduplicated_and_capped(self):
        scope = [f"server-{index}" for index in range(10)]
        enabled = set(scope)
        self.assertEqual(
            mcp_routes._authorized_server_ids(None, scope + ["server-0"], enabled),
            scope[:8],
        )
        requested = ["outside", *reversed(scope), "server-9", "disabled"]
        self.assertEqual(
            mcp_routes._authorized_server_ids(requested, scope, enabled),
            list(reversed(scope))[:8],
        )


class SkillAllowlistTests(unittest.TestCase):
    def test_multiple_skills_intersect_and_empty_intersection_restricts(self):
        allowed, restrict = mcp_routes._skill_tool_allowlist([
            {"allowed_tools": ["read", "write"]},
            {"allowed_tools": ["write", "execute"]},
            {"allowed_tools": []},
            {},
        ])
        self.assertEqual(allowed, frozenset({"write"}))
        self.assertTrue(restrict)

        allowed, restrict = mcp_routes._skill_tool_allowlist([
            {"allowed_tools": ["read"]},
            {"allowed_tools": ["write"]},
        ])
        self.assertEqual(allowed, frozenset())
        self.assertTrue(restrict)

        allowed, restrict = mcp_routes._skill_tool_allowlist([{}, {"allowed_tools": []}])
        self.assertEqual(allowed, frozenset())
        self.assertFalse(restrict)


class IsolatedAgentTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory(prefix="islechain-agent-test-"))
        self.enterContext(patch.dict(os.environ, {"ART_CANVAS_HOME": self.home}))


class ContextCollectionTests(IsolatedAgentTestCase):
    async def test_unauthorized_resources_and_prompts_never_open_connections(self):
        resources = [
            mcp_routes.ResourceRef(server="blocked", uri="test://blocked-resource"),
            mcp_routes.ResourceRef(server="allowed", uri="test://allowed-resource"),
        ]
        prompts = [
            mcp_routes.PromptRef(server="blocked", name="blocked-prompt"),
            mcp_routes.PromptRef(server="allowed", name="greet", arguments={"topic": "safe"}),
        ]
        opened = []
        client = object()

        @asynccontextmanager
        async def pooled_session(server):
            opened.append(server)
            yield client

        read_resource = AsyncMock(return_value=[SimpleNamespace(text="resource text")])
        get_prompt = AsyncMock(return_value=[SimpleNamespace(
            role="user", content=SimpleNamespace(text="prompt text")
        )])
        with (
            patch.object(mcp_routes, "_server", side_effect=lambda server_id: server_id) as server_lookup,
            patch.object(mcp_routes.mcp_tools, "pooled_session", pooled_session),
            patch.object(mcp_routes.mcp_tools, "read_resource", read_resource),
            patch.object(mcp_routes.mcp_tools, "get_prompt", get_prompt),
        ):
            messages = await mcp_routes._collect_context(
                resources, prompts, frozenset({"allowed"})
            )

        self.assertEqual(opened, ["allowed", "allowed"])
        self.assertEqual(
            [item.args[0] for item in server_lookup.call_args_list],
            ["allowed", "allowed"],
        )
        read_resource.assert_awaited_once_with(client, "test://allowed-resource")
        get_prompt.assert_awaited_once_with(client, "greet", {"topic": "safe"})
        self.assertEqual(messages, [
            {"role": "user", "content": "[MCP 资源 allowed · test://allowed-resource]\nresource text"},
            {"role": "user", "content": "prompt text"},
        ])


class AgentModelPolicyTests(IsolatedAgentTestCase):
    async def _run(self, responses, context, *, tools, calls, approve=None):
        call_tool = AsyncMock(return_value=(json.dumps({"ok": True}), []))

        @asynccontextmanager
        async def fake_tool_pool(server_ids, on_error=None):
            yield list(tools), dict(calls)

        with (
            patch.object(canvas_agent, "tool_pool", fake_tool_pool),
            patch.object(canvas_agent, "_call_tool", call_tool),
            model_transport(responses) as requests,
        ):
            result = await canvas_agent.run_model(
                "https://model.test/v1",
                {},
                "test-model",
                [{"role": "user", "content": "执行隔离测试"}],
                [SERVER_ID],
                max_rounds=4,
                approve=approve,
                policy_context=context,
            )
        return result, requests, call_tool

    async def test_out_of_scope_tool_call_is_rejected_without_execution(self):
        tools, calls, _ = make_tool_fixture(risk="readonly")
        context = PolicyContext(
            owner="owner", entry="test", server_ids=frozenset({"other"})
        )
        approve = AsyncMock(return_value={"granted": True})
        result, _, call_tool = await self._run(
            [assistant_tool_call({}), final_message()],
            context,
            tools=tools,
            calls=calls,
            approve=approve,
        )
        self.assertEqual([item["status"] for item in result["trace"]], ["failed"])
        self.assertIn("未启用", result["trace"][0]["error"])
        call_tool.assert_not_awaited()
        approve.assert_not_awaited()

    async def test_out_of_scope_tool_is_removed_from_model_tools(self):
        tools, calls, _ = make_tool_fixture(risk="readonly")
        context = PolicyContext(
            owner="owner", entry="test", server_ids=frozenset({"other"})
        )
        _, requests, call_tool = await self._run(
            [final_message()], context, tools=tools, calls=calls
        )
        exposed = [
            tool["function"]["name"]
            for request in requests
            for tool in request.get("tools", [])
            # 能力元工具不绑定 MCP server，server scope 不该把它们一起隐藏
            if tool["function"]["name"] not in META_TOOL_NAMES
        ]
        self.assertEqual(exposed, [], "策略 server scope 之外的 MCP 工具仍暴露给模型")
        call_tool.assert_not_awaited()

    async def test_capability_meta_tools_reach_the_model(self):
        tools, calls, _ = make_tool_fixture(risk="readonly")
        context = PolicyContext(owner="owner", entry="test", server_ids=frozenset({SERVER_ID}))
        _, requests, _ = await self._run(
            [final_message()], context, tools=tools, calls=calls
        )
        exposed = {
            tool["function"]["name"]
            for request in requests
            for tool in request.get("tools", [])
        }
        self.assertTrue(
            META_TOOL_NAMES <= exposed,
            f"能力元工具未暴露给模型：{META_TOOL_NAMES - exposed}",
        )
        # 具体能力不常驻，只通过 list/get 按需展开
        self.assertNotIn("image_cutout", exposed)

    async def test_empty_restricted_allowlist_hides_mcp_tools(self):
        tools, calls, _ = make_tool_fixture(risk="readonly")
        context = PolicyContext(
            owner="owner",
            entry="test",
            server_ids=frozenset({SERVER_ID}),
            allowed_tools=frozenset(),
            restrict_tools=True,
        )
        _, requests, call_tool = await self._run(
            [final_message()], context, tools=tools, calls=calls
        )
        self.assertEqual(len(requests), 1)
        self.assertFalse(requests[0].get("tools"))
        call_tool.assert_not_awaited()

    async def test_approval_arguments_are_sanitized_but_handler_gets_original(self):
        parameters = {
            "type": "object",
            "properties": {
                "token": {"type": "string"},
                "payload": {"type": "string"},
                "note": {"type": "string"},
            },
            "required": ["token", "payload", "note"],
            "additionalProperties": False,
        }
        tools, calls, _ = make_tool_fixture(parameters=parameters)
        context = PolicyContext(
            owner="owner",
            entry="test",
            server_ids=frozenset({SERVER_ID}),
            allowed_tools=frozenset({TOOL_ALIAS}),
        )
        arguments = {
            "token": "private-test-token",
            "payload": "Bearer private-bearer",
            "note": "token=inline-secret",
        }
        asked = []

        async def approve(request):
            asked.append(request)
            return {"granted": True, "remember": False}

        result, _, call_tool = await self._run(
            [assistant_tool_call(arguments), final_message()],
            context,
            tools=tools,
            calls=calls,
            approve=approve,
        )
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0]["tool"], f"{SERVER_ID}/{TOOL_NAME}")
        self.assertEqual(asked[0]["arguments"], {
            "payload": "Bearer [隐藏]",
            "note": "token=[隐藏]",
        })
        displayed = json.dumps(asked[0]["arguments"], ensure_ascii=False)
        for secret in ("private-test-token", "private-bearer", "inline-secret"):
            self.assertNotIn(secret, displayed)
        self.assertEqual(call_tool.await_args.args[2], arguments)
        self.assertEqual(result["trace"][0]["status"], "completed")

    async def test_remembered_approval_skips_second_prompt_for_same_tool(self):
        parameters = {
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
            "additionalProperties": False,
        }
        tools, calls, _ = make_tool_fixture(parameters=parameters)
        context = PolicyContext(
            owner="owner",
            entry="test",
            server_ids=frozenset({SERVER_ID}),
            allowed_tools=frozenset({TOOL_ALIAS}),
        )
        approve = AsyncMock(return_value={"granted": True, "remember": True})
        result, _, call_tool = await self._run(
            [
                assistant_tool_call({"value": 1}, "call-1"),
                assistant_tool_call({"value": 2}, "call-2"),
                final_message(),
            ],
            context,
            tools=tools,
            calls=calls,
            approve=approve,
        )
        self.assertEqual(approve.await_count, 1)
        self.assertEqual(call_tool.await_count, 2)
        self.assertEqual(
            [item.args[2] for item in call_tool.await_args_list],
            [{"value": 1}, {"value": 2}],
        )
        self.assertEqual(result["remembered"], [f"{SERVER_ID}/{TOOL_NAME}"])
        self.assertEqual(
            [item["status"] for item in result["trace"]],
            ["completed", "completed"],
        )


class BuiltinRunRecordingTests(IsolatedAgentTestCase):
    async def test_dcc_dispatch_resumes_only_after_approval(self):
        schema = {"type": "object", "properties": {
            "jobId": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}},
        }, "required": ["jobId"], "additionalProperties": False}
        dispatch = AsyncMock(return_value={"items": []})
        dcc = SimpleNamespace(call=dispatch, tools=lambda: [{
            "type": "function", "function": {"name": "dcc_import_products", "parameters": schema},
        }])
        call = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "collect-1", "type": "function", "function": {
                "name": "dcc_import_products", "arguments": '{"jobId":"job-1","names":["sample.png"]}',
            },
        }]}
        snapshot = {"id": "canvas-1", "nodes": [], "connections": []}
        context = PolicyContext(owner="owner", entry="canvas")

        @asynccontextmanager
        async def empty_tool_pool(server_ids, on_error=None):
            yield [], {}

        store = AgentStore(Path(self.home) / "agent-runs")
        recorder = RunRecorder(store, store.create_run("owner", "canvas", run_id="dcc-run"))
        with (
            patch.object(canvas_agent, "tool_pool", empty_tool_pool),
            model_transport([call, final_message()]),
        ):
            kwargs = dict(snapshot=snapshot, policy_context=context, dcc=dcc, tool_recorder=recorder,
                          suspend_for_approval=True)
            pending = await canvas_agent.run_model("https://model.test/v1", {}, "test", [], [], **kwargs)
            approval = pending["approval_pause"]
            self.assertEqual(approval["details"]["tool"], "dcc_import_products")
            dispatch.assert_not_awaited()
            self.assertEqual(store.list_tool_calls("dcc-run", "owner"), [])
            checkpoint = {**approval["checkpoint"],
                          "decision": {"allow": True, "fingerprint": approval["fingerprint"]}}
            result = await canvas_agent.run_model("https://model.test/v1", {}, "test", [], [],
                                                  checkpoint=checkpoint, **kwargs)
            self.assertEqual(result["trace"][0]["status"], "completed")
            dispatch.assert_awaited_once_with("dcc_import_products", {"jobId": "job-1", "names": ["sample.png"]})
        calls = store.list_tool_calls("dcc-run", "owner")
        self.assertEqual([(row.operation_id, row.status) for row in calls],
                         [("collect-1", ToolCallStatus.CONFIRMED)])

    async def test_unity_model_call_persists_real_dispatch_boundary(self):
        store = AgentStore(Path(self.home) / "agent-runs")
        run = store.create_run("owner", "chat", run_id="unity-run")
        recorder = RunRecorder(store, run)
        arguments = {
            "instruction": "生成隔离测试地表",
            "regions": [{
                "slot": 0,
                "height": 0,
                "points": [[0, 0], [1, 0], [1, 1]],
            }],
        }
        tool_call = {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "unity-call-1",
                "type": "function",
                "function": {
                    "name": "unity_generate_ground",
                    "arguments": json.dumps(arguments),
                },
            }],
        }

        context = PolicyContext(owner="owner", entry="canvas")

        @asynccontextmanager
        async def empty_tool_pool(server_ids, on_error=None):
            yield [], {}

        for case, supplied, granted in (
            ("invalid", {**arguments, "regions": []}, True),
            ("denied", arguments, False),
            ("approved", arguments, True),
        ):
            with self.subTest(case=case):
                tool_call["tool_calls"][0]["function"]["arguments"] = json.dumps(supplied)
                approve = AsyncMock(return_value={"granted": granted})
                with (
                    patch.object(canvas_agent, "tool_pool", empty_tool_pool),
                    patch("core.uloop_ground.generate", return_value={"ok": True}) as generate,
                    model_transport([tool_call, final_message()]),
                ):
                    result = await canvas_agent.run_model(
                        "https://model.test/v1",
                        {},
                        "test-model",
                        [{"role": "user", "content": "生成隔离测试地表"}],
                        [],
                        snapshot={"id": "canvas-1", "nodes": [], "connections": []},
                        tool_recorder=recorder,
                        policy_context=context,
                        approve=approve,
                        max_rounds=2,
                    )

                self.assertEqual(result["text"], "完成。")
                if case == "approved":
                    generate.assert_called_once_with(arguments)
                    self.assertEqual(result["trace"][0]["status"], "completed")
                else:
                    generate.assert_not_called()
                    self.assertEqual(result["trace"][0]["status"], "denied")
                    self.assertEqual(store.list_tool_calls(run.run_id, "owner"), [])
                if case == "invalid":
                    approve.assert_not_awaited()
                else:
                    approve.assert_awaited_once()
                    self.assertEqual(approve.await_args.args[0]["arguments"], arguments)
        calls = store.list_tool_calls(run.run_id, "owner")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].tool_name, "unity_generate_ground")
        self.assertEqual(calls[0].operation_id, "unity-call-1")
        self.assertEqual(calls[0].step_id, "round-0")
        self.assertEqual(calls[0].status, ToolCallStatus.CONFIRMED)
        step = store.get_step(run.run_id, "round-0", "owner")
        self.assertEqual((step.index, step.kind), (0, "model"))
        self.assertEqual(
            [event["type"] for event in store.read_events(run.run_id, owner="owner")],
            ["tool_call_prepared", "tool_call_dispatched", "tool_call_finished"],
        )


if __name__ == "__main__":
    unittest.main()
