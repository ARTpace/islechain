import unittest

from core.agent_contracts import (
    PolicyContext,
    PolicyDecision,
    RiskLevel,
    ToolDescriptor,
    ToolMode,
)
from core.agent_policy import PolicyEngine


def _handler(_arguments: dict[str, object]) -> None:
    return None


def make_tool(
    *,
    name: str = "files.read",
    source: str = "builtin",
    risk: RiskLevel = RiskLevel.READONLY,
    scopes: frozenset[str] = frozenset(),
    modes: frozenset[ToolMode] = frozenset({ToolMode.EXECUTE}),
) -> ToolDescriptor:
    return ToolDescriptor(
        name=name,
        source=source,
        schema={"type": "object", "properties": {}},
        handler=_handler,
        risk=risk,
        scopes=scopes,
        modes=modes,
    )


def make_context(**overrides: object) -> PolicyContext:
    values: dict[str, object] = {"owner": "owner-1", "entry": "cli"}
    values.update(overrides)
    return PolicyContext(**values)


class AgentPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = PolicyEngine()
        self.context = make_context()

    def assert_decision(
        self,
        decision: PolicyDecision,
        *,
        code: str,
        allowed: bool,
        approval: bool,
        risk: RiskLevel = RiskLevel.READONLY,
    ) -> None:
        self.assertIsInstance(decision, PolicyDecision)
        self.assertEqual(decision.code, code)
        self.assertEqual(decision.allowed, allowed)
        self.assertEqual(decision.requires_approval, approval)
        self.assertEqual(decision.risk, risk)
        self.assertTrue(decision.reason)

    def test_all_supported_sources_allow_readonly_tools(self) -> None:
        for source in ("builtin", "mcp", "cli", "skill", "browser", "plugin"):
            with self.subTest(source=source):
                decision = self.engine.evaluate(make_tool(source=source), self.context)
                self.assert_decision(
                    decision, code="allowed", allowed=True, approval=False
                )

    def test_empty_owner_and_entry_are_invalid_context(self) -> None:
        for field in ("owner", "entry"):
            for value in ("", " \t\n"):
                with self.subTest(field=field, value=value):
                    context = make_context(**{field: value})
                    decision = self.engine.evaluate(make_tool(), context)
                    self.assert_decision(
                        decision, code="invalid_context", allowed=False, approval=False
                    )

    def test_tool_mode_must_be_enabled_for_context_mode(self) -> None:
        plan_only = make_tool(modes=frozenset({ToolMode.PLAN}))
        decision = self.engine.evaluate(plan_only, self.context)
        self.assert_decision(
            decision, code="mode_not_allowed", allowed=False, approval=False
        )

        plan_context = make_context(mode=ToolMode.PLAN)
        decision = self.engine.evaluate(plan_only, plan_context)
        self.assert_decision(decision, code="allowed", allowed=True, approval=False)

    def test_unknown_source_is_denied(self) -> None:
        for source in ("unknown", "BUILTIN", ""):
            with self.subTest(source=source):
                decision = self.engine.evaluate(make_tool(source=source), self.context)
                self.assert_decision(
                    decision, code="unsupported_source", allowed=False, approval=False
                )

    def test_tool_scopes_intersect_the_effective_scope_union(self) -> None:
        tool = make_tool(scopes=frozenset({"capability:shared"}))
        for field in ("server_ids", "allowed_cli", "skill_scopes"):
            with self.subTest(field=field):
                context = make_context(**{field: frozenset({"capability:shared"})})
                decision = self.engine.evaluate(tool, context)
                self.assert_decision(
                    decision, code="allowed", allowed=True, approval=False
                )

    def test_nonintersecting_tool_scopes_are_denied(self) -> None:
        tool = make_tool(
            scopes=frozenset({"server:files", "cli:git:push", "skill:write"})
        )
        context = make_context(
            server_ids=frozenset({"server:other"}),
            allowed_cli=frozenset({"cli:git:status"}),
            skill_scopes=frozenset({"skill:read"}),
        )
        decision = self.engine.evaluate(tool, context)
        self.assert_decision(
            decision, code="scope_denied", allowed=False, approval=False
        )

    def test_cli_scope_must_match_allowed_cli(self) -> None:
        tool = make_tool(
            name="cli.git.status",
            source="cli",
            scopes=frozenset({"cli:git:status"}),
        )
        allowed_context = make_context(allowed_cli=frozenset({"cli:git:status"}))
        decision = self.engine.evaluate(tool, allowed_context)
        self.assert_decision(decision, code="allowed", allowed=True, approval=False)

        denied_context = make_context(allowed_cli=frozenset({"cli:git:push"}))
        decision = self.engine.evaluate(tool, denied_context)
        self.assert_decision(
            decision, code="scope_denied", allowed=False, approval=False
        )

    def test_allowed_tools_requires_an_exact_tool_name(self) -> None:
        name = "mcp.github.create_issue"
        tool = make_tool(
            name=name,
            source="mcp",
            scopes=frozenset({"server:github"}),
        )
        exact_context = make_context(
            server_ids=frozenset({"server:github"}),
            allowed_tools=frozenset({name}),
        )
        decision = self.engine.evaluate(tool, exact_context)
        self.assert_decision(decision, code="allowed", allowed=True, approval=False)

        for allowed_tools in (
            frozenset({"mcp.github.*"}),
            frozenset({"create_issue"}),
            frozenset({name.upper()}),
        ):
            with self.subTest(allowed_tools=allowed_tools):
                context = make_context(
                    server_ids=frozenset({"server:github"}),
                    allowed_tools=allowed_tools,
                )
                decision = self.engine.evaluate(tool, context)
                self.assert_decision(
                    decision, code="scope_denied", allowed=False, approval=False
                )

    def test_explicit_empty_tool_allowlist_denies_every_tool(self) -> None:
        tool = make_tool(scopes=frozenset({"server:github"}))
        context = make_context(
            server_ids=frozenset({"server:github"}),
            allowed_tools=frozenset(),
            restrict_tools=True,
        )
        decision = self.engine.evaluate(tool, context)
        self.assert_decision(
            decision, code="scope_denied", allowed=False, approval=False
        )

    def test_allowed_tools_cannot_expand_role_scope(self):
        name = "mcp.github.create_issue"
        tool = make_tool(
            name=name,
            source="mcp",
            scopes=frozenset({"server:github"}),
        )
        context = make_context(allowed_tools=frozenset({name}))
        decision = self.engine.evaluate(tool, context)
        self.assert_decision(
            decision, code="scope_denied", allowed=False, approval=False
        )

    def test_mcp_scope_must_intersect_nonempty_requested_servers(self) -> None:
        tool = make_tool(
            name="mcp.github.list_issues",
            source="mcp",
            scopes=frozenset({"server:github"}),
        )
        cases = (
            (frozenset(), "allowed"),
            (frozenset({"server:github"}), "allowed"),
            (frozenset({"server:other"}), "server_not_requested"),
            (frozenset({"server:other", "server:github"}), "allowed"),
        )
        for requested, expected_code in cases:
            with self.subTest(requested=requested):
                context = make_context(
                    server_ids=frozenset({"server:github"}),
                    requested_server_ids=requested,
                )
                decision = self.engine.evaluate(tool, context)
                self.assert_decision(
                    decision,
                    code=expected_code,
                    allowed=expected_code == "allowed",
                    approval=False,
                )

        no_scope = make_tool(name="mcp.github.list_issues", source="mcp")
        context = make_context(requested_server_ids=frozenset({"server:github"}))
        decision = self.engine.evaluate(no_scope, context)
        self.assert_decision(
            decision, code="server_not_requested", allowed=False, approval=False
        )

    def test_explicit_tool_grant_cannot_bypass_mcp_request_boundary(self) -> None:
        name = "mcp.github.create_issue"
        tool = make_tool(
            name=name,
            source="mcp",
            scopes=frozenset({"server:github"}),
        )
        denied_context = make_context(
            allowed_tools=frozenset({name}),
            requested_server_ids=frozenset({"server:other"}),
        )
        decision = self.engine.evaluate(tool, denied_context)
        self.assert_decision(
            decision, code="server_not_requested", allowed=False, approval=False
        )

        allowed_context = make_context(
            server_ids=frozenset({"server:github"}),
            allowed_tools=frozenset({name}),
            requested_server_ids=frozenset({"server:github"}),
        )
        decision = self.engine.evaluate(tool, allowed_context)
        self.assert_decision(decision, code="allowed", allowed=True, approval=False)

    def test_requested_servers_do_not_restrict_non_mcp_tools(self) -> None:
        tool = make_tool(scopes=frozenset({"server:github"}))
        context = make_context(
            server_ids=frozenset({"server:github"}),
            requested_server_ids=frozenset({"server:other"}),
        )
        decision = self.engine.evaluate(tool, context)
        self.assert_decision(decision, code="allowed", allowed=True, approval=False)

    def test_only_readonly_risk_avoids_approval(self) -> None:
        for risk in RiskLevel:
            with self.subTest(risk=risk):
                decision = self.engine.evaluate(make_tool(risk=risk), self.context)
                if risk == RiskLevel.READONLY:
                    self.assert_decision(
                        decision, code="allowed", allowed=True, approval=False, risk=risk
                    )
                else:
                    self.assert_decision(
                        decision,
                        code="approval_required",
                        allowed=True,
                        approval=True,
                        risk=risk,
                    )

    def test_trusted_and_granted_tools_do_not_change_policy(self) -> None:
        name = "mcp.github.create_issue"
        tool = make_tool(
            name=name,
            source="mcp",
            risk=RiskLevel.DANGEROUS,
            scopes=frozenset({"server:github"}),
        )
        reuse = frozenset({name})
        denied_context = make_context(
            trusted_tools=reuse,
            granted_tools=reuse,
        )
        decision = self.engine.evaluate(tool, denied_context)
        self.assert_decision(
            decision,
            code="scope_denied",
            allowed=False,
            approval=False,
            risk=RiskLevel.DANGEROUS,
        )

        approval_context = make_context(
            server_ids=frozenset({"server:github"}),
            trusted_tools=reuse,
            granted_tools=reuse,
        )
        decision = self.engine.evaluate(tool, approval_context)
        self.assert_decision(
            decision,
            code="approval_required",
            allowed=True,
            approval=True,
            risk=RiskLevel.DANGEROUS,
        )


if __name__ == "__main__":
    unittest.main()
