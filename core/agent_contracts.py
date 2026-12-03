"""Shared contracts for Agent policy, execution and persistence."""
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Protocol


class RiskLevel(str, Enum):
    READONLY = "readonly"
    MUTATING = "mutating"
    DANGEROUS = "dangerous"
    EXTERNAL_PAID = "external_paid"


class SideEffect(str, Enum):
    NONE = "none"
    REVERSIBLE = "reversible"
    IRREVERSIBLE = "irreversible"
    UNKNOWN = "unknown"


class ToolMode(str, Enum):
    ASK = "ask"
    PLAN = "plan"
    EXECUTE = "execute"
    VERIFY = "verify"


TOOL_MODE_INSTRUCTIONS = {
    ToolMode.ASK: "回答问题，可查阅资料。",
    ToolMode.PLAN: "仅制定方案，说明步骤和验收条件。",
    ToolMode.VERIFY: "仅检查现有结果，报告证据和未通过项。",
}


class RunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_INPUT = "needs_input"
    WAITING_APPROVAL = "needs_approval"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    WAITING_INPUT = "needs_input"
    WAITING_APPROVAL = "needs_approval"
    UNKNOWN = "unknown"


class ToolCallStatus(str, Enum):
    PREPARED = "prepared"
    DISPATCHED = "dispatched"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    DENIED = "denied"
    UNKNOWN = "unknown"


class ToolResultStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    DENIED = "denied"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"


ToolHandler = Callable[[dict[str, Any]], Any | Awaitable[Any]]


@dataclass(frozen=True)
class ToolDescriptor:
    name: str
    source: str
    schema: dict[str, Any]
    handler: ToolHandler
    risk: RiskLevel = RiskLevel.MUTATING
    side_effect: SideEffect = SideEffect.UNKNOWN
    scopes: frozenset[str] = field(default_factory=frozenset)
    modes: frozenset[ToolMode] = field(default_factory=lambda: frozenset({ToolMode.EXECUTE}))
    timeout_ms: int = 30000
    idempotency: str = "none"
    preconditions: tuple[str, ...] = ()
    postconditions: tuple[str, ...] = ()
    revision: str = "1"


@dataclass(frozen=True)
class PolicyContext:
    owner: str
    entry: str
    workspace_id: str = ""
    persona_id: str = ""
    allowed_tools: frozenset[str] = field(default_factory=frozenset)
    restrict_tools: bool = False
    server_ids: frozenset[str] = field(default_factory=frozenset)
    allowed_cli: frozenset[str] = field(default_factory=frozenset)
    skill_scopes: frozenset[str] = field(default_factory=frozenset)
    requested_server_ids: frozenset[str] = field(default_factory=frozenset)
    trusted_tools: frozenset[str] = field(default_factory=frozenset)
    granted_tools: frozenset[str] = field(default_factory=frozenset)
    mode: ToolMode = ToolMode.EXECUTE


@dataclass(frozen=True)
class Approval:
    approval_id: str
    run_id: str
    step_id: str
    owner: str
    tool_name: str
    tool_revision: str
    arguments_hash: str
    risk: RiskLevel
    expires_at: float
    granted: bool
    remember: bool = False
    consumed: bool = False
    created_at: float = 0.0
    decided_at: float = 0.0
    consumed_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["risk"] = self.risk.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Approval":
        data = dict(value)
        data["risk"] = RiskLevel(data["risk"])
        return cls(**data)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str
    code: str
    risk: RiskLevel
    requires_approval: bool


@dataclass
class ToolResult:
    status: ToolResultStatus = ToolResultStatus.COMPLETED
    summary: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    side_effect: SideEffect = SideEffect.UNKNOWN
    verification: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        value["side_effect"] = self.side_effect.value
        return value


class ToolCallRecorder(Protocol):
    def prepare(
        self,
        *,
        tool_name: str,
        tool_revision: str,
        arguments_hash: str,
        operation_id: str,
        step_id: str,
    ) -> str: ...

    def dispatched(self, call_id: str) -> None: ...

    def finish(self, call_id: str, result: ToolResult) -> None: ...


@dataclass(frozen=True)
class RunManifest:
    schema_version: int = 1
    run_id: str = ""
    owner: str = ""
    entry: str = ""
    request_fingerprint: str = ""
    status: RunStatus = RunStatus.QUEUED
    run_hash: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    published_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "RunManifest":
        data = dict(value)
        data["status"] = RunStatus(data.get("status", RunStatus.QUEUED.value))
        return cls(**data)


@dataclass
class RunRecord:
    run_id: str
    owner: str
    entry: str
    target: dict[str, Any] = field(default_factory=dict)
    status: RunStatus = RunStatus.QUEUED
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""
    cancel_reason: str = ""
    report: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "RunRecord":
        data = dict(value)
        data["status"] = RunStatus(data.get("status", RunStatus.QUEUED.value))
        return cls(**data)


@dataclass
class StepRecord:
    step_id: str
    run_id: str
    index: int
    kind: str
    status: StepStatus = StepStatus.PENDING
    input_summary: dict[str, Any] = field(default_factory=dict)
    output_summary: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""
    retry_count: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "StepRecord":
        data = dict(value)
        data["status"] = StepStatus(data.get("status", StepStatus.PENDING.value))
        return cls(**data)


@dataclass
class ToolCallRecord:
    call_id: str
    run_id: str
    step_id: str
    tool_name: str
    tool_revision: str
    arguments_hash: str
    operation_id: str
    status: ToolCallStatus = ToolCallStatus.PREPARED
    result_summary: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = self.status.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ToolCallRecord":
        data = dict(value)
        data["status"] = ToolCallStatus(data.get("status", ToolCallStatus.PREPARED.value))
        return cls(**data)
