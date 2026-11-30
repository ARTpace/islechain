"""Pure authorization policy for Agent tool execution."""

from .agent_contracts import (
    PolicyContext,
    PolicyDecision,
    RiskLevel,
    ToolDescriptor,
    ToolMode,
)


_SUPPORTED_SOURCES = frozenset({"builtin", "mcp", "cli", "skill", "browser", "plugin"})
_CONTEXT_SCOPE_FIELDS = (
    "allowed_tools",
    "server_ids",
    "allowed_cli",
    "skill_scopes",
    "requested_server_ids",
)


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_string_set(value: object) -> bool:
    return isinstance(value, frozenset) and all(isinstance(item, str) for item in value)


def _valid_context(context: object) -> bool:
    return (
        isinstance(context, PolicyContext)
        and _has_text(context.owner)
        and _has_text(context.entry)
        and isinstance(context.restrict_tools, bool)
        and all(_is_string_set(getattr(context, name)) for name in _CONTEXT_SCOPE_FIELDS)
    )


def _denied(tool: object, code: str, reason: str) -> PolicyDecision:
    risk = (
        tool.risk
        if isinstance(tool, ToolDescriptor) and isinstance(tool.risk, RiskLevel)
        else RiskLevel.DANGEROUS
    )
    return PolicyDecision(
        allowed=False,
        reason=reason,
        code=code,
        risk=risk,
        requires_approval=False,
    )


class PolicyEngine:
    """Evaluate permissions without consuming or reusing approval records."""

    def evaluate(self, tool: ToolDescriptor, context: PolicyContext) -> PolicyDecision:
        if not _valid_context(context):
            return _denied(tool, "invalid_context", "owner and entry are required")

        if (
            not isinstance(tool, ToolDescriptor)
            or not _has_text(tool.name)
            or not _is_string_set(tool.scopes)
            or not isinstance(tool.risk, RiskLevel)
        ):
            return _denied(tool, "invalid_context", "invalid tool descriptor or context")

        if (
            not isinstance(context.mode, ToolMode)
            or not isinstance(tool.modes, frozenset)
            or any(not isinstance(mode, ToolMode) for mode in tool.modes)
            or context.mode not in tool.modes
        ):
            return _denied(tool, "mode_not_allowed", "tool mode is not allowed")

        if not isinstance(tool.source, str) or tool.source not in _SUPPORTED_SOURCES:
            return _denied(tool, "unsupported_source", "tool source is unsupported")

        # An explicit tool grant cannot bypass the request's MCP server boundary.
        if (
            tool.source == "mcp"
            and context.requested_server_ids
            and not (tool.scopes & context.requested_server_ids)
        ):
            return _denied(
                tool,
                "server_not_requested",
                "MCP tool scope was not requested",
            )

        effective_scopes = context.server_ids | context.allowed_cli | context.skill_scopes
        if (context.restrict_tools or context.allowed_tools) and tool.name not in context.allowed_tools:
            return _denied(
                tool,
                "scope_denied",
                "tool is not in the effective tool allowlist",
            )
        if tool.scopes and not (tool.scopes & effective_scopes):
            return _denied(
                tool,
                "scope_denied",
                "tool scopes do not intersect effective scopes",
            )

        # trusted_tools and granted_tools deliberately do not affect this decision.
        if tool.risk == RiskLevel.READONLY:
            return PolicyDecision(
                allowed=True,
                reason="readonly tool is allowed",
                code="allowed",
                risk=tool.risk,
                requires_approval=False,
            )

        return PolicyDecision(
            allowed=True,
            reason="tool requires approval",
            code="approval_required",
            risk=tool.risk,
            requires_approval=True,
        )
