# IsleChain Agent 运行时治理与闭环开发文档

> 状态：阶段 0/1 基础能力及部分 MCP 入口已实施；阶段 2 的画布持久运行、查询、显式停止与基础恢复检查已闭环。实际续跑、统一验收、全入口迁移和多 Agent 编排尚未完成。
> 更新日期：2026-11-30。
> 目标读者：负责 Agent、MCP/CLI、画布助手、角色试聊和桌面端集成的开发者。
> 范围：补充 [Agent 引擎开发方案](node-agent-engine-plan.md) 中尚未落地的运行时治理能力，不替代该方案，也不重复定义角色、技能和角色卡格式。

## 1. 背景与目标

IsleChain 已经具备模型工具循环、画布候选、MCP/CLI、审批、角色技能、记忆、定时任务和外部渠道。当前主要问题不是工具数量不足，而是不同入口各自实现权限与执行逻辑，运行状态依赖单次请求，工具返回成功后缺少统一的真实结果验证。

本方案要建设一条共享的 Agent 运行时链路，使普通对话、角色试聊、画布助手、小队委派和后台任务遵守同一套规则：

1. 每次工具调用都经过统一的权限、风险、审批和审计边界。
2. 每次任务都有稳定的 `run_id`、步骤状态、检查点和恢复策略。
3. 每次写操作都尽可能具备幂等标识；无法确认副作用时不自动重放。
4. 每次“完成”都有操作后观察和验收证据，而不只依赖模型自述。
5. 每次运行都可以回放关键事件、定位失败、统计成功率和成本。
6. 所有运行数据遵守现有用户数据、缓存和临时目录分层，不写入项目源码目录。

### 1.1 非目标

- 不引入新的通用 Agent 框架、消息队列或数据库作为首版前置依赖。
- 不把 MCP 服务信任、角色信任或技能装配等同于操作系统级权限。
- 不承诺任意第三方工具可回滚；外部副作用必须显式记录不确定性。
- 不自动恢复按账号隔离角色记忆。当前角色全局共享是既有设计，账号隔离需要单独决策。
- 不在本文阶段直接实现新的界面视觉；涉及界面时先遵守 `AGENTS.md` 和 `docs/ui-design-rules.md`。

## 2. 现状、已落地基础与剩余缺口

以下结论来自 2026-11-30 的代码与离线回归核对。“已实施”表示对应基础能力已经存在并通过聚焦测试，不代表所有入口已完成生产接线或端到端验收。

| 领域 | 已落地实现 | 剩余缺口 |
| --- | --- | --- |
| 工具循环 | [core/canvas_agent.py](../core/canvas_agent.py) 在传入 `policy_context` 时通过 ToolGateway 校验并执行 MCP 工具；画布循环已由 RunManager 持久记录 | 普通聊天、试聊等循环尚未全部迁移；内置 trace 尚未与 AgentStore 事件统一 |
| MCP 权限 | 画布、普通聊天、角色试聊和小队委派已接入服务范围交集、技能工具交集与工具可见性过滤 | 定时任务、外部渠道和全部内置/CLI 工具尚未统一接入；运行时权限快照与撤销联动仍需完善 |
| CLI 权限 | 角色 `allowed_cli` 已进入策略上下文和 scope 交集 | CLI 执行尚未全部经过 ToolGateway，也缺少统一的工具级审批与审计 |
| 跨入口一致性 | 画布、聊天、试聊和游戏工程候选的 MCP 调用已经使用同一网关；普通聊天默认不启用工具 | 游戏工程候选之外的写入口尚无统一审批体验；Blender 专用工具仍走既有专用边界 |
| 长任务 | [core/agent_store.py](../core/agent_store.py) 与 [core/agent_runs.py](../core/agent_runs.py) 已接入画布生产循环，提供 owner 隔离、幂等提交、原子记录、事件游标、取消和恢复安全检查 | 不开放实际 resume 执行；聊天和试聊尚未改为持久运行句柄，刷新后不自动重连 |
| 执行后验证 | ToolDescriptor 已能声明前置/后置条件 | 尚无以证据决定成功终态的通用 Verification 模块 |
| 多 Agent | 小队委派已经执行父/子权限交集 | 尚无持久父子运行、依赖图、并行预算、事件去重和循环熔断 |
| 记忆 | 角色记忆、固定、停用、去重和关键词召回已存在 | 角色记忆仍全局共享；项目命名空间、语义索引和索引失效未实施 |
| 数据分层 | 运行与审批存储按 owner 哈希写入用户数据根目录 | 默认保留期、证据上限和自动清理尚未接入存储实现 |

现有 MCP 文档已经明确：动态裁剪内置工具、可恢复的持久任务状态和工具级权限覆盖属于后续迭代，见 [MCP 工具与画布 AI 助手](mcp-canvas-assistant.md)。本文将这些后续项收敛为共享运行时设计；阶段 0/1 已完成的代码与剩余阶段必须分别验收，不能用基础模块测试代替完整闭环验收。

## 3. 设计原则

### 3.1 权限是服务端最终裁决

客户端可以表达“希望使用哪些服务”，但不能通过传入服务 ID 扩大角色或账号权限。所有选择都视为请求，服务端计算最终可用集合。

### 3.2 默认拒绝，未知即危险

- 工具未注册、schema 不匹配、服务已停用、角色 scope 不包含时，拒绝执行。
- MCP 未提供风险注解时按写操作处理。
- 审批记录缺失、过期、已使用、参数哈希不匹配时，拒绝执行。
- 活动状态无法确认时，不自动重试写操作。

### 3.3 状态先落盘，再产生副作用

写工具执行前先记录步骤和幂等键。进程在“已派发、结果未知”状态退出时，只能通过适配器的只读查询确认结果；无法确认则进入 `needs_input`，不盲目重放。

### 3.4 完成必须有证据

模型输出“完成”不是终态。只有声明的前置条件、操作后检查和用户验收标准均满足，运行才可标记为 `succeeded`。未验证的部分必须列入 `unverified`。

### 3.5 复用现有工程能力

继续使用 FastAPI、httpx、现有模型渠道、MCP SDK、原子 JSON 写入和用户路径基础设施。首版采用单主机、单进程执行；多进程调度和分布式队列不在范围内。

## 4. 目标架构

```mermaid
flowchart LR
    UI[通用对话 / 角色试聊 / 画布助手 / 小队] --> API[Agent API]
    API --> RM[RunManager]
    RM --> CTX[ContextBuilder]
    CTX --> MODEL[ModelRunner]
    MODEL --> GATE[ToolGateway]
    GATE --> POLICY[PolicyEngine]
    POLICY --> APPROVAL[ApprovalStore]
    GATE --> ADAPTER[内置 / MCP / CLI / 浏览器适配器]
    ADAPTER --> OBS[Observation / Verification]
    OBS --> MODEL
    RM --> STORE[(RunStore / TraceStore)]
    GATE --> STORE
    OBS --> STORE
```

### 4.1 模块与实施状态

模块名和职责按下表固定。后续实现优先扩展现有模块，只有职责确实独立时才新建文件。

| 模块 | 位置 | 职责 | 当前状态 |
| --- | --- | --- | --- |
| Agent 共享契约 | `core/agent_contracts.py` | 枚举、ToolDescriptor、PolicyContext、审批与运行记录类型 | 已实施 |
| Agent 运行管理 | `core/agent_runs.py` | 创建、查询、取消、恢复运行；状态机；步骤调度；工具派发与结果持久化；有界脱敏报告 | 画布闭环已实施；实际续跑未开放 |
| 工具注册与执行 | `core/agent_tools.py` | ToolGateway、schema 校验、审批执行、超时与审计；handler 异常只落固定安全摘要 | 已实施 |
| 权限裁决 | `core/agent_policy.py` | 账号、角色、技能、工作区和单次授权合并；风险分级 | 已实施 |
| 审批存储 | `core/agent_approvals.py` | 审批创建、绑定、过期、单次消费和审计 | 已实施基础版；画布审批仍为内存态 |
| 观察与验收 | `core/agent_verification.py` | 前置/后置条件、浏览器观察、证据和未验证项 | 未实施 |
| 运行与事件存储 | `core/agent_store.py` | 原子记录、事件游标、恢复和导出 | 已实施并接入画布生产循环 |
| Agent API | `routers/agent_runs.py` | 运行、事件、取消、恢复检查和报告接口；取消响应的画布指纹匹配 | 已实施；独立创建、续跑和补充输入未开放 |
| 上下文构建 | 扩展现有 `core/persona_runtime.py` | 输出角色、技能、记忆和工具能力快照，不在执行中重复读取配置 | 部分复用 |
| 模型执行 | 重构现有 `core/canvas_agent.py` | 模型交互、画布候选和工具请求；MCP 走 ToolGateway，所选内置副作用工具先持久化派发状态 | MCP 分支与内置派发记录已接入 |

2026-11-30 阶段 2 验证基线：sidecar Python 下 17 个聚焦 `unittest` 模块共执行 238 项，236 项通过、2 项因当前账户不能创建符号链接而跳过；源码 Python 下数据布局测试 1 项通过。前端语法、会话状态和画布端口检查通过；388 个 Git 可见 Python 源码文件编译通过，临时用户根目录下导入成功并生成 OpenAPI（98 个顶层路由、660 个操作），运行路径均未落到源码树。OpenAPI 仍报告既有重复 Operation ID 警告，本轮未扩大范围修复。浏览器验收直接使用当前源码树的静态资源与模拟 API，覆盖完整审批参数、停止成功竞态、断线/刷新后台入口、失败重试、画布变化失效和实际采用；不覆盖真实模型、付费工具、真实账号或生产后端端到端流程。

### 4.2 一次运行的标准流程

1. API 校验账号、入口、目标资源和 `Idempotency-Key`，创建 `queued` 运行。
2. RunManager 固定角色、技能、模型、工具目录和工作区配置快照。
3. ContextBuilder 生成有长度预算的系统上下文和能力清单。
4. ModelRunner 产生文本或工具调用请求。
5. ToolGateway 校验工具、参数、scope、风险和审批。
6. 适配器执行；执行前记录幂等状态，执行后记录结果摘要。
7. Verification 根据工具声明的前置/后置条件进行观察。
8. 成功则进入下一步；失败则把结构化证据交回模型，在预算内修正。
9. 达到目标、预算耗尽或需要人工输入时进入终态或等待态。
10. TraceStore 保存可回放事件，API 返回运行报告。

## 5. ToolGateway：统一工具权限与执行

MCP 基础链路已经实施：入口先计算 `PolicyContext`，网关再执行 schema、范围、风险和审批校验。当前尚未迁移的专用工具不能仅凭本文存在就视为已受网关保护；阶段 1 的完整验收仍需逐个入口列出覆盖矩阵。

### 5.1 ToolDescriptor

每个工具必须注册一份稳定描述：

| 字段 | 说明 |
| --- | --- |
| `name` | 稳定名称，例如 `mcp.<server>.<tool>` |
| `source` | `builtin`、`mcp`、`cli`、`skill`、`browser`、`plugin` |
| `schema` | OpenAI function calling 兼容 schema |
| `handler` | 服务端执行函数；模型不能直接提供 handler |
| `risk` | `readonly`、`mutating`、`dangerous`、`external_paid` |
| `side_effect` | `none`、`reversible`、`irreversible`、`unknown` |
| `scope` | 所需角色、技能、工作区或服务能力 |
| `modes` | `ask`、`plan`、`execute`、`verify` |
| `timeout_ms` | 单次执行上限 |
| `idempotency` | `none`、`keyed`、`queryable` |
| `preconditions` | 执行前必须满足的条件 |
| `postconditions` | 执行后用于验证的条件 |
| `revision` | 工具实现或外部 schema 的版本 |

### 5.2 权限裁决顺序

最终权限按以下顺序计算，严格取交集：

1. 平台硬限制：本机访问、账号状态、目标资源归属。
2. 账号或工作区策略：允许的服务、目录、命令和付费操作。
3. 角色 `server_ids` 与 `allowed_cli`。
4. 当前技能 `requires_packs`、`allowed_tools` 和完成清单。
5. 本次运行授权与审批记录。
6. 工具自身风险和适配器能力。

约束：

- 画布请求中的 `serverIds` 只能缩小范围，不能扩大角色 scope。
- 当前角色 `trusted_tools` 记录的是成长提案认可的技能，不直接作为工具审批；纳入执行层前必须先定义迁移语义。工具审批复用只能使用独立的、绑定工具 revision 和参数哈希的授权记录。
- CLI 必须使用参数数组和 `shell=False`，并同时校验可执行程序与子命令白名单。
- MCP 的注解由外部服务提供，不能作为唯一信任依据；未知风险按写操作处理。
- 子 Agent 的可用工具是父运行权限与子角色权限的交集。

### 5.3 审批记录

审批必须绑定以下内容，不能只保存一个布尔值：

- `approval_id`、`run_id`、`step_id`、owner；
- 工具稳定名称和 revision；
- 参数规范化后的哈希；
- 风险、副作用和过期时间；
- `granted`、`remember`、审批时间和消费时间。

同一审批只能消费一次。当前实现通过 ApprovalStore 的单实例锁和消费前状态检查阻止重放；跨进程、跨实例并发消费尚未保证，部署并发时必须补充原子文件锁或改为单实例审批服务。重复提交返回原决定，不再次执行工具。展示给用户的参数必须经过脱敏，但用于绑定的哈希应基于完整规范化参数。画布 SSE 使用独立的 `parameters` 字段展示脱敏参数，避免持久事件统一过滤 `arguments` 时把展示载荷一并丢弃；该画布审批目前仍为内存态，尚未持久绑定到运行记录。

审批 `parameters` 使用提案内容脱敏上下文：合法的嵌套 `prompt` 字段和长文本会保留，字符串上限为 16000 字符，不再由前端截取 1200 字符；凭据类键、`messages`、`arguments`、内联凭据以及深度 8、节点 512、单份 JSON 48 KiB 的上限仍然生效。前端“查看完整参数”展示服务端脱敏后的完整受限载荷，不代表可以绕过审批绑定或保存无限长内容。

### 5.4 统一执行结果

适配器统一返回：

```json
{
  "status": "completed",
  "summary": "已创建候选，尚未采用到画布",
  "data": {},
  "artifacts": [],
  "usage": {"durationMs": 1200},
  "sideEffect": "reversible",
  "verification": {"required": ["canvas_candidate_exists"]}
}
```

不在结果中返回密钥、完整请求头、环境变量或无限长度日志。大文件写入产物目录，模型上下文只接收摘要和受限引用。

画布内置副作用工具的持久派发边界仅覆盖 `unity_generate_ground`、`comfy_install_dependencies`、`comfy_restart_install`、`comfy_retry_failed_install`、`comfy_cancel_install`、`canvas_test_plugin`、`canvas_install_plugin`、`comfy_start_test`、`comfy_cancel_build`、`dcc_send_assets` 和 `dcc_import_products`。调用前先写 `prepared` 和 `dispatched`，任一记录失败都不执行 handler；派发后取消或异常按副作用未知记录 `unknown`，结果落盘失败则保留已派发状态并拒绝自动重放。仍在运行、安装待重启、仅停止本地监控或返回格式无法确认的结果统一为 `unknown/unconfirmed_result`，不自动重放。ToolGateway 的 handler 异常只返回固定安全摘要，不把异常类型或原始消息写入报告、事件和工具调用摘要。该边界不等于所有内置、CLI 或 Blender 工具都已迁入 ToolGateway。

## 6. RunStore：持久运行、恢复与幂等

`core/agent_store.py` 已实现记录、事件、manifest 和中断恢复的基础 API，并已接入画布运行与 RunManager。manifest 缺失、损坏或过期时普通读取 fail closed；显式修复仅用于缺失或过期且其余记录完整的情况。API 提供恢复安全查询，但不提供自动继续执行：原始提示词和模型凭据不持久化，无法在服务重启后安全重建模型请求。因此“可恢复检查通过”不等于“已恢复执行”。

### 6.1 状态机

```text
queued -> running -> succeeded
              | -> failed
              | -> cancelling -> cancelled
              | -> needs_input
              | -> needs_approval
              | -> interrupted

needs_input / needs_approval / interrupted -> queued -> running
```

- `needs_input`：缺少用户决策或必要参数。
- `needs_approval`：等待审批，不占用模型轮次。
- `interrupted`：服务重启或执行器退出，尚未确认外部副作用。
- `succeeded`：目标和验收条件均满足。
- `failed`：无法继续或预算耗尽，保留证据。
- `cancelled`：用户停止；必须说明已完成和未完成的操作。

### 6.2 核心记录

| 记录 | 关键字段 |
| --- | --- |
| Run | `run_id`、owner、entry、target、状态、配置快照、预算、创建/更新时间、取消原因 |
| Step | `step_id`、run、序号、类型、状态、输入摘要、输出摘要、重试次数 |
| ToolCall | `call_id`、step、工具、revision、参数哈希、幂等键、派发/确认状态、结果摘要 |
| Approval | `approval_id`、工具、参数哈希、风险、过期、决定、消费状态 |
| Artifact | `artifact_id`、run、step、相对路径、MIME、大小、哈希、来源输入 |
| Verification | 前置/后置条件、实际值、通过状态、证据引用、未验证项 |
| Event | 序号、run、类型、时间、负载摘要；用于 SSE 和回放 |

画布模型轮次和持久步骤索引都从 0 开始；工具步骤 `step-N` 直接保存为索引 `N`，避免旧实现再次引入 off-by-one。旧记录不自动迁移，读取时按现有 manifest 校验。

### 6.3 写操作幂等

首版采用两层幂等：

1. API 层：`Idempotency-Key` 按 owner、操作和键去重。相同键相同请求返回原 `run_id`；相同键不同请求返回冲突。
2. 工具层：服务端生成 `operation_id`，在调用适配器前落盘。

写工具状态：

```text
prepared -> dispatched -> confirmed / failed / denied / unknown
```

- `confirmed`：适配器或只读查询确认操作完成。
- `failed` / `denied`：执行失败或策略拒绝，且结果明确为 `side_effect=none`；未派发或已确认无副作用的操作不会重放。
- `unknown`：派发后中断，或失败/拒绝/超时结果的副作用不是 `none`，无法确认结果。恢复检查拒绝自动续跑，需人工核对。
- `FAILED/DENIED` 的 `ToolResult.status` 可以保留真实执行结果；对应持久 `ToolCall.status` 仍按副作用记 `failed/denied` 或 `unknown`，不能只凭执行结果判断可重放。
- 付费生成、外部发布、不可查询的 CLI 写操作不能承诺自动幂等；超时或断线后不得自动重放。
- 可查询任务必须使用服务返回的任务 ID 查询，不能根据“请求已发送”判断成功。

### 6.4 取消与恢复

- 浏览器断开不等于取消，也不等于用户停止。SSE 仅负责读取持久事件，连接关闭不会取消后台运行。请求已被服务端接受后，读取流失败或消息仍为 `working` 时收到 EOF，前端显示 `disconnected`；服务端发出的任务错误仍显示 `failed`。
- 只有用户显式停止、服务关闭或运行超时才进入取消/中断流程；服务正常关闭应标记为 `interrupted`，不能伪称用户取消。预算 `timeout_seconds` 到期也记为 `interrupted`，并设置 `error_code="timeout"`。
- 客户端在请求发出前生成 `runId` 和 `idempotencyKey`，响应通过 `X-Agent-Run-Id` 与 SSE `meta` 回传，因此响应尚未到达时也可显式取消。
- 画布指纹是 `JSON.stringify(snapshot)` 移除 `selectedNodeIds` 后的原始 JSON。服务端将其解析为对象，按排序键和紧凑分隔符规范化后计算 SHA-256，并与提交的 snapshot 重新计算的哈希比对；`run.target` 只存 SHA-256，不存原始指纹或快照。停止请求发送当前原始指纹，取消 API 仅返回响应字段 `canvas_matches`。
- 取消请求先持久化 `cancelling`，再停止后续模型和工具调用；取消失败时保留后台运行提示和重试入口，不显示为已停止。若取消时运行已经 `succeeded`，返回原成功记录和报告，不把已完成运行改写成取消。
- 画布停止使用每次请求独立的 `AbortController` 和停止状态；旧流的 `catch/finally` 只能更新自己的消息，不能中断或清理较新的运行。停止竞态中权威返回 `succeeded` 时设置请求级 `recovered`，避免随后到达的 Abort 异常覆盖恢复结果。
- 只取消本运行拥有的进程、页面、连接或排队任务，不按进程名批量结束。
- 服务重启后，`queued/running` 转为 `interrupted`；先核对已派发写操作，再决定是否恢复。恢复只允许已校验的 `interrupted` 运行，且不能存在已派发/未知工具调用、运行中步骤，或历史 `failed/denied` 但 `result_summary.side_effect != none`（含字段缺失）的工具调用；当前仅提供安全检查，实际续跑需重新提供执行上下文，接口尚未开放。
- 停止发现后台已成功时，可回填报告和提案，但仅在该消息仍是最新消息、服务端 `canvas_matches=true`、停止前捕获的指纹与当前浏览器指纹一致且当前画布 ID 等于 `run.target.canvas_id` 时恢复“采用到画布”。否则提案标记 `expired`；存在后续消息时标记 `superseded`。旧运行缺少指纹时仍可查看报告，但不能恢复可执行提案。恢复提案只存在内存中，刷新后不保留；采用前仍会再次校验画布指纹。

## 7. 观察、验证与证据

### 7.1 验证层级

| 层级 | 检查内容 | 不能替代什么 |
| --- | --- | --- |
| 静态校验 | schema、路径、版本、范围、参数约束 | 不能证明外部操作成功 |
| 工具回执 | 适配器返回状态、任务 ID、退出码 | 不能单独证明用户目标达成 |
| 状态观察 | 文件、画布、DOM、任务历史、产物可读性 | 不能证明语义质量 |
| 目标验收 | 用户指定的 postconditions、预期输出和约束 | 仍需记录未覆盖分支 |
| 人工确认 | 视觉质量、业务正确性、不可逆操作 | 不能用模型自评替代 |

### 7.2 浏览器观察

首版优先复用现有浏览器会话能力，不直接开放任意浏览器控制：

- 可读取页面文本、可交互元素、视口、截图、console 和失败请求。
- 定位优先级为 `data-testid`、role + name、文本、稳定 selector、坐标。
- 支持 Shadow DOM 和 iframe 检查，但必须记录实际 frame 和缩放。
- 每次操作保存前后状态摘要；截图作为证据，不直接塞入长期 trace。
- `reset`、`setSeed`、`step` 等确定性控制保持现有游戏试玩边界，不因通用 Agent 自动开放。

实现参考 [ohmygame 源码经验](ohmygame-source-lessons.md) 中总结的目标定位、DOM 观察和 iframe 处理方式。

### 7.3 证据与产物

产物 manifest 至少记录：

- `artifact_id`、生成步骤、输入引用和哈希；
- 工具、模型、技能和外部环境版本；
- 创建时间、大小、MIME 和 SHA-256；
- 验证结果和未验证项。

画布候选“已生成”“已测试”“已采用”必须是三个不同状态。撤销画布采用不隐式撤销外部工具副作用。

## 8. Trace、评测与成本

### 8.1 Trace 内容

每次运行保存以下可回放信息：

- 入口、角色、模型、技能和工具目录快照；
- 每轮模型请求的摘要、响应结束原因和 token 使用；
- 工具参数哈希、结果摘要、耗时和错误分类；
- 审批、取消、恢复和人工输入事件；
- 产物引用与验收报告。

禁止记录模型密钥、MCP headers/env、CLI 环境变量、完整用户内容和未经脱敏的异常文本。Trace 中的路径使用运行相对路径，不暴露本机绝对路径。持久事件和报告统一经过有界脱敏；普通文本上限为 2000 字符，报告根级 `proposal` 和审批 `parameters` 是内容上下文，可保留 `audioPrompt`、`modelPrompt`、`systemPrompt` 和自定义 `prompt` 字段，文本上限为 16000 字符，但其中的凭据类键、`messages` 和 `arguments` 仍过滤。内联凭据识别覆盖 snake_case、kebab-case 和 camelCase，例如 `accessToken=abc`、`client-secret: abc`、`clientSecret: abc` 都会整体脱敏。深度、节点数和单份 JSON 48 KiB 上限仍然生效，长提案文本可能被截断，不能把报告或审批展示当作完整产物存储。

### 8.2 回放模式

回放分为两种：

- **只读回放**：按事件顺序还原模型输入的结构、摘要和引用，说明调用了什么、得到什么，不重新执行外部操作，也不恢复被脱敏的完整正文。
- **干跑重放**：使用录制的工具结果重新运行模型决策，用于回归；写工具统一返回录制结果或拒绝。

不允许默认重放真实付费、发布、安装或文件写入操作。

### 8.3 评测指标

| 指标 | 定义 |
| --- | --- |
| 任务成功率 | 目标与全部必需 postconditions 通过，且无权限违规 |
| 首次成功率 | 未经人工修正即可完成的任务比例 |
| 工具成功率 | 工具调用完成数 / 总调用数，按风险和来源分组 |
| 恢复成功率 | 中断后无需重复副作用即可完成的比例 |
| 验收覆盖率 | 已执行且通过的检查 / 声明检查 |
| 成本 | 输入/输出 token、模型费用、付费工具调用和外部资源消耗 |
| 延迟 | 上下文准备、首字、工具执行、总耗时 |
| 人工介入率 | 需要审批、补充输入或手动修复的运行比例 |

首版建立一个小型固定评测集，覆盖只读查询、画布候选、拒绝授权、工具失败、断线恢复、重复请求和浏览器验收。模拟测试与真实渠道验收分开记录。

## 9. 跨入口统一

### 9.1 能力清单

每次运行返回一份能力清单，UI 用它决定展示哪些工具和授权选项：

```json
{
  "read": ["canvas_read", "mcp.asset-vault.search"],
  "write": ["canvas_propose_workflow"],
  "approvalRequired": ["mcp.asset-vault.download"],
  "denied": [{"tool": "cli.deploy", "reason": "角色未授权"}],
  "budget": {"rounds": 8, "toolCalls": 32, "seconds": 180}
}
```

### 9.2 入口差异

| 入口 | 当前实现与目标默认策略 |
| --- | --- |
| 普通对话 | 当前默认关闭工具；显式开启后使用服务端策略上下文，但页面无审批弹窗，需要授权的工具会被跳过。目标为默认只读，写工具需要显式开启和审批 |
| 角色试聊 | 当前按角色 scope 暴露只读 MCP 工具；写工具审批体验尚未与画布统一 |
| 画布助手 | 保留画布候选和采用流程；MCP 工具经过 ToolGateway，所选 Unity/ComfyUI/插件/DCC 内置副作用工具已持久化派发状态，其余专用工具仍走各自既有分支 |
| 小队委派 | 父运行权限与子角色权限取交集；只读委派不能写入 |
| 游戏工程候选 | MCP 分支经过 ToolGateway，执行前复核当前 game-enabled 服务；无审批回调时拒绝未知风险，受信任服务沿用精确本次运行授权 |
| 定时任务 | 目标使用任务创建时的策略快照；策略变化后重新校验，不自动扩权。当前尚未统一接入 |
| 外部渠道 | 目标不默认开放写工具；需要账号绑定和独立授权。当前尚未统一接入 |

现有 SSE 事件类型继续兼容，新增 `run_id`、`step_id` 和稳定错误码。画布会话只持久化安全字段与运行句柄，不持久化可执行提案、原始快照、原始指纹或凭据；刷新后把 `working` 转为 `disconnected`，可手动停止后台运行。停止发现运行已成功时，只有画布指纹和消息时序均通过校验才恢复内存提案；自动重连事件流和恢复审批状态尚未实现。

## 10. 数据布局与生命周期

### 10.1 存储位置

继续以 `core.user_paths.user_data_dir()` 为唯一用户数据入口。生产接入时增加集中式路径函数，不直接在业务模块拼接字符串。基础存储当前采用以下布局：

```text
<USER_DATA_DIR>/agent-runs/<sha256(owner)[:16]>/<run-id>/
  run.json
  manifest.json
  steps/<step-id>.json
  tool-calls/<call-id>.json
  events.ndjson
  approvals/<approval-id>.json
```

产物目录和验收报告仍属于后续实现，预定布局为 `artifacts/<artifact-id>/...` 与 `reports/verification.json`。

- `owner-key` 使用账号稳定标识的 SHA-256 前 16 位，不直接使用可读用户名。
- 运行记录属于用户持久数据，不进入项目仓库；`agent-runs` 已纳入数据清理的永不删除清单，并随用户数据整体备份。
- 临时下载和转换进入 `user_paths.temp_dir()`。
- 可重建索引和向量缓存进入 `user_cache_dir()`。
- 大日志、媒体和模型文件不写入运行 JSON。

### 10.2 原子性与一致性

- 元数据使用 `core.json_store.atomic_write_json()`。
- 事件文件使用有界追加；单条事件写入后刷新，运行报告可从步骤记录重建。
- 先完整写入并校验 `run.json`，再原子发布 `manifest.json`。manifest 记录运行身份、状态、内容哈希和发布时间；普通查询在 manifest 缺失、损坏或过期时 fail closed，不把半提交目录当作可恢复运行。
- manifest 自动修复仅允许缺失或过期且其余记录全部通过校验的情况；身份不一致或内容损坏必须人工核对。
- 当前 AgentStore 的单实例 `RLock` 和 ApprovalStore 的单次消费仅保证单进程、单实例内的并发约束；跨进程审批竞争尚未实现文件锁，不能据此宣称分布式安全。
- 首版不引入 SQLite；当单运行事件量、并发写入或查询性能超过阈值时，再评估迁移。

### 10.3 保留与清理

规划默认值（尚未实施自动清理，需产品确认后接入现有生命周期机制）：

- 运行元数据和报告保留 90 天。
- 截图等证据保留 30 天，且单运行总量不超过 50 MiB。
- 用户固定、正在运行或已标记为重要证据的运行不自动删除。
- 清理必须通过现有生命周期白名单和二次确认机制，不能由 Agent 自行删除。
- 删除运行记录不删除其引用的用户画布、生成物或外部资源。

## 11. 多 Agent 与记忆扩展

### 11.1 多 Agent 编排

在共享运行之上增加父子运行关系：

- 父运行创建子任务时固定目标、输入、验收标准、预算和权限交集。
- 子任务状态为 `queued/running/succeeded/failed/cancelled`，父运行可查看。
- 并行成员有总预算和最大并发限制。
- 事件按 `source + event_id` 去重；委派跳数超过上限时熔断。
- 结果汇总必须列出各成员产物、冲突和未完成项，不能只拼接文本。

现有 `core/persona_party.py` 可继续负责角色推荐，运行编排交给 RunManager，不把模型规划器变成任务状态存储。

### 11.2 记忆

- 保留当前角色全局共享的默认语义。
- 增加 `workspace/project` 命名空间，避免不同项目的经验无条件混用。
- 每条记忆增加来源、置信度、适用范围和过期时间。
- 首版可在关键词召回上增加本地语义索引；索引属于可重建缓存，不替代原始记忆。
- 删除或停用记忆后，索引必须同步失效。
- 账号级隔离作为单独决策，不在本方案中默认改变现有布局。

## 12. API 契约

以下区分当前已实现接口与后续规划。画布运行仍通过现有 `POST /api/mcp/agent` 创建；独立运行创建、继续执行和补充输入接口尚未开放。

| 方法 | 路径 | 状态与用途 |
| --- | --- | --- |
| GET | `/api/agent/runs` | 已实现；按 owner 和状态查询运行 |
| GET | `/api/agent/runs/{run_id}` | 已实现；查询状态、步骤和配置摘要 |
| GET | `/api/agent/runs/{run_id}/events?after=` | 已实现；按游标读取脱敏事件 |
| POST | `/api/agent/runs/{run_id}/cancel` | 已实现；显式取消 |
| GET | `/api/agent/runs/{run_id}/report` | 已实现；获取结果、错误和 trace 摘要 |
| GET | `/api/agent/runs/{run_id}/recovery` | 已实现；只查询恢复安全条件，不启动执行 |
| POST | `/api/agent/runs` | 规划；独立创建运行，需要 `Idempotency-Key` |
| POST | `/api/agent/runs/{run_id}/resume` | 规划；从安全检查点恢复，需重新提供执行上下文 |
| POST | `/api/agent/runs/{run_id}/input` | 规划；补充 `needs_input` 所需参数 |
| POST | `/api/agent/approvals/{approval_id}/decision` | 规划；审批存储已实现，画布审批尚未持久绑定 |
| GET | `/api/agent/runs/{run_id}/artifacts` | 规划；查询产物 manifest |

所有接口必须：

- 校验 owner 和目标资源归属；
- 对写操作使用幂等键；
- 返回稳定错误码和是否可重试；
- 不返回凭据、完整环境变量或本机敏感路径；
- 对恢复操作先执行副作用核对，再启动模型。

## 13. 分阶段实施顺序

### 阶段 0：契约与回归基线（已完成）

- 固化 ToolDescriptor、Run/Step/ToolCall 数据模型和错误码。
- 为现有画布、聊天、试聊和委派入口建立离线模拟测试基线。
- 明确用户数据路径、保留期和 trace 脱敏规则。
- 不改变生产入口行为。

验收：现有相关测试通过；新契约可以通过假模型和假工具完整走通。

### 阶段 1：ToolGateway 与权限审批（基础及部分入口已完成）

- 实现工具注册、schema 校验、PolicyEngine 和统一审批记录。
- 修复显式 `serverIds` 扩大角色 scope 的问题。
- 将技能 `allowed_tools`、角色 `allowed_cli` 接入执行边界；角色 `trusted_tools` 保持现有技能信任语义，不直接当作工具授权。
- 先迁移画布助手，再迁移聊天和试聊；游戏工程候选的 MCP 分支也已接入。

当前已完成假模型、假工具和真实本地测试 MCP 服务下的聚焦回归。CLI 全部白名单、定时任务、外部渠道及所有专用工具的统一迁移仍未完成，因此本阶段不能标记为全部验收完成。

验收：跨角色、跨账号、未授权服务、未知风险、审批重放和 CLI 白名单测试全部通过；任何工具都不能绕过网关执行。

### 阶段 2：持久运行与恢复（画布闭环已完成，实际续跑未开放）

- 已实现 RunStore、状态机、事件游标、owner 维度幂等提交和工具派发状态。
- 画布工具循环已接入 RunManager；运行 API 支持列表、详情、事件、显式取消、报告和恢复安全检查。
- 已实现取消竞争、预算超时中断和 `unknown` 副作用保护；浏览器断开不会触发取消，已接受运行的断流或 EOF 显示为 `disconnected`。
- 已实现提前生成运行 ID、响应头/SSE 回传、刷新后的后台停止入口和旧流隔离。
- 已实现画布指纹绑定、停止时的本地与服务端双重校验，以及后台成功后的报告/提案安全回填；审批参数不再被前端截断。
- 聊天和试聊持久句柄、独立创建/续跑/输入接口、持久画布审批和自动重连仍未实施，因此不删除其它既有执行路径。

本次聚焦验收通过：重复请求返回同一运行且请求指纹冲突被拒绝；取消与完成竞争不产生虚假成功；超时进入 `interrupted/timeout`；所选内置副作用工具在派发前落盘，已派发、未知结果或历史失败但副作用非 `none` 的工具调用阻止自动续跑；完整键先于截断的敏感字段检查、网关 handler 异常固定安全摘要、浏览器停止、停止失败重试、断线、EOF、刷新、后台成功回填、画布变化失效和新旧运行竞争符合上述契约。进程退出注入、服务重启后的真实模型续跑和全入口迁移仍属于后续验收，不能用本次模拟浏览器结果替代。

### 阶段 3：观察、验证与评测（未实施）

- 将现有插件测试、expected/actual 和浏览器观察抽象为 Verification。
- 为写工具增加 postconditions 和证据 manifest。
- 实现只读回放、干跑重放、成本统计和固定评测集。

验收：至少 10 个代表性任务有完整报告；失败任务能定位到具体步骤；所有“成功”都有必需验收证据。

### 阶段 4：多 Agent 与记忆升级（未实施）

- 在 RunStore 上实现父子任务、并行预算、去重和熔断。
- 增加项目工作区记忆范围、语义索引和索引失效。
- 保持角色全局共享默认值，账号隔离另行确认。

验收：并行任务不超预算；循环委派被熔断；子角色不能使用父运行以外的权限；记忆停用和删除后不再召回。

## 14. 测试与验收

### 14.1 后端测试

当前已存在并通过聚焦回归的测试模块：

- `tests/test_agent_policy.py`：权限交集、空工具名单拒绝、风险审批和 MCP 请求边界。
- `tests/test_agent_tools.py`：schema、审批绑定与重放、超时、取消、审计脱敏、工具执行和 handler 异常固定安全摘要。
- `tests/test_agent_store.py`：owner 隔离、manifest 提交窗口与 fail closed、原子记录、幂等冲突、事件游标、损坏记录和恢复；历史失败/拒绝仅在明确无副作用时放行。
- `tests/test_agent_runs.py`：RunManager 状态机、幂等提交、取消、报告脱敏、恢复保护、完整敏感键判断、工具结果与副作用状态映射、所选内置工具派发记录和 camelCase 内联凭据脱敏。
- `tests/test_agent_runs_api.py`：运行查询、事件、取消、报告、恢复检查、跨 owner 拒绝、画布指纹匹配和成功取消后的报告。
- `tests/test_agent_approvals.py`：owner/run 绑定、过期、单次消费、参数与版本绑定。
- `tests/test_agent_integration.py`：画布入口、资源/提示词过滤、工具可见性、审批体验和真实 `run_model()` 内置派发持久化。
- `tests/test_mcp_tools.py`、`tests/test_chat_persona.py`、`tests/test_persona_trial.py`、`tests/test_agent_chat_cli.py`：现有入口回归、画布指纹校验/仅存哈希和完整受限审批参数。
- `tests/test_agent_schedule.py`、`tests/test_chat_cancel.py`、`tests/test_canvas_agent_ports.py`：调度、聊天取消、画布事件端口、停止恢复和断流/EOF 状态分类回归。
- `tests/test_data_lifecycle.py`、`tests/test_user_backups.py`、`tests/test_user_paths.py`：运行数据生命周期、备份与路径隔离回归。

后续仍需新增：

- `tests/test_agent_verification.py`：后置条件、证据和未验证项。
- 持久审批接入、实际 resume 执行和刷新后自动重连的端到端测试。

覆盖要求：

- 权限交集、未知风险、scope 覆盖、审批重放和参数变更；
- 状态机所有迁移、取消竞争、重启恢复和重复请求；
- 可查询与不可查询工具的副作用不确定性；
- 跨 owner、跨画布、跨项目访问拒绝；
- trace 脱敏、产物哈希、事件游标和损坏记录 fail closed；
- 数据只写入临时 `ART_CANVAS_HOME`，不触碰真实用户目录。

### 14.2 协议集成

已使用假模型、真实本地测试 MCP 服务和临时 CLI 脚本验证：

- 工具发现、schema 错误、执行失败、超时和取消；
- 只读工具与写工具使用不同审批策略；
- 同一审批重复消费不产生第二次副作用；
- 外部服务风险注解和本机 stdio/HTTP 传输。

以下验收尚未完成，不能由阶段 2 的聚焦回归替代：

- 注入真实进程退出后的断线核对，确认不自动重放写操作；
- 服务重启后从生产检查点恢复并重新提供模型执行上下文；
- 游戏工程等依赖 pytest 的既有套件与 sidecar 运行时的兼容执行。

sidecar Python 当前未安装 pytest；不得为运行测试擅自升级其 MCP 或业务依赖。应使用保持 `mcp>=1.12,<2` 的隔离测试环境，或明确记录未验证范围。

### 14.3 当前复现方式

2026-11-30 的 238 项结果来自未提交工作树，不是发布包或某个已提交版本。复现时使用仓库内置 sidecar Python、独立临时用户目录和临时目录，并规避宿主机错误代理环境变量。`tests/` 没有 `__init__.py`，因此同时把仓库根目录和 `tests/` 加入 `sys.path`，使用裸测试模块名：

```bash
cd "H:/AI-Tools/islechain"
tmp=$(mktemp -d)
mkdir -p "$tmp/tmp"
NO_PROXY=127.0.0.1,localhost \
no_proxy=127.0.0.1,localhost \
ISLECHAIN_HOME="$tmp/data" \
ART_CANVAS_HOME="$tmp/data" \
TMP="$tmp/tmp" \
TEMP="$tmp/tmp" \
PYTHONDONTWRITEBYTECODE=1 \
"H:/AI-Tools/islechain/desktop/src-tauri/sidecar-server/python/python.exe" \
-c "import os,sys,unittest; sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),'tests')); names=['test_agent_policy','test_agent_tools','test_agent_store','test_agent_runs','test_agent_runs_api','test_agent_approvals','test_agent_integration','test_mcp_tools','test_chat_persona','test_persona_trial','test_agent_chat_cli','test_agent_schedule','test_chat_cancel','test_canvas_agent_ports','test_data_lifecycle','test_user_backups','test_user_paths']; suite=unittest.defaultTestLoader.loadTestsFromNames(names); result=unittest.TextTestRunner(verbosity=1).run(suite); sys.exit(not result.wasSuccessful())"
```

`tests/test_data_layout.py` 会再启动子进程，embedded Python 的 `._pth` 不包含工作目录且优先级高于 `PYTHONPATH`，子进程可能导入 `desktop/src-tauri/sidecar-server/app` 的装配副本。因此源码树路径测试必须用源码 Python 单独执行，不能把 sidecar 下的失败误判为源代码路径回归：

```bash
cd "H:/AI-Tools/islechain"
tmp=$(mktemp -d)
mkdir -p "$tmp/tmp"
ISLECHAIN_HOME="$tmp/data" ART_CANVAS_HOME="$tmp/data" \
TMP="$tmp/tmp" TEMP="$tmp/tmp" PYTHONDONTWRITEBYTECODE=1 \
python -c "import os,sys,unittest; sys.path.insert(0,os.getcwd()); sys.path.insert(0,os.path.join(os.getcwd(),'tests')); suite=unittest.defaultTestLoader.loadTestsFromName('test_data_layout'); result=unittest.TextTestRunner(verbosity=2).run(suite); sys.exit(not result.wasSuccessful())"
```

导入 `main` 时会把仓库中遗留数据复制到临时数据根；验证只使用该副本，不读取、输出或清理真实私有内容。编译/导入/OpenAPI 冒烟还断言 `main.__file__` 与 `STATIC_DIR` 指向当前源码树，`USER_DATA_DIR`、AgentStore 和账号/配置/媒体路径均位于临时用户根目录。后续每次发布验收必须重新记录 Git commit、运行时版本和测试结果，不能沿用本文的未提交基线。

### 14.4 前端与真实浏览器

涉及授权卡片、运行状态或能力清单展示时：

1. 先读取 `docs/ui-design-rules.md`。
2. 使用现有组件制作静态展示页并确认布局。
3. 再实现接口和数据写入。
4. 在浏览器验证发送、审批、拒绝、停止、刷新恢复和失败提示。

真实模型验收必须使用独立测试账号和预算，不读取或输出真实密钥，不调用用户正在运行的任务。

### 14.5 阶段 2 模拟浏览器验收

验收服务直接提供当前源码树的 `canvas-agent.js`、`canvas-agent-state.js` 和 `canvas-agent.css`，配合临时用户目录与本地模拟 NDJSON API；没有使用静态资源临时副本，也没有调用真实模型、付费 API、用户任务或生产后端。已在浏览器完成：

- 审批卡片展示服务端脱敏后的完整受限参数：5291 字符一直显示到 `-APPROVAL-TAIL`，合法嵌套 `prompt` 未被过滤，前端不再截取 1200 字符；
- 请求头阶段的显式停止使用客户端预生成运行 ID；取消 API 返回 `succeeded` 时恢复报告和“采用到画布”，并实际应用到临时画布；
- 消息级停止可处理已断线或刷新后的后台运行；停止失败保留可重试的 `disconnected` 状态，重试指向同一运行并成功恢复；
- 停止等待期间画布发生变化时，服务端匹配与浏览器本地复核不通过，提案变为 `expired` 并移除采用操作；存在后续消息时变为 `superseded`；
- 刷新把 `working` 转为 `disconnected`，不自动取消；显式停止后才恢复已成功运行；
- 已接受运行的读取流失败和干净 EOF 都显示 `disconnected`，服务端发出的任务错误仍显示 `failed`；
- 延迟的旧取消失败响应不会中断或清理较新运行，停止成功竞态也不会被随后到达的 Abort 异常覆盖。

验收期间 Agent JS 无脚本错误；浏览器仍存在与本轮改动无关的既有 `inter-2.ttf`/`inter-3.ttf` 404 和重复 Three.js 警告，未将其记为验收失败，也未修改无关资源。该结果只证明前端状态、画布采用流程与模拟协议契约，不代表真实后端、真实模型或付费工具已经端到端验收。

## 15. 风险与缓解

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 网关迁移影响现有画布助手 | 工具调用回归 | 按入口迁移；先跑离线基线；验收后删除旧路径 |
| 错误恢复导致重复副作用 | 重复付费、重复发布或重复写入 | 派发前落盘；优先只读核对；未知状态进入人工确认 |
| 审批记录过宽 | 参数变化后仍被放行 | 绑定工具 revision 和参数哈希，单次消费 |
| Trace 泄露敏感信息 | 凭据或用户内容进入日志 | 统一脱敏；只存摘要；产物与事件分离 |
| 浏览器观察误判 | 将不可见或错误 frame 当作成功 | 记录 frame、缩放和可见性；保存前后证据 |
| 运行数据无限增长 | 用户磁盘占用 | 保留期、总量上限、生命周期白名单清理 |
| 多 Agent 循环调用 | 成本和任务爆炸 | 跳数、轮次、并发和总预算熔断 |
| 记忆索引与原始数据不一致 | 召回已删除内容 | 索引可重建；原始记录为唯一事实来源 |

## 16. 回滚策略

- **代码回滚**：按阶段提交，保留上一阶段入口和数据结构；不在同一提交中混合多个阶段。
- **数据回滚**：新增运行目录不覆盖现有会话、画布或角色文件；禁用新运行时只停止创建新运行，不删除历史。
- **工具回滚**：画布候选和用户产物的撤销继续走各自现有流程；不宣称外部副作用已撤销。
- **权限回滚**：出现误放行时先全局收紧 ToolGateway 默认策略，再定位具体规则；不能通过跳过网关恢复服务。
- **存储迁移**：若从 JSON 迁移到数据库，必须先导出、校验哈希、双读验证，再切换写入；旧数据保留只读副本。

## 17. 完成定义

本方案完成后应满足：

1. 普通对话、试聊、画布和小队不能通过不同入口绕过同一权限规则。
2. 每个运行都有稳定 ID、步骤记录、事件和报告，刷新或重启后可恢复。
3. 可幂等写操作不会因重复请求或恢复而重复执行；不可确认副作用不会自动重放。
4. 每个成功任务都有操作后证据，未验证内容明确列出。
5. 失败任务可以回放定位，成功率和成本可以统计。
6. 新运行数据全部位于用户数据目录，仓库和安装包不含运行痕迹。
7. 旧执行路径在对应阶段验收后删除，不形成长期双轨。

## 18. 待确认决策

以下产品决策会改变默认行为，技术默认值已在上文给出。当前阶段 2 仅支持单进程、单实例部署；若允许多进程并发，需先实现跨进程审批锁和运行目录写入协调，不能直接沿用单实例假设：

1. 运行记录默认保留 90 天、截图证据保留 30 天是否合适。
2. 普通对话是否从当前“默认关闭工具”调整为“默认只读”，写工具需要每次显式开启。
3. 角色记忆是否继续保持全局共享，项目工作区范围是否先于账号隔离实施。
4. 真实付费工具是否允许在用户明确授权后自动重试；默认不允许。
5. `packs/game-studios/` 是否随仓库或安装包分发；该决定不改变 Agent 权限规则。
