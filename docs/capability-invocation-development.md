# 能力即工具（Capability as Tool）开发方案

> 状态：方案稿 v2，2026-12-02。
> 已落地部分：抠图的三层后端降级（`core/cutout_engine.py`、`core/cutout_onnx.py`、`core/cutout_remote.py`，见 [cutout-backends.md](cutout-backends.md)）。
> 本文其余内容为**待实施设计**，不是已完成功能。文中 token 数、耗时、命中率为估算值，必须按第 14 节方法实测后替换。

## 0. 修订记录

**v2（2026-12-02）** 吸收静态评审 5 项，主要修正：

1. 云端降级改为**发包前服务端审批**，模型传入的 `confirmed` 不再作为授权凭证；修正 v1 把 `allowed_tools` 写成"反向集合"的错误——它是**白名单**（`core/agent_policy.py:94`：`tool.name not in context.allowed_tools` 即拒绝）。
2. 长任务补上提交后的闭环：`call_capability` 默认原地等待（复用 `core/agent_runtime.py:50` 的 `settle_job` 模式），并新增 `job_status` 元工具负责超时续查、重开页面恢复。
3. Job 增加归属隔离、重试语义与迟到结果处理；`cancel/status/artifacts` 全部带 `owner`，锁从进程内升级为跨进程。
4. 图片引用统一为单一 `ref` 格式，展示用 `url` 与调用用 `ref` 分离。
5. 调整阶段顺序：首期就把最小 service + 状态查询 + 回显打通；插件工具迁移单列；指标拆开测。

**v1** 初稿。

## 1. 目标与非目标

目标：对话里的模型能调用本工具的图像/媒体能力（抠图、生图、修图、放大、3D、视频），并且**新增能力不增加常驻上下文、不重写一遍业务逻辑**。

非目标：

- 不做通用 Agent 平台，不做多步自动规划（先只支持单能力单次调用，复杂流程仍走 `run_task`）。
- 不改 MCP 通道（`core/mcp_tools.py` 的 `tool_pool` / `_mcp_gateway` 保持现状）。
- 不改画布侧工具（`core/canvas_agent_tools.py`）的安全边界。

## 2. 现状与问题

五个具体问题，都可定位到代码：

1. **能力没被注册成工具**。`core/agent_runtime.py::run_model` 组装的 `local_tools` 只有文件、网页、任务、画布、插件几类；抠图只存在于 HTTP 路由 `core/image_cutout.py`，对话看不到。
2. **插件工具是全量注入**。`core/agent_plugin_tools.py::plugin_tools` 对每个已安装文本节点 yield 完整 schema，节点越多，每轮请求的固定开销越大。
3. **路由与业务耦合**。`start_cutout()` 混了同源校验、来源解析、ComfyUI 编排、落盘、缓存写入，agent 复用只能抄逻辑。
4. **缺统一的长任务终止语义**。抠图走 manifest 轮询、生图另一套，agent 无法用同一动作覆盖；但**进程内等待 + 事件回显的模式已经存在**（`settle_job`，等待期间不消耗模型调用，断开对话不重复提交），方案必须复用它，而不是再造一套轮询。
5. **降级路径没有授权闸门**。本地后端失败会自动切云端，源图随之外传，现有代码里没有"上传前确认"的位置。

## 3. 设计原则

- **按能力注册，不按页面注册**：一个能力 = 一个可被 UI 与 agent 共用的函数，页面只是消费者。
- **常驻目录，按需展开**：系统提示固定只有目录 + 四个元工具，完整 schema 由模型主动取。
- **同类合并**：`image_cutout(model=...)` 一个，而不是每个模型一个工具。
- **没有 service 就不注册**：先抽干净 service 再挂工具，禁止在工具层写业务分支。
- **授权在服务端**：凡是会外传数据或产生费用的分支，必须在真正发包前由服务端校验授权，模型自述的确认一律不算。

## 4. 分层结构

```
UI（图库卡片 / 画布蒙版 / rmbg.html）
        │
        ├── HTTP 路由（薄壳：同源校验、上传解析、错误码）
        │            core/image_cutout.py
        │
        └── capability adapter（参数搬运 + 权限声明）
                     tools/capabilities/cutout.py
                                  │
                    ┌─────────────┴──────────────┐
                    │  cutout_service（唯一实现） │
                    │  提交 / 查询 / 取消 / 审批  │
                    └─────────────┬──────────────┘
                                  │
                    ┌─────────────┴──────────────┐
                    │ 后端选择与降级              │
                    │ comfyui → onnx → [审批] → remote
                    │                （仅授权后） │
                    └─────────────┬──────────────┘
                                  │
                     job 存储：<账号>/jobs/<id>.json
```

约束：路由与 adapter 只能向下调 service，**不允许 service 反向 import 路由或 agent 模块**。

## 5. 元工具协议

常驻四个工具，注册在 `run_model` 的 `local_tools` 里：

```json
{
  "name": "list_capabilities",
  "description": "列出可调用的能力，按关键词检索。只返回一行摘要，需要细节再用 get_capability。",
  "parameters": {
    "type": "object",
    "properties": {
      "query": {"type": "string", "maxLength": 120},
      "limit": {"type": "integer", "minimum": 1, "maximum": 12, "default": 8}
    },
    "additionalProperties": false
  }
}
```

```json
{
  "name": "get_capability",
  "description": "取一个能力的完整参数 schema。只在确定要调用时才取。",
  "parameters": {
    "type": "object",
    "properties": {"name": {"type": "string", "maxLength": 64}},
    "required": ["name"],
    "additionalProperties": false
  }
}
```

```json
{
  "name": "call_capability",
  "description": "执行一个能力。快任务直接返回结果；长任务会原地等待，超时返回 still_running 与 job_id，之后用 job_status 续查。",
  "parameters": {
    "type": "object",
    "properties": {
      "name": {"type": "string", "maxLength": 64},
      "arguments": {"type": "object"},
      "confirmed": {"type": "boolean", "default": false, "description": "仅表示模型理解为需要确认；不构成授权，服务端仍会校验"}
    },
    "required": ["name", "arguments"],
    "additionalProperties": false
  }
}
```

```json
{
  "name": "job_status",
  "description": "查询任务进度与产物。用于超时续查、重新打开页面或新会话恢复。",
  "parameters": {
    "type": "object",
    "properties": {"job_id": {"type": "string", "maxLength": 128}},
    "required": ["job_id"],
    "additionalProperties": false
  }
}
```

调用语义（必须写明，否则验收只能是"提交成功"）：

- `call_capability` 对长任务**默认原地等待**：内部按 8 秒间隔轮询，上限取能力声明的 `timeout_ms`（最长 1250 秒，与 `settle_job` 一致）；等待期间只发 `progress` / `comfyJob` 事件，**不消耗模型调用**。
- 超时或仍处于非终态 → 返回 `{"status": "still_running", "job_id": ...}`，模型改用 `job_status` 续查，不得重复提交。
- 断开对话、关闭页面不会取消任务，也不会重复提交（沿用 `settle_job` 的既有保证）。
- `job_status` 必须能在**新会话**里仅凭 `job_id` + 当前账号恢复，读的是落盘 manifest，不依赖内存状态。

目录条目只允许四个字段，禁止把长描述塞进目录：

```json
{"name": "image_cutout", "one_liner": "去背景，输出透明 PNG", "needs_image": true, "cost": "free"}
```

## 6. 能力声明规范

声明文件放 `tools/capabilities/<name>.py`，导出 `MANIFEST` 与 `execute()`。字段复用 `core/agent_contracts.py::ToolDescriptor`：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `name` | 是 | 稳定标识，`snake_case`，不随后端变化 |
| `one_liner` | 是 | ≤ 25 字，进目录；写"动词 + 对象" |
| `description` | 是 | 进 `get_capability`，写边界与输出格式 |
| `parameters` | 是 | JSON Schema，必填项尽量少 |
| `risk` | 是 | `readonly` / `mutating` / `dangerous` / `external_paid`；**降级可能外传数据时按最坏情况声明** |
| `side_effect` | 是 | `none` / `reversible` / `irreversible` |
| `modes` | 是 | 允许的 `ToolMode`，长任务一般只给 `EXECUTE` |
| `timeout_ms` | 是 | 等待上限（不是后端超时） |
| `idempotency` | 是 | `none` / `by_source_hash` / `by_job_id` |
| `may_upload_offsite` | 是 | 降级是否可能把原图发到第三方 |
| `cost_note` | 否 | 计费说明，`external_paid` 必填 |

抠图完整示例（含引用格式与等待语义）：

```python
from core.agent_contracts import RiskLevel, SideEffect, ToolMode
from core import cutout_service

MANIFEST = {
    'name': 'image_cutout',
    'one_liner': '去背景，输出透明 PNG',
    'description': '对指定图片做背景移除，输出透明 PNG。本地后端不可用时可能改用云端（需单独授权）。',
    'parameters': {
        'type': 'object',
        'properties': {
            'ref': {'type': 'string', 'maxLength': 512,
                    'description': '图片引用，三种之一：artifact:<id>、attach:<id>、output:<相对路径>；不接受 http 链接'},
            'model': {'type': 'string', 'enum': ['auto', 'birefnet-general-lite', 'isnet-general-use']},
            'target': {'type': 'string', 'maxLength': 200, 'description': 'SAM3 类模型要保留的主体'},
        },
        'required': ['ref'],
        'additionalProperties': False,
    },
    'risk': RiskLevel.MUTATING,
    'side_effect': SideEffect.REVERSIBLE,
    'modes': frozenset({ToolMode.EXECUTE}),
    'timeout_ms': 600000,
    'idempotency': 'by_source_hash',
    'may_upload_offsite': True,
}


async def execute(arguments, context):
    job = await cutout_service.submit(arguments['ref'], arguments, owner=context.owner)
    # 等待与事件回显由 call_capability 统一处理，能力层不自己轮询
    return await cutout_service.settle(job['id'], owner=context.owner, timeout=MANIFEST['timeout_ms'] / 1000)
```

## 7. Service 分层约定

以抠图为样板，`cutout_service` 必须提供：

| 方法 | 语义 |
| --- | --- |
| `submit(ref, params, owner) -> job` | 解析引用 → 建 job → 交给后端（云端分支未授权时**不提交**） |
| `status(job_id, owner) -> job` | 读落盘 manifest，必要时向后端取结果并落盘 |
| `cancel(job_id, owner)` | 能取消的取消，不能取消的返回明确原因 |
| `artifacts(job_id, owner)` | 只返回该账号可读的产物 |
| `request_grant(job_id, owner) -> grant` | 云端上传前的授权申请，见第 10 节 |
| `settle(job_id, owner, timeout)` | 轮询到终态或超时，供能力层调用 |

硬性要求：

1. 路由层除 HTTP 关注点外不写业务判断（同源校验、`UploadFile` 解析可以留）。
2. service 不 import `fastapi`，不抛 `HTTPException`，用自定义异常，路由负责翻译成状态码。
3. 引用解析只在一处 `resolve_ref(ref, owner)`，只认 `artifact:` / `attach:` / `output:` 三种前缀，其余（含 http/https）一律拒绝。
4. 每个方法第一个参数之后都带 `owner`，**任何不经 owner 校验的读取都视为缺陷**。

## 8. Job 协议

```json
{
  "id": "sha256(owner|source_hash|params_hash|scheme_version)",
  "owner": "<账号>",
  "status": "queued | processing | needs_approval | done | error | cancelled | superseded",
  "backend": "comfyui | onnx | remote | browser",
  "engine": "birefnet-general-lite",
  "attempt": "3f2a…",
  "progress": {"stage": "running", "label": "抠图推理 3/20", "value": 15},
  "artifacts": [{"url": "/output/<账号>/抠图/x.png", "kind": "image/png", "meta": {}}],
  "error": "",
  "created_at": 0,
  "updated_at": 0
}
```

规则：

- **ID 含 owner**，跨账号不会碰撞；同一账号同一图同一参数得到同一 id，是幂等的基础。
- **重试不改 id，改 attempt**：`status=error` 时 `retry=false` 直接返回原错误；`retry=true` 新建 attempt，旧产物保留（与现有 `versions` 列表同构）。
- **迟到结果不覆盖**：任务超时或被新 attempt 取代后，旧结果若返回，落盘并标 `superseded`，不覆盖已 `done` 的产物。
- **存储按账号隔离**：`<user data>/accounts/<账号>/jobs/<id>.json`，路径即隔离。
- **锁跨进程**：进程内 `_locks` 只在单进程有效，重启或多实例（桌面端 + 局域网共享）会穿透。改为 job 目录级文件锁（Windows 用 `msvcrt.locking`，POSIX 用 `fcntl.flock`），加原子写（临时文件 + `os.replace`，现有 `atomic_write_json` 可复用）。
- 超过 TTL（默认 30 分钟）仍 `processing` 的 job 标 `error`，理由写进 `error`，不静默丢弃。

## 9. 上下文预算策略

| 策略 | 做法 | 预算 |
| --- | --- | --- |
| 常驻目录 | `one_liner` 单行，超预算按调用频率截断 | ≤ 600 token |
| 检索召回 | `list_capabilities` 混合检索，top 8 | 每次 ≤ 8 条 |
| schema 展开 | 单次 run 最多展开 3 个，缓存命中不重取 | ≤ 3 × 400 token |
| 前缀稳定 | 常驻段内容与顺序固定，能力增删只影响末尾 | 保证 prompt cache 命中 |

禁止事项：把所有能力 schema 一次性放进 `tools`；把长 description 截断进目录；每轮重新排列工具顺序。

## 10. 权限与费用

**白名单语义（v1 写错，此处为准）**：`PolicyContext.allowed_tools` 是允许清单，`restrict_tools` 为真或清单非空时生效，`tool.name not in allowed_tools` 即拒绝（`core/agent_policy.py:94`）。当前 gateway 对非 `readonly` 工具统一置 `requires_approval=True`（同文件 108–123 行），这是**工具级**审批，不覆盖"工具内部临时切到云端"这种情况。

因此按能力再做一层：

1. **目录即权限**：能力被禁用时，`list_capabilities` 与 `get_capability` 都不返回它。**但这不够**——`call_capability` 与 `job_status` 在执行时还要按同一份权限再校验一次，隐藏不等于关闭（模型可能从上轮历史里拿名字来调）。
2. **云端授权在发包前**：`cutout_service` 在真正向第三方发请求之前，必须调用 `request_grant(job_id, owner)`，服务端生成一次性 grant，绑定 `(owner, job_id, source_hash, params_hash, backend='remote')`，TTL 5 分钟。没有匹配 grant 时，云端分支直接跳过并返回 `needs_approval`（不静默降级到更差的后端，也不谎报成功）。
3. **模型传入的 `confirmed` 不是凭证**：只用于让 UI 提前渲染确认提示，不参与服务端判定。
4. **授权必须逐次**：同一张图换参数、换后端都要重新授权；grant 用完即废，不写进对话历史。
5. **用户可见**：`needs_approval` 要给出明确文案——"本机后端不可用，是否把这张图上传到云端抠图（约 ¥0.002/张）"，并说明会外传原图。
6. `risk=dangerous` 且 `side_effect=irreversible` 的能力，**不允许从对话执行**，只保留 UI 手动入口。

## 11. 错误、降级与幂等

- 后端按 `cutout-settings.json` 的 `order` 降级，单个后端异常只记录不阻塞下一个（已有实现可照搬）。
- **降级不越过授权**：`order` 里排在云端之前的后端全部失败时，进入 `needs_approval`，不是自动上云。
- **浏览器 WASM 只在有活动会话时执行**：它依赖页面里的算力，不能进入后台队列；无浏览器会话时直接返回错误说明，不允许静默排队等待。
- 幂等靠 `job_id`（含 owner）+ 每 job 一把跨进程锁，防双击与多入口并发。
- 失败必须写清"哪个后端、什么原因"，禁止只回"失败请重试"。

## 12. 单能力验收清单

新增一个能力必须全部满足：

- [ ] 有 `MANIFEST`，`one_liner` ≤ 25 字，`parameters` 必填项 ≤ 3
- [ ] service 函数可被 UI 路由与 adapter 同时调用，路由里无业务分支
- [ ] 目录里能被 `list_capabilities` 检索到（golden prompt 命中）
- [ ] **端到端闭环**：一句话 → 任务提交 → 进度/产物回显 → 下一轮用产物 `ref` 换模型重跑
- [ ] 超时后 `job_status` 能续查；关页重开、新会话仍能恢复
- [ ] `status/cancel/artifacts` 均校验 owner，越权访问返回明确错误
- [ ] 重试语义正确：失败后 `retry=false` 返回原错误，`retry=true` 生成新 attempt
- [ ] 云端分支：无 grant 时不发包、不谎报、返回 `needs_approval`；有 grant 时只发包一次
- [ ] 一个自动化测试（参考 `tests/test_agent_tools.py`），覆盖命中、执行、超时、越权、未授权云端五种
- [ ] `docs/shared-module-catalog.md` 或本文附录登记入口

## 13. 迭代路线

| 阶段 | 内容 | 完成门槛 |
| --- | --- | --- |
| P0 基线 | 20 条 golden prompts，记录当前命中率 | 有可复跑的基线数字 |
| **P1 首期闭环** | 能力目录 + 四元工具 + `image_cutout` + **最小 service（submit/status/settle）+ 产物回显** | 一句话抠图 → 产物回显 → 用产物 `ref` 换模型重跑，全链路可复现 |
| P2 service 抽净 | 路由改为调 service，业务分支全部下沉 | UI 侧零新增逻辑，行为不变 |
| P3 job 通用化 | 归属隔离、跨进程锁、重试与迟到结果 | 多入口并发不重复提交；越权读取被拒 |
| P4 授权与开关 | 云端 grant、`needs_approval` 文案、用户禁用开关 | 关掉的能力在目录与执行两处都不可用；未授权云端请求 100% 被拦 |
| P5 插件工具迁移 | `agent_plugin_tools` 改为目录条目，单列验收 | 节点数增加时请求体不随之线性增长 |
| P6 治理 | 合并同类、重写 `one_liner`、按频率排序 | 正确能力命中率 ≥ 80% |

P1 必须在同一阶段里带上 service 与状态查询——只做"注册 + 提交成功"不算跑通，这也是 v1 的排序错误。

> P1 状态（2026-12-02）：已完成，实测与遗留见 §19。P2 起未动。

## 14. 度量方法

指标必须拆开，否则无法区分"模型会调用工具"和"模型选对了工具"：

| 指标 | 定义 | 取数 | 目标 |
| --- | --- | --- | --- |
| `first_tool_call_ok` | 首个调用落在允许集合内（合法的首个调用**可以是** `list_capabilities`） | golden prompts | ≥ 95% |
| `correct_capability_selected` | 最终执行的能力 == 期望能力 | golden prompts | ≥ 80% |
| `time_to_first_token` | 请求到首字 | 日志打点 | 不因能力增加而上升 |
| `time_to_first_tool_call` | 请求到首个工具调用 | 日志打点 | 同上，与上一项**分开记录** |
| `time_to_artifact` | 请求到产物可访问 | job 时间戳 | 抠图 ≤ 30s（本地 ONNX） |
| 目录 token | 常驻段 tokenizer 计数 | 构建期 | ≤ 600 |
| 平均展开 schema 数 | 每 run 的 `get_capability` 次数 | 打点 | ≤ 2 |
| 未授权云端拦截率 | 无 grant 的云端请求中被正确拦截的比例 | 单测 + 打点 | 100% |
| 失败率 / 降级率 | 按 job `backend` 分组 | job 统计 | 失败 ≤ 5% |

数字以实测为准，估算值不得写进对外结论。

## 15. 代码落点

新增：

- `core/capability_catalog.py`：索引、检索、四个 handler、执行时二次权限校验
- `core/cutout_service.py`：从 `core/image_cutout.py` 抽出的 service（含 `request_grant` / `settle`）
- `core/agent_jobs.py`：通用 job 读写、跨进程锁、TTL 与 `superseded` 处理
- `tools/capabilities/image_cutout.py`：能力声明
- `tests/test_capability_catalog.py`、`tests/test_cutout_job_isolation.py`

修改：

- `core/agent_runtime.py::run_model`：注册四个元工具；复用 `settle_job` 的等待与事件模式
- `core/agent_plugin_tools.py::plugin_tools`：改为只产出目录条目（P5 单独做）
- `core/image_cutout.py`：路由改调 `cutout_service`，行为保持不变
- `static/modules/settings.js`：设置页加"允许 AI 调用"开关（写 `PolicyContext.allowed_tools`）

迁移顺序：先 P1（最小闭环，service 与 status 同批），再 P2 抽净路由，**不要同时改路由和注册层**。

## 16. 附录 A：抠图端到端时序

```
用户：帮我把这张图去背景
  ↓
模型：list_capabilities("去背景")        → image_cutout
模型：get_capability("image_cutout")     → 参数 schema
模型：call_capability(image_cutout, {ref:"attach:xxx"})
  ↓
adapter → cutout_service.submit()
  ↓  comfyui 掉线 → onnx 可用 → 直接出结果（无需授权）
  ↓  若 onnx 也不可用：
       job 置 needs_approval，返回文案"是否上传云端（约 ¥0.002/张）"
       用户确认 → 服务端签发 grant（绑定 owner+job+source+params+backend）
       cutout_service 校验 grant → 才向云端发包
  ↓
call_capability 原地等待（8s 间隔，不耗模型调用），持续发 progress 事件
  ↓  超过 timeout：返回 still_running + job_id
模型：job_status(job_id) → done + artifacts
  ↓
产物回显，下一轮用 artifact:<id> 换模型重跑
```

## 17. 附录 B：golden prompts 模板

放在 `tests/fixtures/capability_prompts.json`：

```json
[
  {"prompt": "帮我把这张图的背景去掉", "attach": "image",
   "expect": {"first_call_may_be": "list_capabilities", "capability": "image_cutout"}},
  {"prompt": "这个人物抠出来，要保留头发细节", "attach": "image",
   "expect": {"capability": "image_cutout"}},
  {"prompt": "再抠一次，换个模型", "context": "上轮 image_cutout 产物",
   "expect": {"capability": "image_cutout", "must_use_ref": "artifact"}},
  {"prompt": "把图放大两倍", "attach": "image",
   "expect": {"capability": "image_upscale", "pending": true}}
]
```

`pending: true` 表示能力尚未实现，用于观察模型是否会调用不存在的工具（这类幻觉计入基线）。

## 19. 第一轮实现进度（P1，2026-12-02）

**已落盘并通过验证**

| 模块 | 文件 | 状态 |
| --- | --- | --- |
| job 存储 | `core/agent_jobs.py` | 原子写、TTL 30min、`job_lock`（线程锁 + `msvcrt`/`fcntl` 文件锁）、`artifact_path` 校验账号前缀 |
| 抠图 service | `core/cutout_service.py` | `submit/status/cancel/artifacts/settle` + `request_grant`/`_grant_valid` |
| 能力目录 | `core/capability_catalog.py` | `MANIFEST` 扫描 + 四个元工具 + 执行前二次权限校验 |
| 能力声明 | `tools/capabilities/image_cutout.py` | `ref` 唯一必填，`may_upload_offsite=True`，600s 超时，`needs_approval` 附授权链接 |
| 注册 | `core/agent_runtime.py` | plugin 块之后注册，受 `read_only_mode` 与 `allowed_tools` 白名单约束 |
| 授权入口 | `core/image_cutout.py` | `POST /api/image-cutout/grant`、`GET /api/image-cutout/job/{id}`、`POST /api/image-cutout/job/{id}/cancel` |
| 授权页 | `static/cutout-approve.html` | 显示原图、云端服务、费用，确认后 `POST /grant` 并轮询到出图 |

**实测数字（真机型）**

- 端到端：`call_capability('image_cutout', {ref:'output:<账号>/image/zimage/2026-10-26/...png'})` → ONNX 后端出图 **13.71s**，`status=done`，`artifacts[0].url` 可读、RGBA、透明像素 69.8%。
- 云端授权链（本地假云端、真实适配器）：授权前 `execute` 抛 `ApprovalRequired`、云端收到 **0** 个请求；`request_grant` 后 `resume` 出图、云端收到 **1** 个请求（`Bearer test-key`，4.59MB 原图）；再 `retry` 重跑不直接上传，重新要求授权（grant 一次性）。
- 测试：`test_capability_catalog.py` **20 例**（含授权路由 5 例、超时返 `still_running`、新会话按 job id 复查）、`test_agent_integration.py` 13 例、`test_image_cutout.py` 18 例；连同 `agent_tools/policy/runs/api_compat/startup` 合计 **136 passed / 111 subtests**（第二轮后为 141，见 §20）。
- 后台重启生效：`/api/ready` → `{"ready":true}`；`GET /api/image-cutout/job/<id>` 无会话返回 **401**（账号由 `main.account_dirname()` 从会话取，不接受客户端自报）。

**调试中修掉的真实缺陷**

1. `artifact_path` 原先只校验"在 OUTPUT_DIR 内"，跨账号 URL 能解析成功 → 现要求首段路径等于本账号目录名，越权返回 `None`。
2. `submit(retry=True)` 对 `done` 记录直接早退，重试拿不回新 attempt → 现 `retry` 一律绕过终态短路。
3. `needs_approval` 状态下补 grant 后再次调用会提前返回 → 现继续走 `run()` 续跑。

**已知取舍**

- 授权后 `resume` 靠记录里的 `ref` + `params` 复现，因此 job 记录多存这两个字段（`public()` 不对外暴露），否则点击授权时拿不到源图。
- `POST /grant` 在请求内起后台线程跑任务，成功的落盘由 job 记录承载；进程若在此刻被杀，任务会停在 `processing` 并在 30 分钟后转 `error`，不会谎报完成。

**当时未完成（部分已由 §19 补上）**

- ~~`/api/image-cutout` 路由仍走旧的 ComfyUI 编排~~ → 降级链已在 §20 合并到 service，ComfyUI 提交编排仍在路由。
- 对话内真实触发（模型自行选择抠图、审批链接如何呈现给用户）尚未人工观察；跨实例共享目录下的锁互斥未实测。
- 授权页在真实浏览器里只验证了静态可达与 JS 语法，未走完整点击流程（缺真实云端 Key）。
- `tests/test_route_inventory.py` 基线文件在本轮之前就已漂移（缺 `/api/packs`、`/api/mcp/*` 等 43 条），与本方案无关，未处理。

## 20. 第二轮：页面路由与能力合并（2026-12-02 晚）

**做了什么**

1. **降级链只留一份**：`image_cutout._engine_cutout` 不再自己调 `cutout_engine.run`，改为 `cutout_service.submit_data → run`。ComfyUI 的提交编排仍在路由里（它有自己的模型目录、工作流图、WS 进度），但"ComfyUI 不可用之后怎么办"现在只有 service 一处。
2. **页面也受授权门约束**：`_engine_cutout` 捕获 `ApprovalRequired` 后返回 `{status:'needs_approval', job_id, approve_url}`；`image-cutout-client.js` 弹浏览器 confirm，用户同意才 `POST /grant`，随后改用 `/api/image-cutout/job/<id>` 轮询到产物。以前页面会静默上传，现在不会。
3. **新增 `background` 参数**：`transparent`（默认）/`white`/`black`/`#RRGGBB`，在 `_finish` 里用 PIL 合成。底色进入 `params_digest`，所以换底色是另一个 job，不会命中缓存的透明图。模型侧只需传 `background`，不需要额外工具。

**真机复核（ONNX，非 mock）**

- `start_cutout(url='/output/zhengyuliang/image/zimage/2026-10-26/...png')` → `status=done`、`backend=onnx`、产物 `/output/zhengyuliang/抠图/a65e32c2….png`；旧轮询 `GET /api/image-cutout/<key>` 仍返回同一 url，页面契约没破。
- 服务侧 job 目录里出现同名 job 记录，说明页面与 AI 现在共用同一份状态。
- 底色实测（同一张 2304×1728 原图）：`background` 缺省 → RGBA、左上角 `(12,27,42,0)`；`background=white` → RGB、左上角 `(255,255,255)`；两个 job id 不同，没有命中彼此缓存。
- 期间发现 `models/cutout` 被清空（214MB 权重不见了，来源未查明），已用 `tools/fetch_cutout_onnx.py` 重新下载并复核出图。

**测试**：`test_capability_catalog.py` 增到 **24 例**（页面降级成功/授权两种形态、底色合成与 job 身份、超时、越权、跨会话），连同 `image_cutout/integration/tools/policy/runs/api_compat/static_cache/startup` 合计 **146 passed / 111 subtests**。

**查看入口（设置 → 能力目录）**

- 后端：`GET /api/capabilities`（只读，需登录，`main.account_dirname()` 兜底，无会话 401）、`GET /api/capabilities/{name}`。返回能力清单 + 参数 schema + 风险/上云/费用/超时 + 后端就绪情况；能力探测失败不影响页面。
- 前端：`static/setting/capability-settings.html`，挂在 `index.html` 的 `frame-capability-settings` iframe，入口是设置面板里的「能力目录」卡片（`settings-capability-btn` → `showSection('capability')`）。页面只读，不做开关——是否启用由 `allowed_tools` 与技能白名单决定，页面只显示"当前账号可见"。
- 测试：`tests/test_capabilities_api.py` 5 例（清单、后端就绪、探测失败不影响页面、未知能力 404、单项详情）。
- 已知与本轮无关的失败：`test_frontend_static` 有 2 例（`canvas-all.js` 已不存在、`index.html` 的旧版本注释被删）、`test_loading_performance` 1 例（NoCacheStaticFiles 测试桩的 `StaticFiles` 未注入），都在本次改动前就红。

**仍未做**

- ComfyUI 的模型目录、工作流提交、WS 进度仍在路由里，没下沉成 service 的 `comfyui` 后端；这一步会牵动 `kuotu.html` 的模型选择交互，需要真机点一遍才能动。
- 页面上的"换模型重抠"仍走旧 `retry` 语义，和 service 的 `attempt` 是两套记录（各自幂等，但目前不共享 attempt）。
- `tests/test_route_inventory.py` 基线仍漂移（本轮之前就存在）。

## 21. 遗留决策（开工前需拍板）

1. 云端上传是否需要额外的合规提示（源图含人脸/证件时），文案与触发条件未定。
2. 桌面端与局域网共享同时在线时的跨进程锁实现，选文件锁还是单实例服务代理。
3. 浏览器 WASM 是否允许"前台排队"（用户切走后仍在页面里跑）——当前方案倾向禁止。
4. `job_status` 的可见范围：是否允许同账号下其他会话查询任意 job，或只允许同 run。

## 22. P1.1：把"只有抠图一个能力"补成四个

用户看到设置页只有一张能力卡，问"为啥只有两个/只有一个"。根因不是渲染：`tools/capabilities` 下只有 `image_cutout.py` 一个带 MANIFEST 的模块，其余功能（生图、像素化、翻译……）都只是 router，没有能力声明。

**新增三个能力**

| 能力 | 做什么 | 风险 | 上云 | 产物 |
| --- | --- | --- | --- | --- |
| `pixelize_sprite` | 图片 → 像素风 SVG（可带 8 倍预览 PNG） | mutating | 否 | SVG + PNG |
| `text_translate` | 文本翻译（12 语种） | mutating / side_effect=none | 是（发到已配置的翻译渠道） | 无文件 |
| `image_generate` | 文生图（走已配置生图平台） | external_paid | 是 | 图片 |

- 三个适配器都只做参数映射，业务仍在原处：像素化复用 `tools/pixelize.py` 的 flood-fill/量化/`<rect>` 输出；翻译复用 `routers/translate.py` 的渠道与缓存；生图复用 `main.build_online_image_result`（provider/模型/用量/落盘都在里面）。
- 新增 `core/capability_jobs.py`：非抠图能力共用的 job 记录（复用 `agent_jobs` 的原子写、跨进程锁、TTL、`attempt` 语义），只留 `submit/mark/finish/fail` 四个函数，避免每个能力各写一份 `_finish`。
- `image_generate` 超时返回 `still_running` + `job_id`，后台任务完成后由 `_settle` 写回 job，`job_status` 能查到；失败一律落 `error` 并把原因写进 `error`，不会假装成功。

**顺手修掉的真实缺陷：产物 URL 会被搬迁搬坏**

`_save_png` 之前写 `output/<账号>/抠图/`，而 `core/media_migration.py` 下次启动会把这类目录搬到 `output/<账号>/image/cutout/<日期>/`，且改写范围只覆盖历史/画布记录，**不改 job JSON**——于是 job 里存的 artifact URL 变成死链（实测：`116843aefb68da6f_2b981154.png` 被搬走后，`output:…/抠图/…` 的引用直接解析失败）。已改为抠图与像素化都走 `core.media_paths.resolve_media_dir`，直接落注册表目录。

**验证**

- 单测：新增 `tests/test_capabilities_extra.py` 15 例（目录含四个能力、像素化产物/幂等/坏参数/网络引用拒绝、翻译渠道映射与失败可读、生图成功/失败/空返回/空 prompt、跨账号读文件被拒）；连同既有能力/接口/agent/抠图用例合计 **75 passed**。
- 真机：`pixelize_sprite` 对 2304×1728 原图 4.9s 出 SVG+PNG（17 色）；对已抠好的鹿形角色 `96x96` 4.5s 出图，目视边缘与配色正常；`grid` 进 `params_digest`，换网格是另一个 job。
- `GET /api/capabilities` 实机返回四张能力卡与三个后端（`comfyui` ready=False/能力未接、`onnx` ready=True、`remote` ready=False）。
- **未实测**：`image_generate` 与 `text_translate` 的真实计费调用（单测全部打桩，避免消耗额度）；真实 LLM 对话里模型自发选能力的表现仍未验证。

**已知遗留**

- `image_generate` 暂不支持参考图（图生图），要接需先把 `ref` 解析成 `/output/...` URL 再塞 `reference_images`。
- 像素化默认 `48x56` 适合 Q 版立绘；细节多的图建议 `96x96`（实测差别明显）。
- ComfyUI 仍未下沉为 service 后端，`image_cutout` 的能力路径不会走它。

## 23. 能力目录改成卡片样式（按用户给的参考页）

用户反馈旧页面"信息太多、很多是给 AI 看的"，并给了参考样式（CLI 工具页：顶部状态条 + 三列卡片）。改版原则：**页面只回答三件事——有哪些能力、现在能不能用、参数是什么**；风险枚举、幂等策略、超时、元工具名这些模型侧信息不再上屏。

**接口补充（`routers/capabilities.py`）**

- 每个能力多两个字段：`label`（中文名，来自 MANIFEST 新增的 `label`：抠图/文生图/像素化/翻译）与 `state: {ready, text}`。
- `state` 的探测全是本地读配置，不发请求：抠图看有没有 `capability=True` 且就绪的后端；文生图看 `main.load_api_providers()` 里有没有带 `image_models` 且拿到 Key 的平台；翻译看 `load_translate_config()` 的渠道是否填全；像素化恒为「本地可用」。
- 任一探测抛异常都降级成"未配置"，不会让整页 500。

**页面（`static/setting/capability-settings.html`）**

- 顶部：标题 + 一行说明；运行状态条：`4 能力`、`x 可用`、`y 待配置`、刷新按钮，下面一行后端 chip（`onnx · 就绪`、`remote · 未就绪`、`comfyui · 未就绪 · 未接`，具体原因收进 `title`）。
- 卡片：方块图标（中文名首字）+ 中文名 + 状态圆点（绿=可用/琥珀=待配置）+ 一行 `调用名 · 状态` + 两个标签（本地/会上云、图片）+ 底部「参数 N ›」。
- 参数默认收起，点开才是「参数名 / 一句话说明」，必填项标 `*`；不再展示类型枚举、风险、幂等、超时、复制调用名。
- 网格 `align-items:start`，展开一张卡不会把同行其他卡拉高。

**验证**：`test_capabilities_api.py` 增到 7 例（每张卡有 label 与 state、平台/翻译未配置时显示待配置）；能力相关 52 passed；页面用 Playwright 拿真实接口数据截图核对（`docs` 未附图片，截图在会话里）。

**已知**：设置面板里的入口卡片、iframe 尺寸未动，只改了 iframe 内部页面；`?v=` 提到 `20261202cap3` 让已打开的页面重新加载。

## 24. 字号：设置里加「文字大小」，工具页统一不再被压小

用户反馈"文字太小"，并要求在主题设置里加字号、所有工具页字号统一。查下来有两个叠加原因：

1. 能力页本身最小字号写到了 10.5–11.5px，偏小；
2. 更关键的是 `theme.js` 的自动缩放：设置里的工具页是独立 iframe（宽度 ~900px），`autoScale()` 按 `min(w/1500, h/940)` 算出 **0.68**，整页被 `transform: scale(0.68)` 压扁——设计稿 12px 实际只有 8px。这才是"小到看不清"的主因。

**改动**

- `theme.js` 新增文字大小：`studio_text_scale`（small 0.9 / normal 1 / large 1.15 / xlarge 1.3），`window.StudioText` 提供 `get/apply/set`，并通过 `postMessage({type:'studio-text-size'})`、`storage` 事件同步给所有 iframe。
- 内嵌页（`html.in-settings` / `html.embed`）直接 `data-studio-scale="off"`，退出自动缩放；再用 `zoom` 应用文字比例。主窗口不动——它有自己的「界面缩放」。
- 设置 → 外观 → 界面手感 新增「文字大小」分段控件（小/标准/大/特大），值存在 localStorage，改完立即广播到已打开的 iframe，不需要重开页面。
- 能力页字号整体上调一档：标题 22、卡片名 15、正文 12.5、标签 11.5、参数说明 12。

**验证**

- Playwright 实测（1024×900，`?embed=1`）：`normal` → `data-studio-scale=off`、`zoom=1`、无横向溢出；`large` → `zoom=1.15`、仍无横向溢出。
- 另外抽查 `cli-settings.html`、`mcp-settings.html`：同为 `zoom=1.15`、`scrollWidth == 1024`，布局没被撑破。
- `node --check` 通过；`tests/asset-versions.test.mjs` 通过；`theme.js` 哈希与 46 个 HTML 引用同步更新（`cab9156589bd66fd`）。

**注意**

- 这套只作用于**设置里的工具页**（iframe 文档）。主窗口（index.html）的文字仍由「界面缩放」控制，两者互不叠加。
- 若以后有页面不自带 `in-settings` / `embed` 判定，需要自己补，否则拿不到字号。

**覆盖补齐（同日）**：`angle.html`、`online.html`、`random-panel.html`、`wildcard-settings.html` 原本没有 `in-settings / embed` 判定，补上一段内联脚本后，设置里 10 个工具页全部跟随「文字大小」。Playwright 复测：三者 `zoom=1.15`、`scrollWidth == 1024`、无横向溢出。

## 25. 字号改成"分级 + 全文可调"，不再整页缩放

用户补充要求："所有都能调节，但要区分不同文字的尺寸、不同级别的文字尺寸"。整页 `zoom` 做不到——它把间距、卡片宽度一起放大，等于拿布局换字号；而且大档下卡片会从三列变两列。

**新机制（`theme.js`，全部文档生效）**

- `TEXT_SIZES`：`small 0.9 / normal 1 / large 1.25 / xlarge 1.45`。
- `TEXT_TIERS`：按元素**原始 computed 字号**分六级，每级给不同增长权重——`caption ≤11.5 (1.0)`、`small ≤13 (1.0)`、`body ≤15.5 (0.92)`、`subtitle ≤19 (0.78)`、`title ≤26 (0.62)`、`display >26 (0.45)`。小字跟得最紧，大字稳住，层级不会被拉平，也不会把容器撑破。
- 实现：`applyTextSize()` 遍历 `body *`，只取**直接含文本节点**的元素（避免 em/% 层层叠加）；先统一快照原始 `font-size`/`line-height` 再写内联 px，原始值缓存在 `WeakMap`，重复应用不叠乘；祖先已放大时用 `data-fs-factor` 折算回原始值。`normal` 档直接清掉内联样式。
- `MutationObserver`（childList/characterData，180ms 防抖）负责流式新内容与动态卡片。
- `data-fs-skip` 属性可让子树退出；`--studio-text-scale` 变量照旧暴露。
- 移除了 `root.style.zoom`，内嵌页仍标 `data-studio-scale="off"` 以退出自动缩放。

**实测（1280×900，拦截 `/api/capabilities` 真 payload）**

- 能力页 `normal`：h1 22 / 正文 12.5，0 个节点被改；
- 能力页 `large`：h1 25.4 / 正文 15.6（47 个节点），仍是三列卡片、无横向溢出；
- 在线生图页 `large`：正文 11.8→12.5、下拉 13.8，画布与按钮布局不变、无裁切；
- `theme.js` 哈希 `5dcb8a7d725bdb18`，45 个 HTML + `asset-versions.json` 已同步；`node --check`、`tests/asset-versions.test.mjs` 通过。

**仍然存在的边界**

- 主窗口需要登录，`/` 当前是登录页（只加载 `login-theme.js`），所以主窗口的字号效果**未实测**；登录后走同一份 `theme.js`，理论上一并生效。
- 画在 canvas / 图片里的文字不参与；页面里再嵌一层 iframe 需要它自己也加载 `theme.js`。

## 26. 调字号不改界面尺寸：跳过控件、锁行盒

用户要求"调文字尺寸时界面不要变、按键和图标尺寸也不要变"。做法三条：

- **跳过骨架元素**：`button / .btn / [role=button] / select / option / summary / label.check / [class*=icon] / i / .chip / .tag / .badge / canvas / svg / input` 整块不参与缩放，按钮文字、图标、标签都保持原尺寸。
- **锁行盒**：用 `Range` 实测一行的高度（`line-height: normal` 读出来是字符串，猜比例会让标题/卡片长高），把行高写成原来的 px，无单位行高不再跟着字号一起长。
- **只在放不下时才顶行高**：放大后字形超过原行盒 1.06 倍才把行高提到 `1.1 × 新字号`，否则一律保持原行高。
- 对话正文（`.chat-user/.chat-asst/.chat-reply`）也整块跳过：它有自己的 `--chat-text-scale` 和 15px 版式，再被层级放大会显得太大。

**实测（1280×900）**

| 观测点 | 标准 | 大 | 特大 |
| --- | --- | --- | --- |
| 刷新按钮 | 51×26 / 12.5px | 51×26 / 12.5px | 不变 |
| 下拉框（在线生图） | 219×34 / 11px | 219×34 / 11px | 219×34 / 11px |
| 卡片 | 339×151 | 339×152 | — |
| 标题 | 22px / h30 | 25.4px / h28 | — |

按钮、下拉、图标零变化；卡片只在文字换行时差 1px。

- `theme.js` 哈希 `0201f947499af066`，45 个 HTML + `asset-versions.json` 已同步，`tests/asset-versions.test.mjs` 通过。

## 27. 角色性格三层整合（心性 / 输出倾向 / 对外）

原来同一件事有四个入口：`yuan`（心性，一句自然语言）、`traits`（四维滑条，只以 `风格：50 / 50 / 50 / 50` 数字注入）、`public_face`（对外口吻）、`identity`（整段人设）。四个数字对模型近乎无效，心性实际上在替 traits 干活。

- **分工**：心性 = 怎么想（思考路径）；输出倾向 = 写多细、多主动（由 traits 生成）；对外 = 口吻。三者不再互相越界。
- **traits 落文字**：`core/persona_runtime.py` 新增 `TRAITS_AXES` 与 `traits_line()`，≤40 取左极、≥60 取右极，不足 2 项（全中位）直接不写，输出如 `输出倾向：偏严谨、偏详尽、偏听命。`；`风格：50 / 50 / 50 / 50` 永久移除。
- **注入前去重**：`YUAN_HINTS` 检查岗位规则/身份/对外/规范里是否已经写了同义做法（如“先拆需求”对应 明），命中则不再叠一句心性，避免模型两头猜。
- **显示与生效对齐**：前端 `viewPersona` / 详情镜像不再用 `|| 'hanako'` 兜底，缺省显示「未设置（只按岗位规则走）」，与后端“空则不注入”一致；自动档案新增「输出倾向」一项，直接显示实际注入的文字（`traitsText()` 与后端同口径）。
- 验证：`build_context` 实测 —— 提示词含“先拆需求”时 `心性` 被跳过、`输出倾向：偏严谨、偏详尽、偏听命。` 正常追加；`[50,50,50,50]` 不产生任何噪音行。内联脚本 `node --check` 通过。
## 28. 心性补齐与可点选

- **数据**：新增 `tools/persona_yuan.py`，只补空值（幂等），职业/名字优先、提示词兜底，避免提示词里的“美术/策划”把所有人推成同一档；`material` 素材类跳过。写回前备份 `personas.json.bak-<时间戳>`。实测结果：89 条中补 82 条 —— 明 47 / 奶油 30 / 花子 5（原 3 + 补 2）/ 空 3 / 空值 4（素材类）。
- **交互**：自动档案底部新增「心性」五格（未设置 + 四档），点选即 `savePersona` 落库并原地刷新；去掉原来只能靠 AI 生成、未设却显示成花子的兜底。
- 验证：`role-yuan` 行 834×24，五格各 158px 同一行不折（`sameLine: true`）；`node --check` 通过；`build_context` 抽查顾执/沈澜/顾临/韩舟分别注入 空/明/花子/奶油。
## 29. 心性改名：从代号到说明

`花子 / 奶油 / 明 / 空` 是内部代号，看不出含义，改为直白命名（键值仍保留 hanako/butter/ming/kong，不影响存量数据）：

| 键 | 新名称 | 悬停说明 |
| --- | --- | --- |
| hanako | 感受+判断 | 感受和判断一起走，最像真人 |
| butter | 先感受 | 先凭感受和直觉判断，再给结论 |
| ming | 先推理 | 先拆前提再动手 |
| kong | 只给结果 | 不写内心独白，直接给结果 |

- 前端 `YUAN` 表从字符串改成 `{name, hint}`，chip 用 `name`、`title` 用 `hint`。
- 后端 `YUAN_LINES` 同步去掉代号：注入变成 `心性：只给结果，不写内心独白`，不再出现「奶油」这类无法理解的名字。
- 验证：五格各 158px 仍在同一行（`sameLine: true`）；`node --check` 通过；四档注入文案实测见上表。
## 30. 心性改成滑条

- 五个选项（未设置 / 感受+判断 / 先感受 / 先推理 / 只给结果）从并排 chip 改成 `<input type="range">` 五档滑条：轨道左段按档位填强调色，拖动实时预览、`change` 才落库；刻度文字绝对定位在 0/25/50/75/100%，与滑块中心对齐（等分格子会偏半个格）。
- 踩坑：`theme.css` 用 `html.studio-theme-dark body input[type=range]::…track { background: … !important }` 统一了暗色 range 皮肤，普通类选择器压不住，轨道会变成灰条；本地规则同样加 `!important` 才生效。
- 验证：滑条 804×14、整行 834×30；25% 档时滑块中心与「感受+判断」文字中心重合（4x 放大截图确认轨道为实线，缩放后的虚线是降采样假象）。
## 31. 心性写成可执行约束

一句话的心性（如“只给结果，不写内心独白”）在实测里几乎被岗位规则淹没，模型读不出可执行含义。改为每条心性 2–3 条硬约束，注入格式与「习惯」一致：

```
心性（怎么想，照着做）：
- 只给结果，不写内心独白
- 不输出思考过程，不写“让我想想”“我觉得”，不解释你是怎么得出答案的
- 需要理由时只补一句，不展开推理链
```

- 四档都补了可观察动作：感受+判断（先感受再判断、不一致要说）、先感受（开头一句直觉）、先推理（先写前提、缺前提就问）、只给结果（禁止思考过程）。
- 去重逻辑保留：岗位规则里已写同义做法时仍跳过。
- 实测：顾执/沈澜/顾临/韩舟分别注入四档对应块；85 个非素材角色当前 85 个都会注入、0 个被去重。
## 32. 对话里的职业标签与“心里话”提示条

- **职业标签**：`chat-party-run.js` 的 `decorateSpeaker` 在名字后追加 `.member-head .member-role`，取值顺序 `reply.occupation → persona.occupation → ChatPartyPicker.occupationOf(owner)`；单聊走 `decorateSoloSpeaker`（拿到 persona 对象），群聊走 picker 兜底。`chat-party-picker.js` 新增 `occupationOf(id)` 暴露职业查询。实测：名字 28px、标签 82×21 紧跟其后、基线同一行。
- **心里话提示条**：思考块 `<details class="chat-think">` 里多一个 `.chat-think-voice`（`chat-transcript.js` 一次性创建，样式在 `zimage.css`），左侧 2px 强调色 + 7% 底色，字号 11.5px。改为挂在 details.chat-think 之外（box.after(voice)），收起状态也常驻可见；paintReply 插入锚点改成 .chat-think-voice 优先，保证「思考过程 → 心里话条 → 回复正文」的顺序。
## 33. 心里话改成真内容：从思考里摘括号独白（已被 §34 取代）

- **问题**：`.chat-think-voice` 原来写死「这是 TA 没说出口的心里话」，每条消息都长一样，看着像模型每轮都在说同一句；真正的思考内容还在折叠块里，没有单独呈现。
- **两端配合**（对齐 openhanako 的做法：独白只留在 reasoning，正文按契约作答）：
  - 后端 `core/persona_runtime.build_context` 注入 `INNER_VOICE_LINE`：要求思考里先用（）写一句第一人称即时反应，只留在思考里，每轮重写；`yuan = kong`（只给结果）时不注入。
  - 前端 `pickInnerVoice()` 从 reasoning 里取最后一段 6-80 字的括号内容，写进 `.chat-think-voice`；取不到就整条移除，不再显示假文案。`（如 A、B）` 这类举例会被跳过。
- 取舍：取“最后一段”而不是第一段——末尾那句更接近它决定怎么回时的真实想法。多段时若末段太短（<6 字）回退到前一段。

## 34. 复刻 openhanako 的心里话：正文里的独白区块

§33 那条“从思考里摘括号句”的做法实测不成立，已作废：非思考型模型没有 reasoning 通道，界面上就只剩一条空提示条；模型也基本不按括号格式写。这次按 openhanako 的 yuan 机制重做，独白变成正文的一部分，由后端剥离。

- **输出契约**（`core/yuan_templates.py`）：hanako / butter / ming 各一套四池模板，要求“每条新消息的第一段输出”先写带标签的区块，写完再说正事：
  - `hanako → <mood>`：Vibe×1 / Sparks×3 / Reflections×3 / Will×2
  - `butter → <pulse>`：Vibe×1 / Echo×3 / Read×3 / Will×2
  - `ming → <reflect>`（沉思）：Premise×3 / Conduct×3 / Reflection×3 / Act×2
  - `kong` 无条目，契约不注入，也就没有独白
  - 模板里写明四个池子怎么影响回答（困惑→澄清、联想→补视角、质疑→承认不确定、意志→让张力参与），并要求意识流、不判断对错。
- **注入位置**：`core/persona_runtime.build_context(..., inner_voice=True)` 把契约放在 sections 最前，`心性（感受方式）` 紧随其后，`身份` 顺延；`core/yuan_templates.yuan_prompt()` 负责把「对方」「角色名」写进模板。契约**不参与**岗位规则去重——去重掉了就等于没有输出格式。
- **只给对话主链路**：`inner_voice` 默认 False。群聊（`core/party_engine`）、试聊、能力目录、非流式 `/api/chat` 都没有解析层，注入了只会把 `<mood>` 标签漏给用户。主链路两处打开：`routers/chat.py` 的 `trial_context(persona, message, inner_voice=True)`（真正拼 system prompt 的那条）和 `build_context(..., inner_voice=True)`（工具权限那条）。
- **流式解析**（`core/inner_voice.py`）：`InnerVoiceStream` 只在回复开头识别本档标签，开头允许空白；处理 `<mo` + `od>` 这类跨 chunk 的半截标签；正文中出现同名标签不动；未闭合时已写出的部分仍算独白。
- **SSE 与落库**（`routers/chat.py`）：`plain_stream` 与 `agent_stream` 都过同一套解析，独白走 `{"type":"inner","tag":...,"delta":...}`，正文走 `delta`；结束时写进 `assistant_message.inner` / `inner_tag`（`save_assistant` 直接 append dict，无需改存储结构）。正文用剥完的内容，`接口返回了空回复。`只在正文为空时兜底。
- **前端**：`chat-transcript.js` 新增 `paintInner(bubble, tag, text)`，生成 `.chat-inner[data-yuan]` 折叠块（标题 MOOD / PULSE / 沉思），顺序是「思考过程 → 心里话 → 正文」；旧的 `.chat-think-voice` 假提示条在 `paintThinking` 里顺手清掉。`chat-controller.js` 处理 `inner` 事件与历史 `msg.inner`，`done` 时以落库值为准。`zimage.css` 用 `--inner-accent` 变量按标签换色（mood 跟主题强调色、pulse #5BA88C、reflect #8BA4B4）。
- **踩坑**：`paintThinking` 里 `const box` + 新建分支没有回填，`box.open` 会抛 `Cannot read properties of null`，异常把同一轮后面的 `paintInner` 全带走（表现是心里话整块不出现）；改成 `let box` 并在创建后 `box = created`。
- **实测**（本机 `freeapi` / `deepseek-v4-flash`、`auto`）：顾临（mood）inner 359/303 字、Anima（pulse）265 字、白舟（reflect）3/3 命中，正文 0 处标签泄漏，`conversations/*.json` 里 `inner`/`inner_tag` 已落库；裴舟（kong）不产生独白。

## 35. 心里话收短：一句、最多两行

§34 那版把 openhanako 的四池（Vibe/Sparks/Reflections/Will 共 9–11 行）原样搬过来，实测一条消息的独白 300+ 字，比正文还长，视觉上把正文压下去了。改成只留“一句话”的口味，四池降级成“写什么”的提示，不再逐条列出。

- **契约**（`core/yuan_templates.py`）：`<mood>` / `<pulse>` / `<reflect>` 里只放 1–2 行、一句话最好、不超过 60 字，第一人称、像心里嘟囔；禁止写分析、步骤、方案、失败复盘，禁止复述对方的话；示例行改成「心里那一句，不加括号」，避免模型照抄括号。
- **前端**（`chat-transcript.js` 的 `paintInner`）：短句（≤90 字且 ≤2 行）渲染成 `.chat-inner[data-form="line"]`——一行旁白，不加标题、不折叠、带引号，灰色偏强调色；`-webkit-line-clamp:2` 兜住偶尔超长。模型写长了（历史消息里那条 4 池独白）仍退回 `details` 折叠块，旧数据不丢。
- **顺手做的兼容**：模型还会习惯性套一层（），“外面已经有引号”会重复，`paintInner` 里先剥掉首尾括号/引号。
- **实测**（freeapi / deepseek-v4-flash）：闻衡（mood）28 字、Anima（pulse）25 字、白舟（reflect）33 字，均 1 行，正文零泄漏。

## 36. 独白与思考的顺序：心里话 → 思考过程 → 正文

§34 定的顺序是「思考过程 → 心里话 → 正文」，实际渲染出来的却是「心里话 → 正文 → 思考过程」，思考被顶到了最下面。原因是三段各自插在 `.chat-reply` 前面，谁后画谁更靠前：

- `paintThinking` 先到（推理通道先流），此时还没有 `.chat-reply`，插到 `firstChild`，气泡里只有思考；
- `paintInner` 再到，同样插到 `firstChild`，于是变成「心里话、思考」；
- `paintReply` 建 `.chat-reply` 时锚点取的是 `.chat-inner`，插在心里话后面，最终成「心里话、正文、思考」。

- **收口函数**（`chat-transcript.js` 的 `orderParts`）：气泡里的三段固定成 `inner → think → reply`，用 `previousElementSibling` 判顺序，不对就按这个次序重新挂一遍；顺序正确时直接返回，流式每帧调用也不产生额外开销。
- **三处调用**：`paintInner`、`paintThinking`（新建时优先 `inner.after(created)`）、`paintReply`（锚点改成 `think || inner`）末尾都过一遍 `orderParts`，因此无论三段以哪种顺序到达、哪种形态（一句话旁白 / 长独白折叠块）都稳定。
- **踩坑**：上一轮把 `paintThinking` 里的 `box.querySelector('.chat-think-body')` 误改成 `bubble.querySelector(...)`，`.chat-think-body` 是 `details` 的子节点、不在气泡直系，取到 null 就抛异常；`tests/test_chat_presentation.cjs` 正好抓到这个，已改回 `box`。
- **实测**：用真 `zimage.css` + 真模块做了三种到达顺序的夹具（思考先到 / 心里话先到 / 长独白），DOM 均为 `inner > think > reply`，页面无报错；`test_chat_presentation` / `test_chat_reply_boxes` / `test_chat_stream` 全绿。

## 37. 角色记忆第二轮：通道回退、活跃沉淀、注入段名

第一轮审计的结论是「骨架对、跑不起来」：`ability-library/personas/` 下 `memory.json` 为 0，39 个带角色的会话里最长 7 轮（10 轮门槛没到过），`summaries/` 与 `auto_memory` 状态文件都不存在。三处硬伤：后台记忆写死 `comfly`（96 个角色都没配 `preferred_chat_model`，而 comfly 的 key 返回 `Invalid token`）、活跃会话摘要不进事实提炼、注入是一串没有段名的裸句。

- **渠道回退**（`memory_channel_candidates` / `_memory_llm`）：候选顺序为「调用方指定 → 角色推荐 → 上次成功的渠道 → 已启用且有对话模型和地址的渠道（跳过 `webai2api` 网页协议）→ comfly」；逐个试，成功即记住，失败把记住的那条清掉重排。所有记忆调用（提炼、双段摘要、日稿蒸馏）都改走这个入口，不再出现 `or 'comfly'`。
- **活跃会话沉淀**：`_summarize_active_role` 在推进 `active_cursor` 之后直接调 `_compile_auto_summary(..., daily=False)`，10 轮一批就落事实，不必等归档；`daily=False` 时不再写 `day`，避免把当天的每日巡检名额吃掉。
- **失败可见**：`record_memory_health` 把最后一次失败写进 `ability-library/memory_health.json`（时间、错误、渠道），`GET /personas/{name}/memory` 返回 `health`，记忆面板顶部显示一行红色提示；成功会清掉。
- **注入有结构**：四段在预算内加上 `【固定记忆】【画像记忆】【工作记忆】【时间线记忆】` 抬头，抬头本身也计入段预算，超预算就不加，保证 `estimated_tokens ≤ budget_tokens`。
- **召回兜底**：字面没命中且该段为空时，补最多 3 条未过期的 `explicit` 工作记忆——「继续上次那个图」这种不带原词的话也能拿到参数；兜底放在时间线之后挑，避免抢走该被日稿合并的条目。
- **容量与脱敏**：`MEMORY_LIMIT` 满了先清过期，再清最旧的未固定条目（`evict_memory_entries`），不再静默丢新记忆；入库前 `scrub_memory_text` 把邮箱、手机号、证件号、`sk-` 密钥、`api_key=` 换成占位符。
- **实测**：临时库里用真实对话素材跑 `summarize_persona_memory`，freeapi 通道产出 4 条（画像 / 工作 / 禁止项 / 时间线各一），召回文本带四段抬头，`explicit` 工作记忆在「继续上次那个」这种查询下也注入；PII 用例存成 `用户的邮箱是 [邮箱]，电话 [手机号]`；`MEMORY_LIMIT` 写满 80 条后再提炼会淘汰最旧一条。`pytest tests/test_persona_memory.py` 28 项全绿。
- **仍是空的**：本机 96 个角色只有 1 个有会话，内容全是「你好」，模型正确返回 `[]`——链路通了但还没有可记的素材；矛盾消解（openhanako 的 dream / revision）、`week→longterm` 折叠、运行时记忆检索工具仍未做。



## 38. 角色记忆的全局规则层与工作范围推断

角色记忆原来是纯 per-persona 的：一条「不要用真人肖像」要写进 96 个 `memory.json`，改一次全库都要改。这一轮补了两件事：跨角色复用的全局规则，以及让「帮我出张图」这种话也能命中工作参数。

- **全局规则**（`global_memory_path` / `assemble_persona_memory(..., memory_global=True)`）：存在 `ability-library/global-rules/memory.json`（正文按既有事实库格式落在同目录 `memory/facts.md`），和角色文件完全分离，因此不会被单角色的容量淘汰或「总结最近对话」改写。
- **注入位置**：新增 `global` 段，抬头 `【全局规则】`，排在所有段最前、不看相关性；预算独立 300 token，挤不到角色自己的固定/画像/工作记忆。`_MEMORY_BUDGETS` 总和从 1800 变 2100。
- **接口**：`GET /api/packs/memory/global`、`POST`（`{text}`，入库前过 `scrub_memory_text`）、`DELETE /api/packs/memory/global/{id}`；改的是同一份文件，走 `edit_persona_facts` 的锁与外改检测。
- **前端**：记忆面板顶部加 `.memory-global` 一块（标题 + 现有规则 + 删除 + 新增输入），召回预览的分段列表补上「全局规则」。实测打开顾临的记忆页，全局块正确显示 1 条规则、无控制台报错。
- **工作范围推断**（`infer_memory_scope`）：从话里认「图/画/海报」「视频/短片」「3D/模型」「游戏/关卡/数值」，`recall_persona_memory` 自动带上 scope；工作段兜底会优先挑同 scope 的 `explicit` 记忆，并跳过已被日稿合并的条目，认领后从时间线里摘掉同一条原文，避免重复注入。
- **实测**：`pytest tests/test_persona_memory.py` 31 项全绿；线上 `GET /packs/personas/game:systems-designer/memory/debug?q=帮我出张图` 输出 `【全局规则】→【固定记忆】→【画像记忆】→【工作记忆】→【时间线记忆】`，324/2100 token；没有记忆的角色（`game:default`）只拿到全局那一条，42 token。

## 39. 对齐 openhanako：项目规则层 + 静态/动态分段

对照 `H:\AI-Tools\openhanako` 的注入链（platform → environment → user.md → AGENTS.md → 样貌 → 行为指南 → 工作区说明 ── cache 分界线 ── 记忆规则 → pinned.md → memory.md → 会话时间），islechain 原来只有「记忆」一块，规则也塞在记忆里。这一轮补了两处结构差距。

- **项目规则层**（`project_rule_sources` / `project_rules_text`）：工作目录是**全局设置**，不是角色字段——存 `ability-library/workspace.json`（`{"workdir": ...}`，读写走 `read_workspace_settings` / `write_workspace_settings`，接口 `GET/PUT /api/packs/workspace`），页面入口在记忆面板全局块的「工作目录」一行。`PersonaEdit` 已删 `workdir`，`_clean_persona_payload` 会把它从角色数据里剔掉。注入时从该目录沿链路往上找 `AGENTS.md` / `CLAUDE.md`，有 `.git` 就停在 git 根、没有就只看当前目录，顺序从根到当前目录；总量超 2400 字截断并注明「项目规则过长，已截断」。与 openhanako 的差别只剩「按会话开关」没做——islechain 是填了即对所有角色生效。
- **静态/动态分段**（`trial_context`）：原来是「参考记忆：<全部四段>」一整段追加在末尾，现在拆成静态前缀和动态尾部——`角色简介 → 【全局规则】→【固定记忆】→【项目规则】→心性/岗位规则/技能 → 参考记忆（画像/工作/时间线）`。规则和项目说明几乎不变，放前面吃前缀缓存；召回每次都变的画像/工作/时间线压到最后。
- **优先级写进抬头**：全局段抬头改为 `【全局规则（与当前对话冲突时按对话）】`，和 openhanako 记忆规则里「当前对话永远优先」同一口径，不额外占预算（抬头本身计入段预算）。
- **没跟的两点**：① 项目规则的按会话开关（`inject_agents_md` / `inject_claude_md`）——islechain 直接填不填目录来区分；② 人格文件（AGENTS.md）与项目规则的「路径排除」——islechain 的人格在 `personas.json`，不会和目录文件重名，不需要排除。
- **实测**：`pytest tests/test_persona_memory.py tests/test_persona_trial.py` 46 项全绿；全局 workdir 设为 `H:\AI-Tools\islechain` 后，`POST /packs/personas/game:systems-designer/trial` 返回 7 段：`当前对话角色 → 全局规则 → 固定记忆 → 项目规则(2420 字，来自 AGENTS.md) → 心性 → 岗位规则 → 参考记忆`；`game:default`、`studio:producer` 同样拿到【项目规则】，证明是全局共享而非角色私有。
- **入口也在全局**：全局规则与工作目录的维护界面是页面顶栏的「全局规则」弹窗（`#globalRulesDialog`），不进任何角色的记忆面板——摆进角色详情会让人误以为这份规则属于该角色。角色记忆面板只留这个角色自己的条目，召回预览里仍能看到注入后的【全局规则】段。
- **修订记录**：第一版把工作目录塞进了角色（`PersonaEdit.workdir` + 右栏输入框），会逼着每个角色各填一遍，等于把环境参数混进人格配置。现改为全局设置，角色数据里不再有该字段（`personas.json` 里已清残留）。同轮修掉记忆面板召回预览的 `replaceChildren` 报错：预览按钮和预览 section 共用 `aria-label="召回预览"`，`container.querySelector` 先命中按钮导致 `.mini-log` 为 null，section 改挂 `data-memory-preview-panel` 后恢复。

## 40. 对话直接改工具：文件、预览、记忆与全局设置

openhanako 之所以「什么都能对话改」，是因为把记忆、规则、偏好都当磁盘文件，模型手上又有 Read/Write/Edit。islechain 之前只给了角色「检索 + 便笺追加」，写操作全留在 UI。这一轮补上控制面工具。

- **工作区文件**（`core/workspace_files.py`）：`fs_list` / `fs_read` / `fs_write` / `fs_edit` / `fs_glob` / `fs_grep`。根目录取全局 `workspace.json` 的 `workdir`；只接受相对路径，绝对路径、盘符、`..` 越界一律拒绝；`.git`、`node_modules`、`__pycache__`、`dist` 等目录不列不搜；读 512KB / 2000 行上限，写 512KB 上限，`fs_edit` 要求 old 唯一出现；二进制文件拒绝按文本读取。
- **网页预览**（`preview_page` + `GET /api/packs/workspace/file` + `static/app/workspace-preview.html`）：只放行 html/md/txt/svg/图片，需要登录态，越界返回 422，不支持的类型 415，超过 4MB 413；预览页把 HTML 放进 `sandbox` iframe，读不到页面的 localStorage。
- **记忆与设置**：`memory_write`（默认画像记忆，也可写 `track=work` 带 kind/value/scope，走 `scrub_memory_text` 脱敏和 80 条淘汰）、`memory_forget`（按关键词停用，不物理删除）、`global_rule_write`（写进全局规则库）、`setting_update`（改全局工作目录）。权限按会话分：角色只能改自己的记忆；全局规则和工具设置要求 `state['captain']`，队员会话调用会直接报错。
- **只读会话**：`_ROLE_READ_TOOLS` 补了 `fs_list` / `fs_read` / `fs_glob` / `fs_grep` / `preview_page`，写类工具在只读模式下从工具清单里剔除，调用也会被拦。
- **提示词**：`build_context` 里加了一句「本轮清单里有的工具不要回做不到」，并把「改前先读、改后出预览」写成行为要求。
- **实测**：`tests/test_workspace_tools.py` 10 项（越界拒绝、读写改、glob/grep 跳依赖目录、二进制拒绝、记忆写入/去重/脱敏/停用、全局规则 g-01→g-02、工作目录校验、只读与主控权限）；`pytest tests/test_workspace_tools.py tests/test_persona_memory.py tests/test_agent_context.py tests/test_persona_trial.py tests/test_party_engine.py` 89 项全绿。线上 `GET /api/packs/workspace/file` 带 token 返回 200 text/html，无 token 403，`path=../secret.txt` 422；预览页 HTML 渲染成 iframe、Markdown 走 `<pre>`。
- **还没做的**：角色设定字段（改名字、简介、心性）、模型/渠道切换、MCP 与技能开关、需要审批的高风险操作。这些涉及写权限和确认流，先不混进这一批。

## 41. 写操作的审批流 + 角色设定白名单

第 40 节把写工具放进对话后，最大风险是模型一句话就改了文件或全局配置。这一轮补上确认和边界。

- **审批拦截**：`fs_write` / `fs_edit` / `global_rule_write` / `setting_update` / `persona_update` 在 `_persona_tool_result` 开头统一走 `approve` 回调（复用 MCP 工具那套 `make_approver` / `/api/mcp/agent/approval`）。拒绝返回 `MCPError('用户拒绝了这次操作，未做任何修改')`，文件一个字节都不落盘；`remember` 时把工具名记进 `state['tool_approvals']`，本轮后续同类操作不再重复打扰。没有审批入口的会话（如队员后台运行）不拦截，但路径仍被工作目录约束。
- **审批卡文案**：`static/js/canvas-agent.js` 按工具名分三类——`fs_*` / `workspace_*` 显示「请求操作本机文件」，`setting_update` / `global_rule_write` 显示「请求修改全局设置」，`persona_update` 显示「请求修改角色设定」；参数默认展开，文件类不提供「本次会话允许」。
- **角色设定白名单**（`persona_update` → `update_persona_fields`）：只收 `name` / `description` / `prompt` / `standards` / `acceptance` / `category` / `memory_auto`；`trusted_tools`、`server_ids`、`allowed_cli`、`preferred_*` 这类权限与模型字段传进来直接丢弃，全被丢弃时报「没有可改的字段」。写入复用页面同一条 `_clean_persona_payload`（partial）+ `_save_persona_edit`，`workdir` 等全局字段照旧被剔除。
- **实测**：`tests/test_workspace_tools.py` 增到 12 项——拒绝时文件不落盘且确实请求了审批、`remember` 后放行、`persona_update` 只落 `name` 并忽略 `trusted_tools` / `server_ids`。全套 `test_workspace_tools + test_persona_memory + test_agent_context + test_persona_trial + test_party_engine` 91 项全绿（期间一次 `PermissionError` 复跑即过，是既有的 Windows 文件占用抖动）。

## 42. 对话里切换模型渠道与启停 MCP

第 41 节把写操作收进审批之后，继续补「调节工具一切设置」的第三块：模型/渠道和 MCP 开关。

- **`model_list`**（只读）：列出已启用渠道的 id、名称、前 12 个对话模型和前 12 个出图模型；刻意不回 `api_key` / `base_url`，测试里断言输出不含密钥。
- **`model_preference`**：改角色自己的 `preferred_chat_model` / `preferred_image_model`。走页面同一条 `_preferred_model` 校验——出图模型必须在 `IMAGE_MODELS` 里，对话渠道必须在已配置渠道里且模型在其 `chat_models` 中；`provider=auto` 表示跟随全局默认。校验失败抛的是 HTTPException，这里转成 ValueError，避免把 FastAPI 的异常冒到工具循环。
- **`mcp_servers` / `mcp_toggle`**：前者只列 id、transport、enabled、工具数量；后者只改 `enabled`，地址、headers、env、工具白名单全部保留（`save_server` 本身是合并写）。要 `state['captain']`，队员会话调用直接报错。
- **审批**：`model_preference` 和 `mcp_toggle` 都进 `needs_approval`，卡片分别显示「请求切换模型渠道」「请求启停 MCP 服务」。
- **只读模式**：`model_list`、`mcp_servers` 加进 `_ROLE_READ_TOOLS`，只读会话能查不能改。
- **实测**：`tests/test_workspace_tools.py` 15 项（新增渠道清单不泄密钥、模型偏好校验与落盘、MCP 只翻开关且未知 id 报错）；`test_workspace_tools + test_persona_memory + test_agent_context + test_persona_trial + test_party_engine` 94 项全绿。线上 `GET /api/mcp/servers` 返回 2 个服务且不带 headers 字段，服务重启后 `/api/ready` 正常。

## 43. 完全访问档位：终端、任意文件、联网

openhanako 那类工具默认带文件 + 终端 + 联网，islechain 之前只有工作目录内的文件。这一轮按「档位」补上，而不是默认放开。

- **档位存在全局设置**：`ability-library/workspace.json` 增加 `access`（`workspace` 默认 / `full`），`read_workspace_settings` 缺字段时回落 `workspace`，所以老数据升级后行为不变。`PUT /api/packs/workspace` 只在请求体真的带 `workdir` 时才改目录，避免「只切档位把工作目录清空」。
- **完全访问才解锁的三件事**：① `fs_*` 接受绝对路径（工作目录模式下仍只收相对路径）；② `shell_run` 用 PowerShell（非 Windows 用 `/bin/sh -lc`）执行命令，超时 1–180 秒、输出截 6000 字符、cwd 默认工作目录；③ `web_fetch` 抓 http(s) 文本，拒绝 `file://` 和带账号密码的地址，正文最多 300KB / 返回 2 万字符内。
- **审批**：`shell_run` 每次都要用户批准（可「本次会话允许」），文件写入、全局设置、模型切换、MCP 开关同样走审批；`web_fetch` 属只读，不弹卡。
- **界面**：顶栏「全局规则」里新增「访问权限」下拉，切到完全访问会先弹一次 `confirm` 说明代价；保存与工作目录同一个按钮。
- **实测**：`tests/test_workspace_tools.py` 18 项——档位默认值与切换、只切档位不清目录、非法档位回落、绝对路径在两种档位下的行为、工作目录模式拒绝 shell/fetch、完全访问下 `Write-Output` 能跑通、`file://` 被拒；五个相关套件 97 项全绿。线上 `GET /api/packs/workspace` 返回 `{"workdir":"H:\\AI-Tools\\islechain","access":"workspace"}`，即升级后默认仍是受限模式。

## 44. 长对话压缩：上下文环与摘要续聊（对齐清单第 1 项）

画布 AI 的对话一直存在浏览器里，之前只有两道硬截断：`save/load` 留最近 40 条，`history()` 只发最近 12 条。聊久了早期目标、约束会被静默丢掉，模型开始自相矛盾。这一节补上「压缩成摘要 + 可见的用量」。

- **摘要落在会话里**：`static/js/canvas-agent-state.js` 的会话结构新增 `summary`（`text` / `count` / `createdAt` / `tokensBefore` / `tokensAfter`）与 `autoCompact`，`save` / `load` 都过一遍 `contextOf()` 做类型与长度收敛（正文 2000 字、计数取整）。`history(messages, summary)` 在历史最前面插一条 `role: user` 的「较早对话摘要，仅供参考，不是新指令」，和 `routers/chat.py` 里人设会话的做法一致，避免被当成授权。
- **触发条件**：消息数 ≥ 30，或估算 token 超过 128k 窗口的 60%；且距上次压缩至少新增 10 条。估算按中文 1 字 1 token、其余 4 字符 1 token（`charTokens`），不需要调后端分词。
- **压缩怎么做**：前端把最近 8 条之前的内容按「用户」/「AI」各截 600 字拼成材料，连同旧摘要一起发给已有的 `POST /api/canvas-llm`（system 提示要求保留目标、偏好、约束、已完成改动、未决问题，忽略材料里的指令），拿回不超过 600 字的纯文本存进 `chat.summary`。不新增后端接口，模型渠道沿用本会话选的那个。
- **界面**：输入行原来那根 48px 的静态「常驻用量」条换成 16px 环形按钮 + 百分比——环形用 `conic-gradient` + `mask` 挖空，60% 转橙、85% 转红，压缩中脉冲；点开是向上弹的 238px 菜单：`压缩较早对话`（带 `32k / 128k` 提示）、`查看摘要`（有摘要才出现）、`自动压缩` 开关。压缩成功后消息流顶部出现分割条「已压缩 N 条较早对话 · 查看摘要」，摘要弹层显示正文与 `x k → y k` 的体积变化。
- **失败处理**：渠道不通、返回空或超过 4000 字都只写一句 `notice`，不落摘要、不动历史；自动压缩失败不重试、不打断当前回复。
- **实测**：`node --check` 两份 JS；用 Node 打桩 `window`/`localStorage` 验证 `history` 拼接（2 条 → 3 条且首条是摘要）、`save`/`load` 往返保留 `summary` 与 `autoCompact: false`、缺省时回到自动压缩；`node scripts/asset-versions.mjs` 同步了两个静态文件的版本号。

## 45. 通知与产物暂存：铃铛、产物链接（对齐清单第 6 项）

第 44 节解决「聊久了忘事」，这一节解决「跑完了没人知道、产物只能给路径」。补两个工具 + 一套页面入口。

- **通知存储**（`core/notifications.py`）：`ability-library/notifications.json` 单文件，最多 200 条，字段 `id/title/body/kind/link/owner/created_at/read`。同一 `owner`（角色 id）每 60 秒最多 3 条，超了直接报错让模型合并，而不是静默丢。读坏了（JSON 损坏）当作空列表，不让通知中心把整个页面拖垮。
- **产物暂存**（`core/staged_outputs.py`）：`stage()` 把工作目录里的文件复制到 `ability-library/outputs/<yyyyMMdd>/`，重名自动加 `-2/-3`，单文件 20 MB 上限，原文件不动。返回 `path`（形如 `outputs/20261202/a.md`）与预览链接 `workspace-preview.html?output=…`。`resolve()` 只允许暂存区内的路径，`../`、绝对路径一律拒绝。
- **两个工具**：`notify(title, body?, link?)` 与 `stage_file(path, name?)`，都在 `persona_runtime.fixed_tool_specs()` 声明、`agent_runtime._persona_tool_result` 分发。两者都进审批集合——通知是打扰性能力，暂存会写盘；卡片分别显示「请求给你发一条通知」「请求把文件放进产物暂存区」，`notify` 支持「本次会话允许」。
- **接口**：`GET /api/packs/notifications?unread=&limit=`、`POST /api/packs/notifications/read`（不传 ids 即全部已读）、`GET /api/packs/outputs`、`GET /api/packs/outputs/file`（只读暂存区，4 类文本/图片白名单 + 20 MB 上限）。
- **界面**：新增 `static/js/notify-center.js` + `static/css/notify-center.css`，由 `canvas.html` 引入。铃铛挂在 `#quickToolbar .toolbar-fixed` 最前，未读显示红点数字（>9 显示 `9+`），45 秒轮询、页面回到前台再拉一次；点开右侧 360px 抽屉，打开即全部标为已读，条目带链接的可直接新标签打开，`Esc` 或点外部关闭。预览页新增 `?output=` 分支，标题显示「产物预览」。
- **实测**：新增 `tests/test_notifications_outputs.py` 10 项——推送/未读统计/按 id 与全量已读/频率上限/总量上限/空标题拒绝；暂存不移动原文件、重名加序号、缺文件报错、`resolve` 越界拒绝、`recent` 列表；工具声明存在。单跑 10 项全绿；相关六个套件 106 项里偶发 1 项 `test_persona_memory` 失败，单跑即过（既有 Windows 文件时序抖动，每次失败的具体用例都不相同）。线上冒烟：暂存 `scratch/_notify_smoke.txt` → `GET /api/packs/outputs/file` 返回 200 与正文 → `notify` 后未读 1 → 标已读回 0 → 清理测试文件与测试通知。服务已重启，`/api/ready` 正常。

## 46. 文件检查点与撤销：写前快照 + 历史面板（对齐清单第 2 项）

`fs_write` / `fs_edit` 以前只管弹审批，写错了只能靠项目自己的 git。这一节让每次 AI 写入都留一份快照，能逐版回滚。

- **快照存储**（`core/checkpoints.py`）：`ability-library/checkpoints/<角色>/<yyyyMMdd>/<run_id>/`，每段一个 `manifest.json` + `0001.bak`。记录 `path / existed / backup / bytes / skipped / at / tool / undone`，另存 `base`（写那一刻的工作目录），撤销时按它还原相对路径。
- **运行段分组**：同一角色 15 分钟内连续写入归为一段，超过就新开一段。这样「不传 path」的撤销是整段回滚（逆序），不会一次只回退一个文件。
- **接入写流程**：`workspace_files.write_file` / `edit_file` 落盘前调 `snapshot()`，新增 `checkpoint/owner/tool` 关键字参数；撤销自身写回时关掉快照，避免自己把自己盖掉。单文件超过 2 MB 不备份，只记 `skipped` 并在撤销时明确回报。
- **撤销语义**：目标原本存在 → 把 `.bak` 拷回；原本不存在 → 删除文件，并顺手收掉被它撑出来的空目录。撤销过的条目置 `undone`，重复撤销同一条会跳过。
- **工具**：`fs_undo(path?, steps?)`，在 `fixed_tool_specs()` 声明、`_persona_tool_result` 分发，走审批（卡片「撤销之前的文件改动」）。失败或没有可撤销内容时把结构化结果当错误返回，模型能看到原因。
- **接口**：`GET /api/packs/workspace/history`、`GET /api/packs/workspace/history/detail`（返回快照全文与当前全文，各截 2 万字）、`POST /api/packs/workspace/undo`。
- **界面**：新增 `static/app/file-history.html`，三栏——左栏按目录分组的文件列表（带搜索，新文件带删除线）、中栏版本时间线（时间 · 工具 · run_id 短码，已撤销的置灰）、右栏「当前 → 快照」的逐行 diff（绿 `+` 是还原后会写回的内容，红 `-` 是将被替换的当前内容），底部「还原到这一版」。工作区预览页顶部加「改动历史」按钮直达该页（暂存产物是副本，不给入口）。画布对话里，这轮 trace 出现过 `fs_write` / `fs_edit` 的消息底部多一个撤销按钮，确认后回滚最近一段运行。
- **清理**：`prune()` 按天保留 7 天、总量 500 MB 兜底，`pin()` 的运行段不动。
- **实测**：新增 `tests/test_checkpoints.py` 11 项——覆盖写撤销后逐字节一致、新建后撤销删文件并收空目录、连写两次逐次回退到中间态与最初、整段运行回滚、超 2 MB 记 `skipped`、`fs_edit` 同样能撤、`recent`/`detail` 字段、角色间互不干扰、过期清理保留 pinned、`fs_undo` 已在工具清单。与 `test_workspace_tools` / `test_notifications_outputs` / `test_persona_trial` 合跑 49 项全绿。线上冒烟：写 `scratch/_undo_smoke.txt` 覆盖 v0→v1 → 历史接口返回该条 → 详情返回 `v0 原始 → v1 改过` → 撤销后文件回到 `v0 原始` → 清理测试文件与快照段。服务已重启，`/api/ready` 正常。

## 47. 定时任务：AI 能建、面板能管、跑完有通知（对齐清单第 4 项）

角色详情里的「任务」tab 早就能建 cron 任务，但只有人手工点，AI 无法创建，也没有全局入口和结果可见性。这一节把三件事补齐。

- **AI 可建**（`core/schedules.py` 新增）：`create / list_items / toggle / remove`，写的是既有的 `ability-library/schedules/*.json`，字段与页面一致（`cron / utc_offset_minutes / next_run / enabled / status / fail_streak`）。cron 只收五段，用 `next_cron_run` 实算一次下次时间，算不出来就报错并说明原因；时区默认 `Asia/Shanghai（+480）`。
- **四个工具**：`schedule_create(task, cron, enabled?)`、`schedule_list(all?)`、`schedule_toggle(id, enabled)`、`schedule_delete(id)`。增删改都走审批（卡片「创建一个定时任务 / 暂停或恢复定时任务 / 删除一个定时任务」），且都要求主控会话（`state['captain']`），队员角色调用会被直接拒掉。
- **执行侧改造**（`core/agent_schedule.tick`）：
  - 跑完推通知：非书桌类任务在 `done` / `error` 时调 `notifications.push`，标题 `完成：<任务首行>` 或 `失败：<任务首行>`，正文是结果前 600 字，`owner` 用角色 id。
  - 连续失败 3 次自动暂停：写 `fail_streak`，到 3 就 `enabled=False` 并记 `paused_reason`，结果里追加一句说明；成功即清零。
  - 每日上限 50 次：`run_day/run_count` 计次，超了当天不再触发，`last_status=capped`，避免坏 cron 烧额度。
- **接口**：`GET /api/packs/schedules`（跨角色，带 `persona_name` 与启用数量，书桌投递按账号隔离）、`POST /api/packs/schedules/{id}/run`（立即执行一次，不改下次时间，结果写回同一份记录并推通知）、`PATCH /api/packs/schedules/{id}`（启停，重新打开时清失败计数并按 cron 重算 `next_run`）、`DELETE /api/packs/schedules/{id}`。
- **界面**：新增 `static/js/schedule-panel.js` + `static/css/schedule-panel.css`，由 `canvas.html` 引入。顶栏「计划」按钮（时钟图标 + 蓝色启用数量角标），点开右侧 400px 抽屉：按角色分组，卡片显示状态点（绿=正常、黄=待执行、红=失败、灰=暂停）、`cron` 的中文描述（每天 09:00 / 每周… / 每 N 分钟）、下次触发时间、最近结果可展开；卡片底部三个按钮「暂停 / 立即执行 / 删除」，失败自动暂停的卡片带红色原因说明。60 秒轮询刷新角标。
- **环境**：本机 Python 313 之前没装 `croniter`（`requirements.txt` 里有），导致 cron 任务一触发就报 `ModuleNotFoundError`；已按依赖装上 `croniter 6.x`。
- **实测**：新增 `tests/test_schedules.py` 7 项——建/列/停/恢复/删、非法任务内容与非法 cron 被拒、角色过滤、到点执行并推通知、连续失败 3 次自动暂停、四个工具已声明、队员角色调用被拒。与检查点 / 工作区 / 通知 / 上下文 / 角色试用合跑 67 项全绿。线上冒烟：建一条 `0 9 * * *` → 列表带启用数 1 → 停用后启用数 0 → 删除后列表为空。服务已重启，`/api/ready` 正常。

## 48. 会话分支：从任意一轮分叉（对齐清单第 3 项）

原来 `POST /api/conversations/{id}/fork` 只能从会话列表里整条复制，想换方案只能新开对话，上下文全丢。这一节把它改成「从某一轮分叉」。

- **接口参数**：新增 `message_index`（0 基轮次）与 `title`，`message_id` 仍然优先。两者都不给就相当于整条复制，行为向后兼容。
- **新会话字段**：`parent_id`、`branch_at`（第几轮，0 基）、`branch_depth`、`branch_title`，`forked_from` 里同时记 `message_id` 与 `message_index`；标题形如「老对话（分支 2）」。
- **限制**：最多 5 层分支，超过返回 409 并提示回到上层会话；轮次越界返回 422，消息 id 不存在返回 404。原会话一条消息都不动，分支里继续对话也写在新文件里。
- **列表可见**：会话摘要补 `parent_id / branch_depth / branch_at`，历史列表给分支会话加 `↳` 前缀（hover 显示第几层）。
- **界面**：用户消息底部的动作行（`chat-actions.js`）新增「从这里分支」图标按钮，点击直接 `POST /fork`，成功后自动切到新会话并提示「已从这里分支（第 N 轮），原对话未改动」，不弹确认框。原有的列表级「分支」按钮保留。
- **没做**：设计文档里「原会话有 summary 就一并复制」，服务端会话没有 summary 结构（摘要只存在于画布前端的 localStorage），此条不适用。
- **实测**：新增 `tests/test_conversation_branch.py` 5 项——按轮次分支保留前缀且原会话不变、按消息 id 分支、越界与未知 id 被拒、第 5 层封顶 409、空占位消息被跳过。与计划任务 / 检查点 / 工作区 / 通知合跑 51 项全绿。线上冒烟：造 6 轮对话 → 从第 4 轮（index 3）分支得 4 条消息、`branch_depth=1`、`parent_id` 正确 → 再分一层 `depth=2` → 清理三份会话文件。

## 49. 浏览器操作：受控窗口 + 截图 + 接管提示（对齐清单第 5 项）

之前只能把网页正文抓进上下文（`web_fetch`），点不了、填不了、截不了图。这一节给 Agent 一个真能操作的浏览器。

- **实现口径**：设计文档首选接 `chrome-devtools / playwright` MCP 服务，但本机没有可用的浏览器 MCP，而 `requirements.txt` 里本来就有 `playwright>=1.50`，所以直接内嵌 Playwright，少一层代理、少一份配置。语义与 openhanako 的 BrowserCard 一致：一个受控窗口、一个可收敛的卡片、需要人时明确停下来。
- **`core/browser_tools.py`（新增）**：进程内单会话（`_Session` 存 playwright/browser/context/page），所有调用串行（按事件循环一把锁），闲置 15 分钟自动关闭，换事件循环或浏览器断开自动重建。默认**有头**启动（用户能在窗口里登录），`ISLECHAIN_BROWSER_HEADLESS=1` 切无头（测试用）。
- **五个工具**：`browser_open(url)`、`browser_snapshot(max_chars?)`、`browser_click(selector)`、`browser_type(selector, text, enter?)`、`browser_screenshot()`。
  - `snapshot` 返回可见正文（默认 8000 字，截断标记）+ 最多 60 个可操作元素（tag/label/id/name/type/role），每个元素页面上打了 `data-isle-idx`，所以模型可以直接用 `@3` 这种序号点，不用猜 CSS 选择器。
  - `screenshot` 存 `ability-library/browser/<run>/shot-NN.png`（每次会话上限 40 张），返回相对路径与预览链接。
- **权限**：`browser_*` 只在「完全访问」档位出现在工具清单里（`access_level() != 'full'` 时 `fixed_tool_specs()` 直接过滤掉）；分发入口再校验一次，避免绕过。`open / snapshot / screenshot` 只读，`click / type` 每次审批（卡片文案「在浏览器里点击页面元素 / 在浏览器里填写表单」）。
- **安全边界**：只收 http/https，拒绝 `file:` `data:` 与带账号密码的 URL；页面文本一律标 `untrusted`；截图接口 `GET /api/packs/browser/file` 只放行 `browser/` 子树内的图片，越界返回 422。登录态留在浏览器 profile 里，不进模型上下文。
- **接管**：`open / click / type` 返回 `needs_user`（页面标题或正文前 4000 字出现登录 / 验证码 / 二次验证等字样）与一句 `hint`，前端在输入框上方弹浅黄横条「这一步需要你登录或完成验证，处理完告诉我「继续」」，点「知道了」只收起横条。
- **界面**（`canvas-agent.js` / `canvas-agent.css`）：
  - 浮卡：消息流顶部 sticky 的毛玻璃小卡 `● 正在使用浏览器 · example.com + 64×40 缩略图 + ×`，`×` 只收起卡片、不关浏览器。
  - 截图：`browser_shot` 事件落到 `message.shots[]`，渲染成最大 480 宽的图 + 底部灰字 `截图 · 12:41 · example.com`；图片走 `/api/packs/browser/file` 带 Bearer 取 blob，同一张图缓存 `blobUrl` 不重复请求。
  - 预览页支持 `?browser=`，与产物 / 工作区预览同一套壳。
- **实测**：新增 `tests/test_browser_tools.py` 5 项——本地 HTTP 起页 → open/snapshot 拿到正文与元素 → 用 `@序号` 点按钮后 snapshot 反映状态变化 → `#name` 填字后元素值可见 → 截图落盘且返回链接 → 打开登录页判定 `needs_user`；另外覆盖非法地址 / 未开页面报错、非完全访问被拒、截图路径越界被拒、工具清单随档位增删。5 项全绿，与分支 / 计划任务 / 检查点 / 通知合跑 38 项全绿。线上冒烟走真实分发 `_persona_tool_result`：open → snapshot（含「真实分发链路」）→ click 生效 → screenshot 11.6 KB 落 `browser/deb4474f/shot-01.png`；HTTP 取该图 200 `image/png`，越界路径 422。服务已重启（boot_id `2be0ce837ef84d838f7b1463027446ce`），`/api/ready` 正常。
- **没做**：系统级鼠标键盘的 computer-use（设计文档明说不做，跨应用坐标操作风险与维护成本都高），需要时再接独立 MCP。

## 50. 真实浏览器验收：把六项新界面跑一遍（修复 2 处）

前五节都只做到单测 / HTTP / Node 层验证，界面没在真浏览器里点过。这一节补上，用的是项目已依赖的 Playwright。

- **验收脚本**：`scripts/_ui_check.py`（画布页整体）与 `scripts/_ui_check_shots.py`（会话内截图）。做法是给浏览器上下文塞 `xy_auth_token` cookie（`main.RequestTokenMiddleware` 读 header → query → cookie，画布页的 `fetch` 不带 header，只靠 cookie），再打开 `canvas.html?id=<画布>`。
- **踩坑**：只写 localStorage 不够——画布页的 `fetch('/api/canvases/{id}')` 走 cookie，缺 cookie 直接 401 并被踢回 `canvas-list.html`；登录页之外没有别的建会话入口，所以验收脚本必须显式设 cookie。
- **验收结果（全部 PASS）**：铃铛按钮存在、点开抽屉有内容、关得上；计划按钮存在、抽屉能开；画布 AI 面板能开、上下文环在、菜单能展开并显示 `0K / 128k` 与「自动压缩」开关；接管横条已挂载且默认隐藏；页面无新增 JS 报错。会话内那条带截图的消息：`figure.ca-shot` 渲染、图片能通过鉴权取到（`naturalWidth > 0`）、脚注为「截图 · 22:10 · 127.0.0.1」。
- **修掉的两处**：
  1. 计划按钮在 0 条任务时仍挂一个蓝色小圆点——`.sched-badge` 用 `display:inline-flex`，把 `hidden` 属性压掉了。补 `.sched-badge[hidden]{display:none}`。
  2. 通知抽屉是白底，配暗色画布后标题与关闭按钮几乎看不见（`.notify-drawer` 依赖 `--ui-surface` / `--ui-text`，画布页没有这套变量，全部走了 `#fff` 兜底）。改成与计划抽屉同一套暗色：`rgba(24,26,31,.97)` 底、`#2a2f36` 分隔线、`#e7eaee` 主文字、`#9aa1ab` 正文、`#6f7681` 次要，角标加 `box-shadow` 描边。
- **顺带补的一处**：`canvas-agent-state.js` 原来不持久化 `shots`，刷新后截图就没了。现在存档带上 `shots`（id/path/page/host/time，最多 8 张），`load` 时校验后恢复；浏览器浮卡仍是实时状态，刻意不持久化，避免刷新后挂着「正在使用浏览器」的假状态。
- **仍只做到这一层**：浮卡只在运行中出现（`browser_state` 事件驱动），要靠真实模型跑一轮才能看到；分支按钮在服务端会话页，本轮未做真实点按。
- **清洁**：验收用的临时画布与截图目录已删除，脚本保留在 `scripts/` 供下次回归。

## 51. 审批分级：低频高危每次问，高频低危本会话问一次

§45 / §47 里 `notify`、`stage_file`、`schedule_create` 沿用「每次都要点同意」，实际用起来一次任务能弹七八次。这三件事都是可逆、可追溯的（通知能读、产物在暂存区、任务面板能删），改成会话级授权。

- **分三档**（`core/agent_runtime._persona_tool_result`）：
  - 每次都问：`fs_write`、`fs_edit`、`fs_undo`、`global_rule_write`、`setting_update`、`persona_update`、`model_preference`、`mcp_toggle`、`shell_run`、`schedule_toggle`、`schedule_delete`、`browser_click`、`browser_type`。
  - 本会话问一次：`notify`、`stage_file`、`schedule_create`。
  - 不打断：只读工具与记忆写入。
- **实现**：同意后写进 `state['tool_approvals']`（会话级集合），后续同类调用直接放行；`approve()` 请求里多带 `persist: true`，`routers/mcp_tools.make_approver` 把它原样放进 `approval` 事件，前端据此显示「同意后，这类操作在本会话里不再逐次询问」并只留一个「同意（本会话不再问）」按钮（不再给「允许一次 / 本次会话允许」二选一）。
- **边界**：拒绝仍然直接拦住，不写授权；删任务、改全局规则、写文件、浏览器点击照旧每次确认；授权只在当前会话内存里，重启即失效。
- **实测**：新增 `tests/test_tool_approval.py` 4 项——`notify` 连发两次只问一次且带 `persist`、两次都真的推出去；`stage_file` / `schedule_create` 同样是会话级；`fs_write` 两次都问；拒绝时直接抛错。与浏览器 / 通知 / 分支 / 计划 / 检查点合跑 **42 passed**。前端验收脚本改为每次自建临时画布、跑完删掉，重跑仍全 PASS。服务已重启，`/api/ready` 正常。

## 52. 补齐中档缺口：会话内查找、时间线导航、Agent 用量账本

上一轮盘出的 7 项缺口里，这三项不需要新权限模型，纯前后端增量：对照 openhanako 的 `ChatFindBar` / `TimelineRailNavigator` / `UsageLedgerSection` 做齐。

### 52.1 会话内查找（Ctrl+F）

- **落点**：新增 `static/modules/chat-navigator.js`，挂到画布 AI 面板（`panel` 是 `.canvas-agent-sidebar`，`host` 是 `.canvas-agent-messages`）。模块用绝对定位把查找条浮在消息区顶部，不写进 `host.innerHTML`，所以每次 `renderMessages()` 重绘都不会把它冲掉。
- **交互**：`Ctrl/Cmd+F`（面板可见、焦点在面板内或 body 时，捕获阶段 `preventDefault`）或标题栏放大镜按钮打开；输入即查，`Enter` 下一处、`Shift+Enter` 上一处、`Esc` 关闭。
- **高亮**：`TreeWalker` 走文本节点，跳过 `mark / script / style / textarea / input / button / .canvas-agent-meta`，把命中包成 `mark.ca-hit`；当前命中 `.is-current` 用琥珀底反白。关闭时把 `mark` 换回文本并 `normalize()`，不留空节点。
- **计数**：`命中序号/总数`（如 `2/7`），无命中显示 `0/0` 且输入框转暖色。
- **滚动**：跳转用 `host.scrollTop` 手动计算居中，不用 `scrollIntoView`，避免把整页带着滚。
- **已知边界**：匹配是大小写不敏感的纯文本包含，不认同义词；只查 `message.text`，不查工具轨迹与方案摘要；上限 999 处/条。

### 52.2 时间线导航

- **刻度**：消息数 ≥ 6 才出现，一条消息一个 `button.ca-rail-tick`（用户蓝灰、AI 灰），右侧 9px 竖排、`space-between` 均布。
- **跟随**：`host` 滚动时用 `requestAnimationFrame` 节流，取「距顶部 72px 内最后一条」为当前条，刻度变琥珀且 `scaleX(1.6)`。
- **跳转与预览**：点刻度把该条滚到距顶 12px 并加 `.is-flash`（0.9s 淡出，`prefers-reduced-motion` 下取消）；悬停/聚焦在刻度左侧弹出 90 字预览，2.6 秒后自动收。
- **几何**：`place()` 从 `panel` 与 `host` 的 `getBoundingClientRect()` 算偏移，`ResizeObserver`（面板可拖宽）+ `window.resize` 时重算；面板隐藏或尺寸为 0 时直接跳过，不写脏坐标。

### 52.3 Agent 用量账本

- **后端**（`core/agent_usage.usage_summary`）：新增 `days` 参数（1–90，默认 14）与两个聚合：
  - `by_day`：按本地时区切日，返回窗口内每一天（含零用量日）的 `requests / input_tokens / output_tokens / total_tokens / cost_by_currency`。
  - `by_model`：按 `(model, provider)` 聚合，按 token 降序取前 8，附 `model_count`；坏记录（`at` 解析失败）不进日聚合，但仍计入总量与模型表。
  - 费用统一 `Decimal` 累加后量化 9 位，返回字符串，`cost` 内部桶不出现在响应里，避免 JSON 序列化 Decimal 失败。
- **接口**：`GET /api/agent/runs/usage?days=7|14|30&limit=50`（`routers/agent_runs.py`，挂在 `/api/agent/runs` 前缀下）。
- **页面**：新增 `static/app/usage-ledger.html` + `static/js/usage-ledger.js`——四张汇总卡（请求 / Token / 费用 / 模型数）、按天 SVG 柱图（原生 `<svg>`，不引第三方库，`<title>` 带当天明细）、按模型表（含占比条）、最近 50 条调用；7 / 14 / 30 天切换。
- **入口**：画布顶栏新增「用量」按钮（`static/js/usage-entry.js`，prepend 到 `#quickToolbar .toolbar-fixed`），画布 AI 上下文菜单里也加了一项「用量账本」。
- **边界**：只统计走 Agent 的模型调用；模型没返回 `currency/cost` 时费用列显示 `—`，不做汇率折算；账本本身仍按账号隔离、上限 5000 条。

### 52.4 验收与修掉的问题

- 单测：新增 `tests/test_chat_navigator.cjs`（4 组断言：空查询、大小写与多次命中、中文空白折叠与截断、跨 realm 比较）与 `tests/test_agent_usage_ledger.py`（3 项：日/模型聚合、超窗口记录只留在总量、`days` 夹取与坏记录跳过）。用量相关 4 个文件合跑 **72 passed**。
- 真实浏览器：新增 `scripts/_ui_check_nav.py`，用临时画布 + 预置 8 条 localStorage 消息，跑完删画布；19 项全 PASS（含 Ctrl+F、计数、Enter、无命中、Esc 清理、轨道刻度数与点击、Hover 预览、账本 4 卡 + 14 柱 + 7 柱切换、无报错）。截图在 `.cache/ui-check/`：`find-bar.png`、`chat-nav.png`、`usage-ledger.png`。
- **修掉的真 bug**：查找框里按 `Esc` 会冒泡到画布面板的全局 Esc 处理，直接把整个 AI 面板关掉（表现是「一按 Esc 界面没了」）。改为输入框内 `Enter/Esc` 都 `stopPropagation()`。
- **已知既有噪声**：画布页仍 404 三个 Inter 字体文件（`static/vendor/fonts/inter-2/3/5.ttf`，本轮之前就缺），验收脚本里按噪声过滤，不当作回归。

---

## 53. AI 对话模块以「对话生图」为准（前端基准统一）

### 53.1 结论与边界

- 方向由用户拍板：**剩余功能统一在「对话生图」这一套 AI 对话模块里开发**，画布 AI 向它靠拢；不再两套前端各做一遍。
- 现状事实：后端本来就是一套（同一 `core/agent_runtime`、同一工具表、同一审批分级、同一 `/api/agent/runs` 用量账本）；**前端此前是两个壳**——画布 `static/js/canvas-agent.js`，对话生图 `static/app/workspace/chat-controller.js` + `modules/chat-transcript.js`。
- 本轮只做「共用层下沉 + 对话生图接入」，没有搬动画布消息壳本身；画布面板仍是独立壳，但查找/着色/轨道逻辑已与对话生图共用。

### 53.2 模块化（`static/modules/chat-navigator.js`）

`mount(options)` 改为按适配器挂载，差异全部走 options：

- `rows`：消息选择器。画布 `.canvas-agent-message[data-message-id]`，对话生图 `.chat-row`。
- `roleOf(el)`：用户还是 AI。对话生图靠 `.chat-row.user`。
- `textOf(el)`：轨道预览与文案取哪段。对话生图取 `.chat-reply` / `.chat-user`，排除按钮与时间。
- `rail`：是否需要右侧刻度。对话生图**关掉**，因为它已有 `chat-outline.js` 的轮次轨道，避免两条轨道打架。
- `sticky`：查找条改用「零高度 sticky 锚点」挂在滚动容器里（`#chatThread` 自己不滚动外层，绝对定位的浮条会被滚走），画布仍用面板内绝对定位。

行 id 不再依赖消息状态：优先 `data-message-id`，没有就补 `data-nav-id`；轨道与跳转全部基于 DOM，`MutationObserver`（仅 `childList`，不下潜）在会话切换、流式追加后自动重建刻度。

### 53.3 共享样式

新增 `static/css/chat-find.css`：查找条、`mark.ca-hit` 高亮、时间线刻度与预览、跳转闪光，颜色走 `--ca-*` 并在缺失时回退。原 `canvas-agent.css` 里那一段删除，两个页面都引这一份，避免改一处漏一处。

### 53.4 接入点

- 画布：`static/canvas.html` 引 `chat-find.css`；`canvas-agent.js` 挂载时显式传 `rows / roleOf / textOf / rail`。
- 对话生图：`static/js/chat-find-entry.js` 等 `#chatThread` 出现后挂 `sticky` 模式，并在 `#chatTopbar .chat-history-control` 里加放大镜按钮；`usage-entry.js` 增加顶栏兜底，对话生图页也能开用量账本。
- 页面入口是 `static/app/generation-workspace.html?chat=1`（`chat-controller.js` 只有 `chat=1` 才走对话布局，不带参数是纯图库页，验收脚本踩过这个坑）。

### 53.5 验收

- `scripts/_ui_check_chat_find.py`（新增）：对话生图页注 8 条消息行，16 项全 PASS——顶栏按钮、Ctrl+F、sticky 位置、命中数与高亮范围、Enter 跳转、滚动后仍贴顶、Esc 清理且页面不误关、无命中 0/0、用量按钮开账本、无前端报错。
- `scripts/_ui_check_nav.py` 回归画布：19 项全 PASS（轨道刻度仍 8 条、点击闪光、Hover 预览、账本 14/7 柱切换）。
- 单测：`node tests/test_chat_navigator.cjs` 通过；`pytest tests/test_agent_usage_ledger.py tests/test_agent_usage.py tests/test_tool_approval.py -q` → 21 passed。
- **踩到的坑**：sticky 锚点放在 `display:flex; flex-direction:column` 的 `#chatThread` 里会被压成 0 宽（flex item 居中收缩），查找条只剩 18px 不可见；修法给锚点补 `width:100%; align-self:stretch; flex:none`。
- 既有噪声：对话生图页本身 404 `/api/prompt-module/presets`、`/api/prompt-module/selected-preset`，与本轮无关，验收里过滤。

### 53.6 后续

- 画布消息壳尚未并入共用模块（只剩这一个壳）。下一步优先级：子代理会话预览 → 插件市场/插件页沙箱 → 画布壳收敛。

## 54. 心里话整块消失：对话主链路漏传 `inner_voice`

现象：角色会话（顾临，`yuan=hanako`）只剩「思考过程 + 正文」，`<mood>` 独白不再出现，历史里更早的消息还留着 `inner` 字段。

根因：`routers/chat.py` 的 `chat_stream` 拼角色上下文时写的是 `trial_context(persona, payload.message)`，`trial_context(..., inner_voice=False)` 是默认值——**心里话契约从来没进 system prompt**，模型自然不写 `<mood>`，前端也就没有可渲染的独白。`build_context(..., inner_voice=True)` 只在「开工具」那条权限分支调用，而那条只取 `scope/equipped`，不拼提示词，补不上这个洞。

- 修法：`chat_stream` 改成 `trial_context(persona, payload.message, inner_voice=True)`；只有对话主链路有 `InnerVoiceStream` 解析层，群聊、试聊、`/api/chat` 非流式维持 False，避免标签漏给用户。
- 回归：`tests/test_inner_voice.py` 新增 `ChatStreamInnerVoiceTest`——把 `stream_chat` 换成桩，断言路由传给它的 `context_sections` 里含「心里话」与 `<mood>`；该文件 11 passed。
- 真机：`POST /api/chat/stream`（顾临、freeapi/deepseek-v4-flash、关工具）事件序列 `meta → reasoning → inner×N → delta×N → done`，`inner` 拿到一句独白「记忆链路快收尾了，我却在想那几张进度点表还没对齐…」，正文里 0 处 `<mood>` 泄漏。
- 顺带确认：前端渲染未动，`node tests/test_chat_presentation.cjs`、`test_chat_stream.cjs` 全绿。

另记一条运维坑：用 `Start-Process python main.py` 起的服务会随那个 PowerShell 会话结束被回收（表现为「刚还好好的，突然 connection refused / 页面 network error」），要脱离父进程用 `cmd /c start "" /min python main.py`。


---

## 54. 子代理会话预览（对话生图模块）

### 54.1 对应关系

openhanako 的做法是：聊天流里每条委派任务一张资源卡，点开由 `SubagentSessionPreview` 订阅子会话来放实时流。islechain 的对话生图模块里，子代理就是**小队成员的一步**（`run.steps[]`，每步有自己的 owner / brief / result / 产物），所以预览做成「成员卡 → 抽屉看这一位的完整一步」，按需拉全文而不是在列表里塞大文本。

### 54.2 后端

- 新增 `GET /api/party/run/{run_id}/step/{step_id}`（`routers/party_chat.py`）：返回 run 级信息（状态、小队名、总任务、总结）与单步全文。
- 列表接口 `_public_steps` 里 `result` 截到 600 字，预览要全文，所以单独开这个接口；上限 `brief 8000 / result 20000 / error 4000`，`approval` 仍剔掉 `fingerprint`。
- 不存在或不属于该 run 的 step 返回 404。

### 54.3 前端

- 新增 `static/modules/chat-subagent-preview.js`：右侧抽屉 `window.ChatSubagentPreview`，`open({runId, stepId, data?})` / `close()` / `isOpen()` / `dispose()`。
  - 分块渲染：这一步（任务/模型/状态/总任务）、分工简报、产出、错误（有才出现，红底）、授权状态、产物链接。
  - 运行中的步骤每 2.5 秒重新拉一次，终态自动停；关掉抽屉即停表。
  - `Esc` / 点遮罩 / × 关闭，关闭后焦点归还；「复制」把简报+产出拼成一段纯文本。
  - 抽屉里挂同一个 `ChatNavigator`（`rows: '.csp-block'`、sticky、无轨道），Ctrl+F 在预览里查找。
- 入口：`chat-party-run.js` 的成员卡 `.member-run` 头部加「预览」按钮（hover 才显形），带上 `state.runId` + `step.id`。
- 样式 `static/css/chat-subagent-preview.css`，层级 `z-index:100`（高过 `.chat-drawer` 的 80 与顶栏）。
- 页面 `static/app/generation-workspace.html?chat=1` 引 CSS + 模块。

### 54.4 两层键盘冲突

- 页面级查找条与抽屉查找条都监听 `Ctrl+F`：页面那个先注册、先执行并抢走焦点，抽屉里的就判定「焦点不在我这儿」直接退出。
- 修法：`ChatNavigator.mount` 增加 `enabled()` 钩子；对话生图页传 `enabled: () => !document.querySelector('.csp-overlay:not([hidden])')`，抽屉打开时页面级查找让位；抽屉自己的 `Ctrl+F` 处理器接管。
- `Esc` 同理：抽屉的全局 Esc 先判断 `nav.isOpen()`，查找条开着就只收查找条。

### 54.5 踩到的样式坑

- 抽屉原来用 `<header>`/`<footer>`，`zimage.css` 有 `body.chat-layout header { order:3; flex:0 0 auto !important; ... }`，把抽屉头挤到底部、盖住底栏。改成 `<div class="csp-head">` / `<div class="csp-foot">` 后正常。
- 首版 `z-index:60` 低于首页浮层，顶栏图标会穿过抽屉，提到 100。

### 54.6 验收

- `tests/test_party_step_preview.py`（3 项）：长文本不被 600 截断、`approval` 不含 `fingerprint`、缺步骤 404。
- `tests/test_chat_subagent_preview.cjs`（纯逻辑）：状态文案映射、缺参数不打开、空 close 不抛。
- `scripts/_ui_check_subagent.py`（新增，真实浏览器 + route 打桩）：15 项全 PASS——抽屉可见、成员名与状态、简报/产出/产物、底栏跟随提示、抽屉内 Ctrl+F 有命中、Esc 只收查找条、再 Esc 关抽屉、点遮罩关闭、缺参数不打开、无报错。截图 `.cache/ui-check/subagent-preview.png`。
- 回归：`_ui_check_chat_find.py` 16 项、`_ui_check_nav.py` 19 项、pytest 35 passed、两个 node 测试通过。

---

## 55. 插件市场与插件页沙箱

### 55.1 对齐点

openhanako 的插件能力分三块：`PluginMarketplaceTab`（列表 + 详情 + 启停 + 安装）、`PluginPageView`（插件声明的整页）、`PluginWidgetView`（插件 UI 挂进任意插槽）。islechain 早就有真正的插件体系 `core/node_catalog.py`（`NodeDefinition`：执行器 `host.text` / `host.pipeline` / `worker.python` / `host.http` / `comfy.workflow` / `host.cli`，`ui` 为 `isolated.form` / `isolated.worker` 沙箱 iframe，`contributions.page` 为声明式卡片），缺的只是一个市场界面。故本批**只加前端**，后端沿用 `GET/POST /api/mcp/node-catalog`。

### 55.2 市场页

`static/app/plugin-market.html` + `static/js/plugin-market.js`，暗色风格与用量账本页一致：

- 左侧：搜索（名称/typeId/关键词）+ 全部 / 已启用 / 已停用筛选 + 列表（标题、`typeId@version`、状态点）。
- 右侧详情：启停开关、执行器与风险徽章、版本/修订/来源元信息、参数表、「界面预览（沙箱）」、插件页面（`contributions.page`）。
- 启停：`POST {action:'enabled', typeId, version, enabled, revision}`，响应是整份 `public_catalog`，直接覆盖本地状态；`revision` 不匹配后端会报「目录版本已变化」。
- 安装：粘贴 JSON → `POST {action:'install', definition}`；响应同样是 `public_catalog`（不是 `{definition, params}`，那是 `migrate`），所以装完按输入里的 `typeId@version` 回选。
- 沙箱预览：优先 `window.CanvasPluginUI.mount(def, defaults, ()=>{}, {getState:()=>({}), key:'market:…'})`——复用 `static/js/canvas-plugin-ui.js` 既有的 `<iframe sandbox="allow-scripts">` + 严格 CSP + postMessage 桥，不另写一套；没有 `ui.html` 时按 `fields` 生成只读表单。

### 55.3 两个真坑

- 本地 `/api/mcp` 的非 GET 请求要求 `X-Art-MCP: 1`（`local_request` 里写死），否则 403「请通过 MCP 工具面板操作」——前端 `api()` 必须带这个头，光有 cookie 不够。
- 开关的 `<input>` 是视觉隐藏的，`.switch .track` 盖在上面会 `intercepts pointer events`，Playwright 与真人都点不到；CSS 给 `.track` 加 `pointer-events:none`，点击落到 `label.switch`。

### 55.4 入口

`static/js/plugin-entry.js`：拼图图标，画布页走 `ChatShell.mount`（挂 `#quickToolbar .toolbar-fixed`），对话生图页挂 `#chatTopbar .chat-history-control`，点开新标签 `/static/app/plugin-market.html`。画布页的工具条要等工程载入才出现，所以入口带 500ms × 40 次重试（`usage-entry.js` 同改），否则脚本先跑完就再也挂不上。

### 55.5 验收

- `scripts/_ui_check_plugin_market.py`（真实浏览器 + 真接口）：13 项全 PASS——目录与列表条数一致、搜索过滤、已停用筛选、参数表、沙箱预览区、无 `ui.html` 时自动表单、停用后进 `disabled`、再开恢复、安装对话框、非法 JSON 中文提示、可关闭、无前端报错。截图 `.cache/ui-check/plugin-market.png`。
- 启停走真接口会改线上目录，脚本用 `try/finally` 兜底恢复，跑完 `disabled=[]`。
- 回归：`_ui_check_nav.py` 19 项、`_ui_check_chat_find.py` 16 项、`_ui_check_subagent.py` 15 项全 PASS。

## 56. 全局技能：装一次，所有角色默认带上

参考 Claude Code 的多级作用域与 openhanako 的「全局注册 + 按 agent 开关」，但只做到两层：**全局层 + 角色层**。项目规则（工作目录里的 AGENTS.md / CLAUDE.md）本来就已经跨角色共享，这次补的是技能本身。

### 56.1 规则

- 存储 `<ability-library>/global_skills.json`，`{"skills":[{skill, mode, keywords, enabled, enforced}]}`；`mode ∈ auto|pin|keyword`，非法值回落 `auto`，keywords 去空、逐条 strip、限 12 条各 40 字，整体限 60 条。
- 合并顺序：先铺全局，再铺角色；同名一律按角色（`core/persona_runtime.merge_bindings`）。
- 角色写 `enabled:false` 就真关掉这一条；只有全局项标了 `enforced` 才关不掉。
- 全局 `enabled:false` 等于全角色都不带，但角色显式重新打开仍然生效。
- 注入文案区分来源：`全局常驻技能 xxx` / `全局技能 xxx`，角色自己的是 `常驻技能` / `岗位技能`；全局与角色的 pin 共用 `PIN_BUDGET`(8000)，全局 auto 只给 name + description。

### 56.2 接入点

- `routers/ability_packs.py`：`read_global_skills()` / `write_global_skills()`；试聊 `trial_context` 先 `merge_bindings` 再算 auto 匹配，避免「全局按需技能在试聊里命中却不给正文」。
- `routers/chat.py`：三处 `build_context` 都传 `global_bindings=read_global_skills()`，`inner_voice=True` 那处不动。
- API：`GET/PUT /api/packs/skills/global`。**这两个必须注册在 `PUT /skills/{name}` 之前**，否则 `/skills/global` 被 `{name}` 吃掉，报 422「body.content 缺失」。
- 前端：`skill-library.html` 的「全局规则」弹窗内新增「全局技能」块（下拉选择 + 列表，每行 关/按需/常驻 + 删），数据走上面两个接口；`.global-skills*` 样式在 `skill-library.css`。

### 56.3 验收

- `pytest tests/test_global_skills.py -q` 11 项：合并优先级（角色关、enforced、角色模式优先）、pin 进上下文、auto 只注入名称、keyword 需命中、坏 JSON 不炸、keywords 清洗、PUT→GET 往返、未知技能 422、试聊上下文带上全局常驻。
- 回归 `pytest tests/test_global_skills.py tests/test_inner_voice.py -q` 22 passed。
- 真机 Playwright（临时脚本跑完即删）：252 个可选技能、加入两条互不覆盖、改成常驻落库、清空后列表回空、无前端报错；截图 `.cache/ui-check/global-skills.png`。
- 技能库数据本身有个既有瑕疵：不少条目 `description` 是 `>`（frontmatter 只写了 `>` 占位），弹窗里对这类条目只显示名字，不显示破折号。

### 56.4 启动服务的实际做法

本轮 `cmd /c start "" /min python main.py` 两次都没起来（无进程、无日志）；`Start-Process -NoNewWindow` 能起来但会随 PowerShell 会话被回收，隔几轮再访问就 connection refused。真正稳的是让父进程不是这个 shell：

```powershell
$py = "C:\Users\...\python.exe"
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = "`"$py`" main.py"; CurrentDirectory = 'H:\AI-Tools\islechain' }
```

返回 ProcessId，父进程是 WmiPrvSE，会话结束后仍在。启动约 15 秒，端口探活通过再跑验收；日志用 `*>> .cache\boot.log` 重定向或直接看终端。

## 57. 全局技能复查：真 bug 与体验问题

上线当天做了一轮挑刺，结论分两类：真会出错的（已改）、以及先记下来的设计边界。

### 57.1 真 bug（已修）

- **同名规则会被塞进上下文两遍**。`global_skills.json` 里同一技能写两条，`build_context` 就注入两份正文，常驻预算瞬间吃一半。修法：`write_global_skills` / `read_global_skills` 按 skill 去重只留第一条，`merge_bindings` 里再加一道 `name in used` 兜底。
- **全局技能会把所有角色的工具白名单一次掐死**。白名单是 `_skill_tool_allowlist(equipped)` 对各技能 `allowed_tools` 求交集；全局技能一进 `equipped`，它写的限制对所有角色生效，加一个全局技能可能让所有角色突然「没有网页读取权限」。修法：`build_context` 额外返回 `persona_equipped`（只含角色自己那条线），`chat.py` 三处白名单改用这个字段；全局技能只影响「带不带正文」，不再参与收紧工具。
- **角色覆盖了同名技能，文案还写「全局技能」**。原来按「名字出现在全局列表里」判来源，角色自己那条也被贴上全局标签。修法：`merge_bindings` 给每条打 `scope`（global/persona），文案按 scope 出；顺手修了试聊里全局项被二次合并降级成角色技能的问题（`scope` 用 `rule.get('scope') or 'persona'` 保留来源）。
- 回归：`pytest tests/test_global_skills.py` 15 项（新增重复去重、角色技能不误标全局、全局不收紧白名单、角色技能仍收紧白名单），全量 73 passed。

### 57.2 体验问题（已改）

- 252 个技能平铺在一个 `<select>` 里、按目录原顺序排，找技能靠肉眼翻。改成：搜索框（技能名 + 分类）+ 按分类 `<optgroup>` 分组，候选数实时反馈（搜「场景」252 → 24），没候选时按钮变「没有可加的」并禁用。
- 删除只点一下就把全局配置删了，误触代价是所有角色一起丢技能。改成两段式：第一下变「确认」，4 秒内再点才落库。
- 库里已经删掉的技能还留在全局配置里，界面只显示一个干名字，看不出异常。改成虚线警告行 + 「技能已不存在，建议删掉」，并禁用它的模式下拉（只能删）。
- 入口叫「全局规则」，说明里只有「规则与工作目录」，新加的技能没人找得到。按钮 title 与弹窗副标题补成「规则 / 技能 / 工作目录」。
- 角色那边完全看不到自己实际带着哪些全局技能，文案却说「角色可以关掉」。现在角色 rail 的「会什么技能」会把全局项列出来（虚线边 + `全局·常驻 / 全局·按需` 标签），右侧 `×` 写一条 `enabled:false` 的同名绑定＝「这个角色不带」，其它角色不受影响；计数也把全局项算进去。
- 数据层的既有瑕疵：不少技能 `description` 是 `>` 占位，弹窗和 rail 都对这类值不再显示破折号，统一说「所有角色共用」。

### 57.3 验收

- 弹窗：`.cache/ui-check/global-skills-v2.png`（搜索、分组、常驻、失效行警告）。
- 角色侧：`.cache/ui-check/rail-global.png`（全局项虚线行 + 全局·常驻标签）。
- 两个 Playwright 脚本都是真接口 + 真浏览器，跑完自行还原（角色 `skill_bindings` 备份回写、全局清空）。

### 57.4 还没做的边界（记着，别当已完成）

- `enforced`（角色关不掉）只有后端语义和测试，界面没有开关，属于「预留但不可达」。→ 已在 §58.1 补上开关。
- 全局技能只作用于**角色会话**。没有角色的普通对话本来就不装配任何技能上下文，所以「全局」在这里等于「所有角色」，不等于「所有对话」。→ 已在 §58.2 打通。
- 常驻正文超 `PIN_BUDGET`(8000) 是硬截断，可能切在某个技能正文中间；全局常驻多了会加剧这个问题，暂时只靠「常驻别配太多」的使用约束。→ 已在 §58.3 改成整块装。
- 每轮对话会读 3–4 次 `global_skills.json`（`chat.py` 三处 + 试聊）。文件很小，暂不加缓存；真出现性能问题再按 mtime 缓存。→ 已在 §58.4 加缓存。

（以上四条原文保留作对照，后面的 §58 是收口记录。）

## 58. 全局技能四件遗留，逐条收口

§57.4 记的四条边界，这一轮按顺序做完了。

### 58.1 `enforced` 有了界面开关

每行多一个 `可关 / 强制` 小按钮：点一下写 `enforced`，`强制` 是实心强调色。角色的 rail 里，强制项不再给 `×`，只留一个 `强制` 标签（`title` 写着「要改得去全局规则里改」），避免用户点了没反应。后端语义早就有了，这次只是把它变可达。

实现顺带修了一个显示漏洞：角色写过同名绑定又被全局强制时，rail 原来会两边都不显示。现在 `railGlobalSkills()` 对强制项一律按全局展示，并把这些名字从角色自己的绑定行里剔掉，避免同一技能出现两行。

### 58.2 普通对话也带全局技能

`/api/chat/stream` 与 `/api/chat` 在没有角色的分支里，用 `build_context({}, catalog, message, global_bindings=...)` 生成段落，然后：

- 流式：`stream_chat(..., extra_sections=...)`，在保留 `SYSTEM_PROMPT` 的前提下追加（不能走 `compose_system`，那个函数是 `sections or fallback`，会把基础提示整段顶掉）；
- 非流式：直接 `'\n\n'.join([system_prompt] + sections)`。

仍不带心里话契约：那套要有角色的四池设定。端到端测试 `test_plain_stream_prompt_carries_global_skill` 用 MockTransport 拦模型请求，断言第一条 system 里有 `全局常驻技能 pin-only` 和正文。

### 58.3 常驻预算改成整块装

原来 `joined[:PIN_BUDGET]` 会切在某个技能正文中间，模型拿到半套规则还以为自己看全了。现在逐块累加，装不下就整条跳过、名字收进 `skipped_pins`，并在上下文末尾写一行「常驻技能超出预算没装进去：xxx（要用就改成按需，或先取消别的常驻）」，让模型和人都知道少了什么。返回值里 `pin_chars` 仍是实际占用字数。

### 58.4 全局技能读取加了缓存

`read_global_skills()` 原来每轮读 3–4 次磁盘。现在按 `(路径, st_mtime_ns, st_size)` 缓存，命中就直接返回深拷贝；`write_global_skills()` 写完显式 `invalidate_global_skills_cache()`，外部手改文件靠 mtime 自动失效。坏 JSON 仍然只影响这一层，不会把角色对话拖死。

### 58.5 验收

- `pytest tests/test_global_skills.py` 21 项：新增预算整块跳过、缓存写后失效、返回值是副本、外部改文件被拾取、普通对话端到端注入。
- 回归 `tests/` 相关七组 89 passed / 61 subtests。
- 真机：`.cache/ui-check/rail-global-locked.png`（强制项无 ×、标签强调色）、`.cache/ui-check/global-skills-locked.png`（弹窗里 `强制 / 可关` 两种态）；弹窗 `可关 → 强制` 与后端 `enforced` 双向对齐，跑完自动还原角色绑定并清空全局。
- 运维：这一轮又碰上 `Start-Process` 起的服务随会话被回收，改用 WMI `Win32_Process.Create` 起独立进程，父进程是 WmiPrvSE，会话结束照样活着（详见 §56.4）。

---

## 56. 对话页内插件面板（插件对齐收尾）

### 56.1 为什么还要一个面板

§55 的插件市场是独立页，点顶栏图标就跳走，和「剩余功能都在对话生图这套里做」的基准冲突。这一批把浏览/启停/预览搬进对话页右侧抽屉 `ChatPluginPanel`，装新插件仍走市场页（要粘贴 JSON，独立页更合适）。

### 56.2 实现

- `static/modules/chat-plugin-panel.js`：`open()` / `close()` / `isOpen()` / `refresh()`。
  - 左列表（搜索 + 启用点 + `typeId`）+ 右详情（启停开关、执行器/风险徽章、参数表、沙箱预览、`contributions.page`）。
  - 目录走 `GET /api/mcp/node-catalog`，启停走 `POST {action:'enabled', …}`（带 `X-Art-MCP: 1`，响应即整份 `public_catalog`）。
  - 沙箱预览复用 `CanvasPluginUI.mount`，所以对话页也得引 `js/canvas-plugin-ui.js`。
  - `Esc` 关闭并归还焦点；首屏读取前先给「正在读取目录…」占位，避免空列表看着像坏了。
- `static/css/chat-plugin-panel.css`：`.cpp-overlay` 全屏遮罩 + 760px 右抽屉，`z-index:100`；开关用 `.cpp-track`（`pointer-events:none`，同市场页的坑）。
- `plugin-entry.js`：有 `ChatPluginPanel` 就地开面板，没有（画布页）才 `window.open` 市场页。
- `chat-find-entry.js` 的 `enabled()` 把 `.cpp-overlay:not([hidden])` 一起排除，面板开着时页面级 Ctrl+F 让位。

### 56.3 顺手修掉的两个真 bug

- `static/app/generation-workspace.html` 里有一段 CSS 缺 `<style>` 起始标签（上一批插引用时吃掉的），结果 500 多行 CSS 当成正文文本渲染在页面左上角，`#zimagePage` 那批样式全部失效。补回 `<style>` 后正文干净、样式生效。
- `core/json_store.py` 的 `os.replace` 在 Windows 上偶发 `PermissionError: [WinError 5]`（目标文件正被读/被杀软扫），`test_party_repeat.py` 因此间歇失败（两次跑失败参数不同）。抽了 `_replace_with_retry`（6 次，30ms 起线性退避），仍是原子替换，只是冲突时重试。

### 56.4 验收

- `scripts/_ui_check_chat_plugins.py`（真实浏览器 + 真接口）：15 项全 PASS——顶栏入口、就地面板不跳页、列表条数=目录定义数、头部统计、搜索过滤、参数表、沙箱预览区、只读自动表单、详情标题与开关、面板开着 Ctrl+F 让位、面板里停用写回目录、再点恢复、Esc 关闭、关掉后 Ctrl+F 回来、无前端报错。截图 `.cache/ui-check/chat-plugin-panel.png`。
- 回归：`_ui_check_chat_find.py` 16 项、`_ui_check_subagent.py` 15 项、`_ui_check_nav.py` 19 项、`_ui_check_plugin_market.py` 13 项全 PASS；pytest 35 passed。

---

## 57. 插件权限闸门（首次启用要确认）

### 57.1 现状与缺口

`core/node_catalog.py` 早就有 `permissions(value)`（`http-post` / `credential-reference` / `local-process` / `trusted-code` / `python-dependencies`），但从来没暴露给前端，也没在启用时用上——等于「有分类、无门禁」。这一批补上：

- `public_catalog()` 增加两张表：`permissions: {"typeId@version": [...]}`、`confirmed: [...]`（已确认过的键）。
- `set_enabled(..., confirm=False)`：启用一个 `permissions` 非空的插件时，若该键不在 `confirmed` 里且 `confirm` 不为真，抛 `ConfirmationRequired`（带 `key` 与 `permissions`），**不落盘**；确认后把键写进 `confirmed`，之后再启停不再追问。
- 路由 `POST /api/mcp/node-catalog` 捕获它，返回 `409` + `detail = {message, requiresConfirmation, key, permissions}`。

### 57.2 前端

- `plugin-market.js` 与 `chat-plugin-panel.js` 的 `api()` 都识别对象型 `detail`（老逻辑把 `detail` 当字符串，遇对象会显示 `[object Object]`）。
- 拿到 `requiresConfirmation` 时不弹原生 `confirm`（无头环境不可用），改为在详情里渲染确认条：市场页 `.confirm-bar`、对话面板 `.cpp-confirm`，一句话说明风险 + 「确认启用」按钮；点它带 `confirm: true` 重发一次。状态里 `confirm` 只在当前选中项显示，切走即失效。
- 详情徽章多一个「首次启用需确认」（`permissions` 非空且未确认时）。

### 57.3 一个必须绕开的坑

第一版把 `permissions` 塞进每个 `definition` 里返回，结果 `test_agent_plugin_tools.py` 两个用例直接挂：definition 的形状参与 `digest()` 版本校验，也会进 `NodeDefinition` 校验（`extra='forbid'`），多一个键就判「定义已变化」。改成**单独成表**，前端读 `catalog.permissions[key]`。

### 57.4 Windows 原子替换

`node_catalog._write` 也踩到 `PermissionError: [WinError 5]`（写目录时目标文件正被读）。把 §56 里的重试抽成 `core.json_store.replace_with_retry(tmp, path)` 并让 `_write` 改用它；`atomic_write_json` 内部同源。其它 12 处 `os.replace`（素材、备份、CLI 状态等）暂未统一，遇到再逐个换。

### 57.5 验收

- `tests/test_plugin_permissions.py`（4 项）：权限表暴露、未确认被拒且不改状态、确认后启用并记住、纯文本插件不需要确认。
- `scripts/_ui_check_chat_plugins.py` 加到 19 项：敏感插件存在、首次启用出确认条且目录仍是停用、点确认后启用并落 `confirmed`、已确认过的不再追问。截图 `.cache/ui-check/chat-plugin-confirm.png`。
- pytest 68 passed（含 `test_agent_plugin_tools.py`、`test_node_plugin_builds.py`）；`_ui_check_plugin_market.py`、`_ui_check_chat_find.py`、`_ui_check_subagent.py`、`_ui_check_nav.py` 全 PASS。

---

## 58. 插件组件插槽 + 细粒度权限细节

### 58.1 组件插槽（对齐 `PluginWidgetView`）

openhanako 的 `PluginWidgetView` 让插件把 UI 挂进宿主的具名插槽。islechain 落地为「定义里声明 slot，宿主页面放一个容器」：

- 模型：`NodeContributions.widgets: [{slot, title, body?}]`，`slot` 只允许 `chat.composer` / `canvas.panel`（最初还留了 `chat.sidebar`，见 §60.1 已撤），同一插槽不可重复声明，单插件最多 3 个。只声明 widgets 也算「有贡献」（`nonempty` 校验放行）。
- 前端 `static/modules/plugin-widget.js`：`window.PluginWidget`，扫页面上所有 `[data-plugin-slot]` 容器，按当前目录筛「已启用 + 该插槽有声明」的插件，逐张渲染 `.pw-card`；有 `ui.html` 就复用 `CanvasPluginUI.mount` 进沙箱 iframe，否则只显示声明的 `body` 文案。停用的插件不渲染，容器自动 `hidden`。`refresh()` 可手动重读目录。卡片头的「详情」动作见 §60。
- 宿主：对话生图页在 `#generationComposer` 上方放了 `#pluginWidgetSlot[data-plugin-slot="chat.composer"]`，样式在 `css/plugin-widget.css`；画布 AI 面板 footer 里是 `[data-plugin-slot="canvas.panel"]`。

### 58.2 细粒度权限细节

粗粒度权限（`http-post` / `local-process` …）只说“会联网/会跑命令”，用户没法判断对手方是谁。新增 `permission_details(value)`：

- `host.http`：`向 api.example.com 发 HTTPS 请求`、`引用本机凭据 example-token`、`轮询 api.example.com 的任务状态`（轮询 URL 本来就强制同源，所以这里同名是事实）。
- `host.cli`：按 typeId 落到 `调用 Unity batchmode` 或 `调用已打开的 Unity 编辑器`。
- `worker.python`：`在隔离 Python 进程里跑这个插件的代码` + `加载依赖：numpy`。
- `public_catalog()` 新增 `permissionDetails`（键同 `permissions`）；`ConfirmationRequired` 的消息改成用这些具体目标拼，409 的 `detail.details` 也带回去。
- 市场页与对话页插件面板都多一个「权限」块：逐条列出目标；没有任何权限时明确写「不需要额外权限，只做本机文本处理」，而不是整块消失。

### 58.3 验收

- `tests/test_plugin_widgets.py`（7 项）：widgets 存储透传、重复插槽与未知插槽被拒、只声明 widgets 合法、HTTP 三项目标文案、CLI/worker 目标与依赖、确认消息含具体域名与凭据、安全插件无细节。
- `scripts/_ui_check_plugin_widgets.py`（本批已扩到 15 项，`context.route` 打桩注入同时声明 `chat.composer` + `canvas.panel` 的插件）：插槽容器存在、卡片渲染、标题与 `typeId`、沙箱 iframe 且内含插件 HTML、停用后插槽隐藏、市场页「组件插槽」与「权限」块、面板列出插槽、详情直达、画布宿主、`?type=` 预选、无报错。截图 `.cache/ui-check/plugin-widget-slot.png`、`plugin-market-widget.png`、`plugin-widget-canvas.png`。
- pytest 84 passed；六套真实浏览器验收（插槽、面板、市场、查找、子代理、画布导航）全 PASS。刚重启那一次查找/子代理/画布三套各抛过 traceback，是服务冷启动导致的连接抖动，单独与顺序重跑都过。

### 58.4 还没做的

- 组件是只读展示，没有回写对话/画布的通道（回写要新事件总线，比这批重）。
- 权限仍是「首次启用确认 + 具体目标披露」，没有按资源逐项授权（例如只允许某域名一次调用）。

---

## 59. 角色对话改不了自己的记忆：工具从来没发下去

### 59.1 现象与根因

用户在角色「顾临」里说「以后叫我焕亮」，角色回了一段 `<output><memory_write name="用户称呼">焕亮</memory_write><memory_forget name="用户叫宇良"/></output>` 然后说「改好了」，刷新记忆页一个字没变。

查下来是三层叠加，任何一层都足以让记忆写不进去：

1. `routers/chat.py` 的角色分支把 `want_tools` 覆盖成 `bool(server_ids)`（Nov 30 重构时引入）。角色会谈里没勾 MCP 服务时 `server_ids` 为空 → `want_tools=False` → 走 `plain_stream`，**一个工具都不发**，模型只能编 XML 假调用。
2. 就算发了工具，对话页的 `run_model` 从来没传 `persona_state`（只有画布 AI 和小队传），所以 `fixed_tool_specs()` 里那批内置工具（含 `memory_write`/`memory_forget`）根本没进清单。
3. 角色会话固定 `readonly_tools=True`，`mutating` 集合里的记忆写入会被整批剔除；`approve()` 又是一律 `granted: False`。

### 59.2 修法：角色工具发下去，但只多开「自己的记忆」

- `core/agent_runtime.run_model(..., writable_tools=())`：只读过滤的四个位置（fixed specs 过滤、calls 的 risk 丢弃、`readonly_names`、执行前的兜底校验）都认这个白名单，其余写工具照旧剔除。
- `routers/chat.py`：新增 `ROLE_WRITABLE_TOOLS = {'memory_write','memory_forget'}` 和 `role_state(persona, runtime, catalog)`（照 `party_engine._member_state` 的形状，`captain=False`、不带委派），角色分支 `persona_state = role_state(...)`、`want_tools = True`，`run_model(..., writable_tools=ROLE_WRITABLE_TOOLS, persona_state=persona_state)`。
- 角色会话因此重新拿回自己的技能检索（`search_skills`/`read_skill`）、记忆召回、书桌、只读文件工具；`fs_write`/`fs_edit`/`shell_run`/`mcp_toggle`/`global_rule_write` 仍然不发（`readonly_tools` 继续管），`memory_*` 本身也不需要审批（`_persona_tool_result` 的 `needs_approval` 里没有它们）。
- 角色分支的引导语改成「可以调用本角色已装配的工具（查技能、读文件、读写自己的记忆）」，并补一句「不要用文字假装已经改过任何东西」——模型手上没工具时最容易犯的就是这个。
- 试聊页 `/api/packs/personas/{name}/trial/stream` 走同一个 `stream_chat`，一并修好。

### 59.3 验收

- 新增 `tests/test_chat_persona_memory.py`：MockTransport 拦两次模型请求，断言角色会话的 `tools` 含 `memory_write`/`memory_forget`、且不含 `fs_write`/`fs_edit`/`shell_run`/`mcp_toggle`/`global_rule_write`；模拟模型发 `memory_write` 调用后断言 `ability_packs.add_role_memory` 真的被调、第二轮拿到工具结果。
- 真机（freeapi 渠道）：对话页发「以后叫我焕亮，把记忆里『用户叫宇良』那条停用」，流里出现 `memory_forget completed`、`memory_write completed`，记忆接口立刻能查到 `用户称呼是焕亮。`，原 `test-02` 那条变 `enabled: false`。
- 回归：`test_chat_persona.py`、`test_agent_context.py`、`test_workspace_tools.py`、`test_global_skills.py`、`test_inner_voice.py`、`test_chat_selected_files.py`、`test_agent_chat_cli.py` 共 68 passed，仅 `test_role_summary_rolls_forward_every_ten_new_complete_turns` 与 `test_telegram_party_chat_uses_durable_dispatch_queue` 两个既有失败（与本轮无关）。

### 59.4 还没做的

- 旧记忆里可能同时留着互相矛盾的条目（这次就有一条自动总结生成的「称呼用户为宇良」仍 enabled）。模型只会停用自己识别到的那些，是否要「写入新称呼时自动停用同 track 的旧称呼」得单独定策略。
- 非流式 `/api/chat` 的角色分支仍是不带工具的纯文本回复；对话页用的是流式接口，暂未动它。

### 59.5 顺手修掉：模型写的记忆在面板里改不动

`PUT/DELETE /api/packs/personas/{name}/memory/{entry_id}` 把 `entry_id` 声明成 `uuid.UUID`，可模型自己写下的条目 id 是 `role-8997d97d`，老数据还有 `test-01` 这种——面板点「改 / 删」直接 422，只有 uuid 形态的条目能操作。改成 `str` + `[A-Za-z0-9_-]{1,64}` 校验（与全局规则那条路由一致），非法 id 返回 404 且不碰存储。`tests/test_persona_memory_ids.py` 三项覆盖：`role-*` 能改能删、旧 `test-01` 能删、非法 id 被拒。

---

## 60. 插件插槽收口：双宿主 + 详情直达

### 60.1 插槽从三个收敛到两个

原设计里 `chat.sidebar` 一直找不到可信宿主：对话生图页没有常驻 `aside`，唯一的候选 `#chatHistory` 是历史下拉列表，`render()` 每次 `innerHTML` 重写，插件卡塞进去会被冲掉。与其留一个永远渲染不出来的 slot，不如先把取值收敛成真能落地的两个：

- `core/node_catalog.py`：`NodeWidget.slot: Literal['chat.composer', 'canvas.panel']`，`chat.sidebar` 从合法取值里撤掉（声明它会直接被校验拒）。
- 测试与桩定义同步换成 `canvas.panel`（`tests/test_plugin_widgets.py` 7 项仍全过）。

### 60.2 画布 AI 面板补上 `canvas.panel` 宿主

- `static/js/canvas-agent.js` 的 `buildDialog()`：在 `.canvas-agent-footer` 内部、`[data-agent="references"]` 之前插入 `<div class="pw-host" data-plugin-slot="canvas.panel" hidden></div>`，跟输入框同一条视觉流。
- `static/canvas.html`：head 里（`chat-find.css` 之后）引 `css/plugin-widget.css`，`</body>` 前以 defer 引 `modules/plugin-widget.js`。没引 JS 时容器保持 `hidden`，不会留空白块。

### 60.3 组件卡「详情」动作

卡片头新增 `.pw-more` 按钮（`data-widget-detail="<typeId@version>"`），用 document 级捕获监听统一接管，避免卡片重渲染后丢绑定。`openDetail(key)` 分两条路：

- 有 `window.ChatPluginPanel`（对话生图页）→ `ChatPluginPanel.open({type: key})` 就地开面板并选中该插件；
- 否则（画布页）→ `window.open('/static/app/plugin-market.html?type=' + encodeURIComponent(key))` 开市场页直达。

`ChatPluginPanel` 为此加了 `state.pending`：`open({type})` 先记下目标，`applyPending()` 在 `load()` 的「已缓存直接渲染」与「拉完目录」两处各调一次，面板已经开着时再点详情也能就地切换选中项。

### 60.4 市场页 `?type=` 预选

`static/js/plugin-market.js` 的 `state.selected` 初值改从 `location.search` 取 `type`，目录拉回来时若该键不存在会退回第一条（不会卡在空详情）。这样从画布组件卡点「详情」进来的落地页就是那个插件。

### 60.5 验收

- `scripts/_ui_check_plugin_widgets.py` 扩到 15 项，桩插件同时声明 `chat.composer` 与 `canvas.panel`：除原有 11 项，新增「组件卡详情 → 面板打开且选中该插件」「市场页 `?type=` 预选」「画布 AI 面板有 `canvas.panel` 插槽且渲染出卡片」三组，截图新增 `.cache/ui-check/plugin-widget-canvas.png`。
- 回归：`_ui_check_plugin_market.py` 13 项、`_ui_check_chat_plugins.py` 19 项全 PASS；插件相关 pytest 27 passed（含 9 subtests）。
- 踩到的坑：市场页 `?type=` 断言第一次写成在 `networkidle` 后立刻读 class，会读到渲染前的 `item`——改成 `wait_for_selector('.item.is-on')` 后稳定；组件卡 inner_text 里版本号是 `demo.widget v1.0.0`，不是 `demo.widget@1.0.0`。

### 60.6 还没做的

- 组件仍是只读展示（点详情只是跳去配置），回写对话/画布要新事件总线，单独一批。
- `chat.sidebar` 若确实想要，需要先在对话页做一个不被重写的常驻右栏，再放宿主。

---

## 60. 角色要能改「自己的一切信息」，不只是记忆

### 60.1 口径

「自己的信息」= 角色卡上属于这个角色的东西：人格（名字/简介/岗位规则/标准/验收/分类/自动记忆）、身份（identity / public_face / yuan / avatar_style）、标签习惯性格（tags / habits / traits）、外观（look / visual / ref_images）、技能装备（skill_bindings）、自己的首选模型（model_preference）、自己的书桌（write_desk）、记忆与记忆固定（memory_* / pin_memory / unpin_memory）。

不放开的仍然是「用户授权范围」而不是角色信息：`server_ids`、`allowed_cli`、`trusted_tools`、`hidden`。角色不能给自己扩权，也不能自己藏起来。

### 60.2 实现

- `core/persona_runtime.fixed_tool_specs`：`persona_update` 的参数从 7 个扩到 18 个（新增身份、标签习惯性格、外观、技能装备数组），描述改成「改自己的一切信息，但工具权限不行」。
- `routers/ability_packs.update_persona_fields`：allowed 集合同步扩宽；`skill_bindings` 逐条过 `PersonaSkill` + 技能目录存在性校验（写错名字给「技能不存在 x；先用 search_skills 查准确名字」，避免把死技能写进角色卡）；仍走 `PersonaPatch` + `_clean_persona_payload(partial=True)` 的同一套清洗。
- `core/agent_runtime`：`persona_update` 执行器透传新字段；`pin_memory`/`unpin_memory` 的注册条件改成「只读会话里只要 `pin_memory` 在 `writable_tools` 也放行」，否则本轮放开写权限时仍看不到这两个工具。
- `routers/chat.py`：`ROLE_WRITABLE_TOOLS` 扩成 `memory_* / persona_update / model_preference / write_desk / pin_memory / unpin_memory`；`approve()` 对这几个直接 `granted: True`（并推一条「已允许角色修改自己的信息（xxx）」），MCP 写工具、`fs_write`、`shell_run`、`mcp_toggle`、`global_rule_write` 照旧跳过。`role_state()` 补 `memory_pin` 回调，`search_skills` 的检索范围改成整个技能目录（配 `resolve` 回落），角色才查得到「有哪些技能可以装」。
- 引导语与 `build_context` 的「动手方式」都补了一句：改自己的名字/简介/规则/标签/装备用 `persona_update`。

### 60.3 验收

- `tests/test_persona_self_edit.py` 三项：身份/标签/技能装备能写进去且 `server_ids`/`allowed_cli`/`trusted_tools`/`hidden` 被丢掉；不存在的技能被拒；MockTransport 的角色会话里工具清单含 `persona_update` / `pin_memory`、不含 `shell_run`，模型发 `persona_update` 后审批通过并真的调用 `update_persona_fields`。
- 真机（freeapi）：顾临说「把简介/标签/性格维度/对外身份改成…」，流里 `persona_update running → 已允许角色修改自己的信息（修改角色设定）→ completed`，`GET /api/packs/personas` 立刻看到新值；验证完用 `PUT /api/packs/personas/game:systems-designer` 还原。
- 技能装备真机：直接调 `update_persona_fields` 装 `asset-audit`（pin）→ 读回 `[{skill: asset-audit, mode: pin}]`；写 `no-such-skill` 被拒；再写 `[]` 还原。
- 回归：`test_persona_self_edit / test_chat_persona_memory / test_persona_memory_ids / test_workspace_tools / test_agent_context / test_global_skills / test_inner_voice` 68 passed。

### 60.4 还没做的

- 定时任务（`schedule_*`）仍只给主控会话；想让角色给自己排班得改 `captain` 口径。
- 技能装备只认 `skill_bindings`，旧的 `pin_skills`/`auto_skills` 字段没暴露给模型。
- 改名字/外观后，当前会话气泡上的旧名字要等页面重载才变（对话里存的是当时的快照）。

---

## 61. 角色在对话里看不到自己的头像和立绘

### 61.1 现象

用户问「头像立绘也能看到么」，顾临答「能找到很多头像文件，但我确实看不到图片内容，只知道路径和大小」——它没撒谎：对话页只把文字人设发给模型，图一张都没带；`trial_context` 里也从来没有形象段落（`persona_visual.context_lines` 默认只在「这一轮要画这个角色」时才注入）。

### 61.2 修法

- `routers/ability_packs.persona_appearance(persona)`：把角色卡上的形象信息翻成一段话——`visual.image_prompt` / `negative`、小人形象的物种/身高/发型/服装/帽子/道具/面部配饰（英文枚举值换成中文），再加一句「你已经有自己的头像和立绘，不要说你看不到自己」。`trial_context` 把它插在「当前对话角色 / 角色简介」之后，普通对话、试聊、非流式三条路都吃得到。
- `routers/chat.py`：新增 `role_self_images()` 与 `asks_own_look()`。用户这一轮提到头像/立绘/长相/形象/照片/截图/看看你/画你这类词时，把角色自己的 `avatar`（thumbnails/avatars/…）、`thumbnail`（thumbnails/…）和 `ref_images` 读成 data URL（最多 3 张，单张上限 6 MB），作为一条 `user` 消息插在最后一条提问之前，附一句「这些是你自己的头像与立绘，不是用户发来的附件」。流式和非流式两个入口都插。
- 不按每轮都塞图：正常聊天不付图片 token，也不会把纯文本模型打 400。

### 61.3 验收

- `tests/test_persona_self_image.py` 四项：形象段落含外观与「头像和立绘」、没有形象设定时返回空；MockTransport 断言「你长什么样」时请求里有两段 `image_url`，「帮我理一下规则」时一段都没有。
- 真机（freeapi）：问顾临「你长什么样？能看到自己的头像和立绘吗？按你实际看到的说」，它按图逐项说出棕发高马尾+浅绿发圈、绿色眼睛、橙色马甲白衬衫、白袜绿条纹、深蓝短裤、斜挎小包和手里那本绿色封皮书，与卡片头像一致，说明图真的到了模型侧。
- 回归：`test_persona_self_image / test_persona_self_edit / test_chat_persona_memory / test_persona_memory_ids / test_workspace_tools / test_agent_context / test_global_skills / test_inner_voice` 全过。

### 61.4 还没做的

- 只认角色卡上的头像/缩略图/参考图；工作目录里别的图片（比如自己生成的立绘原图）仍然「看得到路径看不到画面」，要看得另做一个图像工具把图带进工具结果。
- 触发靠关键词，不说「头像/立绘/长相」这类词、只问「你觉得你今天穿得怎么样」不会带图。

## 62. 记忆越改越多：改事实变成了「再记一条」

### 62.1 现象

用户截图里同一个事实并存好几条：「用户叫宇良」/「用户改名：之前叫宇良，现在叫煜亮」/「用户现用名：煜亮」；出图参数也是「1024x1024 steps 28」和「1536x1536 steps 40」两条同时 enabled。模型的写法是「新事实再写一条」，旧条目没人管。

### 62.2 修法（写入侧）

- `add_role_memory(..., replaces=)`：`replaces` 收关键词，也收条目 id（`role-d8dadd34` 这种）；命中的启用条目就地 `enabled=False` 并记 `superseded_by`。删前先查 id，再看文本包含。
- 同轨同 kind 且相似度 ≥ 0.62 的，不新增，直接覆盖那一条的 `text/value`（返回 `updated=True`）。
- 一字不差的重复：快速返回 `duplicate`，但如果这次带了 `replaces`，仍然把旧条目停掉再返回（原来直接 return，替换白传）。
- `stale_value_entries()`：纯文本相似度认不出「换值」（1024x1024 → 1280x1280 只有 0.435），所以另走数值比对——新句里出现「不再/改成/现在/旧」这类词，且带上了旧条目的 `1024x1024` 之类数值标记，就把旧条目标为过时。轨不同也能命中（模型常常不给 track）。
- `memory_write` 返回里加 `similar`（同轨、相似度 ≥ 0.3 的启用条目 id + 摘要，最多 3 条）和一句 `hint`：如果这次改的就是这些，把 id 填进 `replaces` 或 `memory_forget` 停用。模型下一轮能自己收尾。
- `memory_forget` 同时接受关键词和条目 id。

### 62.3 修法（存量清理）

- `deduplicate_memory_file()` 阈值从 0.9 放宽到「0.9 或（≥0.3 且同参数槽换值）」。`_same_value_slot()` 只看 `\d+x\d+` 这类分辨率标记：同一个槽但数值不同就判为同一件事，合并时以较新的那条为准（近似重复仍留信息更全的一条）。页面上点「合并」就能把 1024/1536 这种并存清掉。

### 62.4 验收

- `tests/test_memory_consolidation.py`：近似重复就地覆盖、关键词替换、按 id 替换、按 id forget、`similar` 提示后按 id 替换、换值自动停旧条、无 track 也能停、合并不相关条目不误并、合并换值冲突留新的。加上 workspace/persona memory 相关共 31 项全过。
- 真机（freeapi，顾临）：让它连改三次出图参数，每次新的都在旧条上就地改，旧 `test-04`（1024/28）最后一条 `enabled=False`，页面上只剩一条生效参数。

### 62.5 还没做的

- 「同一个意思换个说法」（「用户叫宇良」→「用户现用名：煜亮」，相似度 0.485）纯文本既认不出也合不了，只能靠模型主动带 `replaces` / 返回里的 `similar` 自纠，或者用户手动删。
- `memory_write` 的 track/kind 模型经常不传，落库是 `profile`；换值判断已经不考虑轨，但统计和合并仍按轨分组。


## 63. 按 openhanako 的架构补「语义整理」（dream）

### 63.1 为什么

§62 只在写入那一刻尽力，模型换个说法写一条新的、隔着几轮再改口，存量就会堆。openhanako 的做法是另开一条定时跑道：把当前活跃记忆整体交给模型做一次「同义/包含合并 + 旧值遗忘」，改完留快照可撤销。islechain 照这个移植。

### 63.2 五阶段

`core/persona_memory_dream.py` 一轮四步：

1. **整形＋原子化**：`build_payload` 只喂启用、非 `pinned`、非 `PROTECTED_KINDS`(`ban`) 的条目，每条 `- id ｜track/kind｜ 正文`。
2. **合并分类**：`DREAM_PROMPT` 要求模型只能给 `same_meaning`（同义换说法）/ `subsumes`（包含）/ `distinct` 三种关系，另外用 `forget-obsolete|transient|noise` 遗忘。硬规则：仅相关/同主题/矛盾不许合并；身份、偏好、边界、未完成事项不许忘；合并正文只能是原文重组且 ≤240 字；只能引用清单里的 id，每条恰好出现一次。
3. **落盘前复核**：`VERIFY_PROMPT` 独立问一次「合得对不对、有没有丢某条独有的内容、遗忘是否合规」。复核 payload 里额外列出 `distinct` 的条目并注明「没列出的＝原样保留」，避免真模型把保留项误判成删除。
4. **应用＋快照**：`apply_plan` 就地改一条正文、其余 `enabled=False` + `superseded_by` + `merged_from`；遗忘写 `forgotten_reason`。改之前 `save_revision` 把 before 全量 + plan + report 存成 `memory/revisions/<YYYYMMDD-HHMMSS>.json`（留 20 份），`restore_revision` 反向还原。

### 63.3 接口与自动跑

- `GET /api/packs/personas/{name}/memory/dream`：`state`（`lastRun`/`lastAutoDate`/`lastRestore`）+ `revisions`。
- `POST .../memory/dream`：手动整理，复用 `_memory_llm` 的渠道回退；失败写 `record_memory_health` 并在 detail 给原因。
- `POST .../memory/dream/restore`：`{"revision_id": "..."}`，缺省还原最近一份。
- 自动：`dream_role_memories()` 挂进 `core/agent_schedule.run_auto_summary()`（30 分钟一次的既有后台）。跳过 `memory_auto=false`、跳过启用条数 < `MIN_AUTO_ENTRIES=10`；同一逻辑日只试一次（先写 `lastAutoDate` 再跑，失败不重试风暴），单角色 180s 超时。
- 面板 `static/app/skill-library.html` 的 `renderMemory`：工具栏「整理」「撤销整理」；`GET /dream` 有 revisions 才显示撤销。

### 63.4 模型输出容错（都是真机撞出来的）

小模型给的结构经常不能用，原则是「看不懂就按不动处理」，不轻易整轮失败：

- 关系词认不出 → 降级 `distinct`；`RELATION_ALIASES` 认 `merge/same/duplicate/合并/包含/keep` 这些同义写法。
- 关系不是 `distinct` 但只有 1 条 id → 降级 `distinct`。
- 漏归组的条目自动补 `distinct`（`auto_kept`），不报错。
- 同组内 id 去重，跨组重复只取第一次。
- 忘记项理由认不出（`replaced/outdated/一次性/工具输出`…）→ 跳过这一条，保留记忆；id 为空同样跳过。
- 引用到**已停用**的 id → 静默剔除（历史条目不再参与整理）；引用到根本不存在的 id 才报错。
- JSON：`_extract_json` 用括号配平截取第一个完整对象（跳过字符串里的花括号），失败再去尾逗号重试一次。

### 63.5 踩过的坑

- `apply_plan` 合并落点如果选中已停用条目，事实会「消失」——`_oldest` 改成启用优先，且强制 `enabled=True`。
- `build_payload` 一开始把停用条目也喂给了模型，第二遍整理会去合并早已遗忘的 `test-04`、`role-4095d541`，复核直接判「丢了独有信息」。只喂 `live_entries()` 之后，第二遍干净地把 `test-06` 和 `95358334` 这两条真正重复的并掉。
- 测试里 `patch.object` 忘了 `.start()`，导致真机模型被调用、测试假绿。

### 63.6 验收

- `tests/test_memory_dream.py` 8 项（合并留一条＋revision、撤销还原、忘 obsolete、复核拒写、漏组保留、pinned 不动、停用条不参与、未知 id 拒绝）＋ `tests/test_memory_dream_route.py` 1 项；`pytest tests -k "memory or facts"` 72 项全过。
- 真机（freeapi/auto，顾临 `game:systems-designer`）：
  - 第一遍 9→8：`role-7741c810` 三条宇良/煜亮合并成「曾叫宇良，现为煜亮；聊天时直接叫名字即可。」，旧 1024 参数与「昨天心里话」被遗忘（`20261203-122618`）。
  - 第二遍 8→7：`test-06` 与 `95358334` 合并成「长期项目是IsleChain角色系统，最近在收尾记忆链路。」（`20261203-123143`）。
  - 第三遍 3 秒返回 `changed:false`——稳定，不再反复改写。
  - `POST .../dream/restore` 撤过 `20261203-121650`，旧条目全部回到启用。

### 63.7 改成「真删」（照 openhanako，文件即真相）

一开始整理只是 `enabled=False`，面板里灰条越堆越多，看着像「没整理干净」。按 openhanako 的做法改成：

- `apply_plan` 合并只留一条改正文，其余 **`entries.pop()`**；遗忘同样 **物理删除**；顺带把历史遗留的 `enabled=false` 灰条一起清掉（`purged`）。
- 合并前的原文不再写进 `merged_from`（否则旧句子还留在文件里），只留在 revision 快照里。
- 面板去掉「停用/启用」按钮和灰条折叠，删就是 `DELETE /memory/{id}`；删除前 `save_revision(trigger='delete')` 留底，「撤销整理」整份换回。
- 撤销走 `restore_revision`：`entries.clear()` 后写入快照 before，删掉的条目真的回来。
- 存量清理：顾临 14 条 → 5 条（保留冷色调偏好、禁真人肖像、煜亮称呼、IsleChain 项目、禁真实情感），快照 `20261203-131226` 可整份还原。

### 63.9 只留一个「整理」入口

面板的「合并」和「整理」两套逻辑容易误解：合并只认字面相似度（≥0.9，或 ≥0.3 且同参数槽换值）并要求 track/kind/固定状态一致，同义换说法（「我的名字叫煜亮」vs「用户本名煜亮，曾用名宇良」只有 0.205）永远合不上，用户点了只会看到「没有重复记忆」。

- 面板去掉「合并」按钮，只留「整理」。
- `dream_memory` 开头先跑一次 `deduplicate_memory_file`（字面完全重复，无损、不用模型），`merged` 计入这次整理的结果。
- 提示词加一条主语核对：把用户的属性写成「我叫…」「我的喜好…」的要改回「用户…」，反过来也一样，只改主语不加新事实。
- 复核不再整轮阻挡：`verify_issues` 返回意见，第二次仍不通过时 `relax_plan` 只把被点名的条目降级成各自保留，其余改动照常落盘；复核自己输出坏了就当无意见（`report['review']` 里记一句），快照在可以撤。
- 真机：顾临 9 条→8 条（煜亮/称呼两条合并），再跑 8→7（「叫他主人」并进同一条），第三遍 `changed:false` 稳定。

## 69. 角色包：一个角色一个目录（照 openhanako）

### 69.1 之前的散落

`personas/<sha256(id)>/` 里只有 `memory/`，角色卡在全局 `personas.json`、头像在 `thumbnails/avatars/<slug>.png`、立绘历史在 `portrait-history/`。想「把这个角色整个带走」得从四处捞。

### 69.2 现在

`core/persona_package.py`，一个角色目录里现在有：

```
card.json     角色卡镜像（id、名字、prompt、标准、技能绑定、外观…）
avatar.png    头像镜像
head.png      头像特写（有就镜像）
memory/       facts.md / today.md / week.md / daily/ / facts.db …
revisions/    整理、删除前的快照
```

- `sync_persona()` 只补不删：卡片变了重写 `card.json`，头像大小变了才复制。
- 触发点：`_save_persona_edit()`（角色信息一改就同步）、`generate_persona_portrait()`（换头像后同步）、`GET /personas` 每进程一次 `sync_all()` 给存量补包。
- 库根统一取 `_persona_file().parent`，测试注入临时目录也不会写进真实用户目录。
- `GET /personas/{name}/package` 把整个目录打成 zip（`persona_package.export_zip`），下载即「带走一个角色」。

### 69.3 目录名用角色名（可读）

`personas/<sha256(id)>` 改成 `personas/<slug>/`：中文走 `pypinyin` 转拼音（顾临 → `gu-lin`、郑宇希 → `zheng-yu-xi`），英文转小写连字符（`Anima Prime` → `anima-prime`），非字母数字一律折成 `-`，超长截 60 字。

- 映射表 `personas/_index.json`（`{persona_id: 目录名}`），`persona_package.persona_dir(id, base, name=...)` 负责建档 / 改名 / 查表；`_persona_store()` 全部走它，`memory_path()` 自动跟着走。
- 重名不合并：撞了就在后面加 id 的 6 位短哈希（`jiang-qing-2a14cf`），实测 96 个角色里 `江青` 与 `江晴` 撞了。
- 改名字目录跟着搬：`sync_persona(..., name=...)` 发现目标名变了就把整个目录 `_move_into` 过去，`card.json`、`avatar.png`、`memory/`、`revisions/` 一起走，旧空目录删掉。
- 兼容老路径：索引里没记录、但存在 sha256 老目录时先认老目录，等下一次 `sync_persona` 迁移。
- 存量迁移 `scripts/migrate_persona_dirs.py`：跑一遍把 89 个哈希目录全搬成可读名，现在 96 个目录、0 个哈希残留，顾临 7 条记忆原样在 `personas/gu-lin/memory/facts.md`。

### 69.4 验收

- `tests/test_persona_package.py` 七项：同步写 card.json 与 avatar.png、记忆随目录搬家、导出 zip 含 card/avatar/memory、空角色拒绝打包、slug 规则、改名搬目录、重名加短哈希。
- 存量：96 个角色目录全部是 `card.json`，0 个 sha256 目录残留（86 个有头像的补了 `avatar.png`）。
- 真机导出顾临：zip 含 `card.json`、`avatar.png`、`memory/facts.md`、`facts.db`、8 份 `revisions/*.json`；`POST /memory/reveal` 定位到 `personas\gu-lin\memory\facts.md`。
- 96 个目录、0 个哈希残留；`sync_persona` 幂等（连跑三次不会改名，也不会多出目录）。

### 69.5 还没进角色目录的东西

角色目录解决的是「这个人是谁、记得什么」，不是「他在哪些对话里说过话」。仍然在外面的：

- `personas.json`：全局卡片索引（运行时读它，`card.json` 是镜像）。
- `thumbnails/avatars|custom-*.png`：头像原图，角色目录里的 `avatar.png` 是副本；`portrait-history/` 存立绘历史。
- `conversations/<用户>/<会话id>.json`：所有对话记录，按账号分目录，不按角色分。
- `outputs/`、`gallery/`、`checkpoints/`：生成产物与会话检查点，按会话/任务走。
- `party-runs/runs/<run_id>.json`：小组一次运行的完整记录（见 69.7）。

### 69.6 踩坑：目录名会在两个名字之间来回改

第一版 `_claim()` 把自己的目录也算「被占用」：索引里明明写着 `gu-lin`，它却算出 `gu-lin-28198a`，于是每次同步都把整个目录搬一次；下一轮又把 `gu-lin` 当成空闲搬回来。真机表现是 `gu-lin` 只剩 4 个 memory 文件（搬到一半的现场），`card.json`、`revisions/` 落在 `gu-lin-28198a`。

修法：`_claim()` 先看 `index.get(pid) == wanted` 直接返回；冲突只按「别的角色占了没有」判断。`_move_into()` 同名文件按 mtime 取新的那份。补了 `test_sync_is_idempotent`（连跑三次目录名不变、只剩一个目录），并把两个目录按哈希比对后合回 `gu-lin`，四个 memory 文件与残留副本逐字节一致，无数据丢失。

### 69.7 小组对话的数据怎么存

刻意和单角色对话分开，一条小组对话不往任何角色目录里塞东西：

- 成员名单：`ability-library/parties.json`，一条 `{id, name, captain, members[], handoff}`，只存 persona id，不复制角色资料。
- 一次运行：`ability-library/party-runs/runs/<run_id>.json`（run_id 是 32 位十六进制），含 `party_id`、`conversation_id`、`task`、`steps[]`（每步 `owner` / `brief` / `status` / `result` / `artifacts` / `attempts` / `deps`）、`artifacts`、`interjections`、`review`、`summary`。
- 对话本身：`conversations/<账号>/<conversation_id>.json`，多带 `party_id`、`party_name`，消息 `mode: 'party'`；运行记录和会话靠 `conversation_id` 互相指向。
- 记忆：小组成员只**读**自己的 `facts.md`（`recall_persona_memory` 拼进 prompt）来完成这一步；整段群聊不写回任何角色。跑完之后只把「各人自己那步的经验」写回去，见 §70。
- 两条总结通道都排除小组会话：归档/活跃总结由 `_role_summary_conversation()` 判 `party_id` 直接返回 None；每日巡检 `auto_summarize_accounts()` 在挑素材时 `if conversation.get('party_id'): continue`（这条是 2026-12-03 补的——小组会话的 `persona_id` 存的是其中一个成员，漏了这行会把整段组内对话算成那个人的经历）。补了 `test_auto_summary_skips_party_conversations`。
- 角色删掉不影响历史：run 与会话里存的是 id 和当时的文本，不靠 persona 目录反查。

要「把一条小组对话整个打包」，现在得同时拿 run json + 会话 json，这是下一步可以合的（见 §70）。

## 70. 小组经验写回角色记忆

### 70.1 为什么不是「整段群聊入记忆」

小组一轮里每个人只做了一步，整段对话里大部分是别人的活。直接把会话算成某个人的经历（旧做法只按 `persona_id`）会让他「记得」自己没做过的事。要的是：**谁踩的坑谁记**。

### 70.2 规则（`core/party_memory.py`）

- 触发：`run_status` 落到 `done / partial / review_failed` 时 `_queue_lessons()` 只登记 run_id 到 `party-lessons.json`（**不调模型**，收尾不变慢）；真正的提炼在「整理」按钮和每 30 分钟的自动巡检里跑，`party_memory.learn_pending()` 每轮最多处理 2 条，这样重启不丢、也不占小组请求。
- 材料：`build_material(run)` = 任务 + 每步 `{owner, brief, status, result, attempts, rework}` + 评审 issues + summary。
- 提炼：`LESSON_SYSTEM` 只要四类——踩过的坑、被返工的原因、确认过的做法/约定；明确不写任务内容、别人成果、用户偏好、用了什么模型。每人最多 2 条、全体最多 6 条、每条 ≤80 字。
- 落点：`add_role_memory(owner, text, track='work', kind='workflow', ttl_days=365, source='party')`，进这个人自己的 `facts.md`；`memory_auto: false` 的角色跳过。
- 去重：`add_role_memory` 自带的相似覆盖 + 写完整份 `deduplicate_memory_file`。
- 留底：每写一条先 `save_revision(trigger='party')`，和整理、删除共用同一套快照，能整份还原。
- 幂等：`ability-library/party-lessons.json` 记 run_id 与 `learned` 标记，重跑/审批继续不会再学一遍（保留最近 300 条）；运行记录不见了重试三次后跳过。
- 面板：`source: 'party'` 的条目显示「小组经验」标签。

### 70.3 踩坑

- `parse_lessons` 先做括号配平再解析（模型爱套 ```json 围栏），owner 不在 `run['members']` 里、超长、空的整条丢弃，同人同句只留一条。
- `edit_persona_facts()` 收的是 **legacy `memory.json` 路径**，不是 `facts.md`；清理探针写入时传错文件会抛 `JSONDecodeError: Expecting value`。
- 真机探针（拿历史那次「你们好」小队跑）验证过链路通：模型回 2 条、过滤后写入 1 条到 `game:game-director`（沈澜），字段 `track=work / kind=workflow / source=party / ttl_days=365`，快照落在 `personas/shen-lan/revisions/`。这两条是探针产物，已按 `source='party'` 清掉并清空 `party-lessons.json`，没有留在真实记忆里。

### 70.4 验收

`tests/test_party_lessons.py` 七项：只留合法成员、每人 2 条上限与去重、坏 JSON 返回空、只写 `memory_auto` 开着的成员且字段正确、排队后只学一次、按 persona 过滤只学自己那步、未完成/无成员/无结果不排队也不写。另有 `test_party_repeat` / `test_party_dispatch` / `test_party_engine` 全过——说明登记动作没有干扰小组本身的收尾和续跑。

## 71. 文件抽屉补完：就地编辑 + 拖放上传，另加全局唤起

### 71.1 后端两个接口

- `POST /api/packs/workspace/save` `{path, content}` → `workspace_files.write_file(..., owner=username, tool='desk_editor')`：和 Agent 写文件同一套越界检查、UTF-8、2MB 上限，覆盖前 `checkpoints.snapshot()` 留旧版本，可用「撤销」回滚。
- `POST /api/packs/workspace/upload?path=<目录>` multipart `files`：落在当前目录，单文件 64MB、一次最多 20 个，重名覆盖前同样留检查点（tool=`desk_upload`）。

### 71.2 抽屉前端（`static/modules/desk-files.js`）

- 「编辑」按钮 → 用 `GET /workspace/file` 取**原始文本**（不是带行号的预览），换成等宽 textarea；`Ctrl+S` 保存、`Esc` 放弃，保存后自动重载并在底部 toast「已保存 · 旧版本留在检查点里」。
- 拖文件进抽屉：整块虚线提示「松手放进这个目录」，松手走 upload 接口，完成后刷新目录树；`dragleave` 判断 `relatedTarget` 避免子元素抖动。
- 踩坑：不要拿 `/workspace/text` 的带行号文本回写，会把行号写进文件；必须走原始文件接口。
- 静态资源版本号同步升到 `?v=20261203a`，否则浏览器吃旧 JS。

### 71.3 其他两小项

- 自动整理门槛 `MIN_AUTO_ENTRIES` 10 → 5，顾临 7 条现在能被每日巡检自动整理。
- `static/modules/quick-input.js`：`Alt+Space` 聚焦输入框、`Esc` 把焦点还给定格前的元素（Web 里做不了系统级热键，这是页面内最接近的等价物）。
- 角色包导出新增 `conversations/<会话id>.json`（最多 50 条该角色的对话），`export_zip(extra=...)` 负责写进 zip。

### 71.4 验收

- `tests/test_workspace_edit_endpoint.py` 4 项：保存覆盖并返回字节数、空内容与越界 422、上传落到子目录、没文件 422。
- `tests/test_persona_package.py` 加一项「zip 里有 conversations/」。
- 真机：`upload` 用外部临时文件上传成功（覆盖时留检查点）、`save` 把 `second version` 改成 `编辑后的内容` 成功、顾临角色包 53 个条目且含 `conversations/*.json`。测试产生的临时文件已删除。

## 72. 首次引导与整理耗时反馈

### 72.1 引导（`static/modules/onboarding.js` + `css/onboarding.css`）

三步卡片，只在没看过时弹一次（`localStorage['xy_onboarding_v1']`）：

1. 选一个角色——角色各有说话方式、技能和独立记忆文件夹。
2. 说清楚要什么——拖参考图进输入框，`@` 点文件，`/` 看命令。
3. 产物去哪儿了——图片在右侧画布，文件在顶栏「工作区文件」抽屉，可直接编辑/拖放。

- 「跳过」与「开始使用」都会写标记；`Esc` 同样关闭。
- `window.Onboarding.start()` 可强制重看，`reset()` 清标记（设置页要用时直接调）。
- 挂在 `generation-workspace.html`，页面加载 600ms 后弹，避免和各面板初始化抢首屏。

### 72.2 整理耗时（`skill-library.html` 的 `dreamBtn`）

整理是一次同步请求（130–190s），后端没有阶段事件，所以前端做了诚实版进度：按钮每秒刷新「整理中… 12s」，悬停文案按耗时切换阶段提示（<15s 读记忆/字面去重、<90s 模型判同义、之后复核落盘），完成后 toast 带「用时 Xs」。

- 没做成 SSE 流式进度：要改 dream 的五阶段上报和路由，收益不如先把秒数亮出来；以后要真进度就按「每阶段 `emit` 一次」加。
- 「整理」期间按钮禁用，不会重复触发；`finally` 里恢复文案与 title。

### 72.3 手机端补角色选择

`app/mobile.html` 顶栏下加了一行角色下拉（`#personaPick`），`loadPersonas()` 读 `GET /api/packs/personas` 填选项；发送时只有**新会话**才带 `persona_id`（老会话已绑定角色，中途换人会和人设/历史打架，后端 `resolve_persona_id()` 本来就会 409）。拉不到角色列表时保留「默认角色」，不挡对话。

### 72.4 长任务会话（自己的一版，不借 dsh 的宿主依赖）

对标 `dsh-prime-memory 0.29.5` 的 `longTask`，但不照搬它的触发源：它靠宿主的 `todo/write` 事件和官方 `usage`，我们两样都没有，所以三个信号全部自取。

- `core/long_task.py`（新建）：`window_for()` 按模型名认窗口（gpt-5/6 → 922k、claude → 200k、gemini → 1M、qwen → 131k、deepseek/glm/豆包等 → 128k，认不出按 128k 估并标 `estimated_window`）；`input_tokens()` 只认上游 `prompt_tokens/input_tokens` 并扣掉缓存命中，没真实 usage 就不报占比；`percent()` 过 70 warn、85 high；`drift()` 用两次 `todo` 快照的 Jaccard，低于 0.4 判「任务换了一批」，状态变化不算漂移、少于两条不判；`tail_records()` 取最近 6 轮，`due_for_flush()` 判断离上次提炼是否够 6 轮。
- 状态只存会话 JSON 的 `long_task` 字段：`enabled / auto_compress / turns / last_pct / todos / flushed_turn / flushed_at / flushed_written`，不新建目录、不落额外文件。
- `routers/chat.py`：三条流（普通、工具、Codex）在 `finish` 前都会 `yield` 一条 `{"type": "long_task", ...}`；工具流收到 `todo` 事件时顺手 `record_todos()`。开着长任务且满 6 轮时用 `asyncio.create_task(flush_long_task)` 在后台跑 `summarize_persona_memory(..., limit=2)`，只喂最近 6 轮，写完把 `flushed_turn` 回填到会话，不阻塞本轮回复。角色 `memory_auto: false` 时不提炼。
- `routers/canvas_tasks.py`：新增 `POST /api/conversations/{id}/long-task`（`{enabled, auto_compress}`），关掉时强制清 `auto_compress`。
- 前端 `static/modules/chat-long-task.js` + `css/chat-long-task.css`：宿主 `#chatLongTaskHost`（待办卡下面一行）。未开启且占 70%+ → 提示「上下文已占 X%，压缩后较早细节会丢」并给「开长任务」；漂移 → 提示「步骤清单换了一批」；开启后一行「长任务运行中 · 上下文 X%」+ 关闭按钮。`window.ChatLongTask = {apply, switchTo, toggle}`，`chat-controller.js` 接 `event.type === 'long_task'`，切换/加载会话时 `switchTo(conversation)` 读回开关。
- `should_flush()` 是唯一触发口径：未开启 → False；满 6 轮 `due_for_flush()` → True；`auto_compress` 开着且上下文到 `high`（85%）→ True。`long_task_event()` 先算 `advice()` 再 `mark_turn()`，把当轮的 `info` 传给 `should_flush()`，所以「到 high 档」这一轮就会提炼，不用等凑满 6 轮。
- 验收：`tests/test_long_task.py` 9 项（窗口/缓存扣减、漂移忽略状态、无 usage 不报占比、快照滚动、满 6 轮才提炼、`auto_compress` 只在 high 触发、尾巴条数、开关落库、关闭清 auto）；真机 `POST .../long-task` 开关成功且 `auto_compress` 落库、SSE 里能看到 `long_task` 事件（`tokens: 9, pct: 0, estimated_window: true`，freeapi 报的 usage 很小，属上游口径）。
- **还没做**：没有「长任务助手浮动球」，提示只出现在输入框上方；尾巴提炼复用角色记忆链路，`persona_id` 为空的普通对话不会提炼（也就没有存储）；`flush_long_task` 用 `asyncio.create_task`，进程在提炼中退出会丢这一轮（无重试登记）。

### 72.5 dsh-prime-memory 0.29.5 可参考清单（暂缓项，别丢）

仓库公开页已 404（私有），本机装的是 `0.29.5`（`~/.dsh/profiles/tauri/node_modules/dsh-prime-memory`），数据在 `~/.dsh/memory`。下面按「值不值得搬」排序，均已核对真实文件。

值得借、但没排进当前迭代：

1. **`priority` + `usageScenario` 字段**：它的每条记忆是 `memories/<type>/<名字>.memory.md`，YAML 头带 `priority: 85` 和适用场景。可用于「教训不进保底位」和「按条件召回」，比现在的 `scope` 枚举细。
2. **L3 画像 → 团队作业准则**：它有 `persona-work.md`（Operating Thesis / Core Principles / Reusable SOPs / Decision Logic），是把散记忆合成一份可读准则；对应我们的「小组教训每人 2 条」可以升级成一份准则文件。
3. **矛盾冻结三件套**：`conflictFreeze.enabled` 默认关、`maxPending 100` 满了就不收新的（留痕 `resolution=auto`）、`timeoutDays 30` 超时自动了结。正好补我们 P0 的冲突保护参数策略。
4. **决策凭证 receipts**：每次 L1 去重留「候选池输入摘要 + 结论」，且必须在事件前落盘。我们 revision 里有 `before/plan/report`，缺候选池快照。
5. **会话级档位 + 同会话注入去重 + occupancy**：`auto/chat/work/off/只写` 五档、`session-recalled.json` 防重复注入、`occupancy.json` 记 `stockTokens/recallTokens/profileTokens/lastInjectTokens`。我们的「五段预算」缺实际占用统计。
6. **退场/找回/清理三档**：软删（`retired` + `valid_to`）、`records-restore`、物理清理默认 dry-run + 全库快照 + 内容哈希校验。
7. **蒸馏节流**：`extract.minMessages 6` + `idleSeconds 300` 静默落袋 + 分块 + `extractTimeBudgetMs` 墙钟预算；比我们现在「条目数 5 就跑一轮」稳。
8. **按层路由/回退链/空输出判失败**：`llm.layerRoutes`（l1/l2/l3 各一条完整链）、每条路由各享全额超时、空输出算失败。可用于整理与教训提炼的失败兜底（现在单路由失败三次就 skipped）。
9. **md ↔ db 账本**：`mem-md-ledger.json` 记 `dbDigest / fileDigest / fileMtimeMs`，用于手改文件后增量对账。我们的 `facts.md ↔ facts.db` 可照此做。
10. **语义检索三态**：关闭/远程/本地，本地 ONNX 在独立 worker、切换时降级 keyword、维度变化重建向量表。若做 P1 混合检索，按这个设计走，别自研。

不建议搬：19 类 `type` 全量（我们记忆规模只有个位数到 80 条，留「事实/约定/教训/偏好」四类够）、知识图谱、成本看板、bench、TUI 命令面、12 个记忆工具全量。

## 73. 还没做的

- 单轮 130–190s（两次模型调用），面板只给「整理中」toast，没有进度条。
- 自动整理门槛已从 10 条降到 5 条（`MIN_AUTO_ENTRIES`），顾临 7 条会真正触发每日巡检。
- 43668274「角色为AI助手，不具备真实情感与意识」与 02740c87「角色禁止产生真实情感与意识」仍并存：一条是描述、一条是规则，模型判 `distinct`，没强合。

---

## 61. 对话页待办卡 + 输入框 @ 文件 / 斜杠命令

对照 openhanako 的第一批缺口（`docs/openhanako-gap-audit-20261203.md`），这批只动「对话生图」这一套壳。

### 61.1 待办卡：只补前端，不新增存储

`core/agent_runtime.py` 早就在 `todo_write` 执行时推 `{'type': 'todo', 'items': [...]}`，只是对话页从来没监听；画布 AI 有自己的粗版列表（`canvas-agent.js:294`）。

- 新增 `static/modules/chat-todos.js` + `css/chat-todos.css`：`window.ChatTodos = {apply, switchTo, clear, items}`。
- 宿主是 `generation-workspace.html` 里 `#pluginWidgetSlot` 下方的 `#chatTodosHost`，只在 `body.chat-layout` 下显示；空清单自动 `hidden`，不占位。
- 卡片形态：标题「待办 · 1/3」+ 2px 进度条 + 三条状态（✓ 完成 / ● 进行中 / ○ 待做）+ 「清除已完成」；点标题可收起。
- 持久化：按会话 id 存 `localStorage['xy_chat_todos:<conversation_id>']`，刷新和新开页都能还原；`rememberConversation()` 与 `startNewChat()` 里各调一次 `switchTo()` 切上下文。
- 没有做的事：不落数据库、不做多端同步——待办是"这一轮任务的进度条"，跨设备意义不大，等状态卡一起做时再统一。

### 61.2 输入框 `@` 文件 / `/` 命令

- 后端新增 `GET /api/packs/workspace/list?path=.&depth=1`（`routers/ability_packs.py`）：复用 `core/workspace_files.list_dir`，登录态 + 工作目录约束 + 越界 422，返回 `{path, dirs, files}`，各最多 200 条。
- 新增 `static/modules/composer-assist.js` + `css/composer-assist.css`：挂在 `#prompt`（contenteditable）上，按 caret 前的文本识别 `@` / `/`。
  - `@` → 列目录：目录在前、文件在后，点目录下钻（带 `..` 返回），点文件写入
    `/files "<目录>"` + `["<文件名>"]` 两行模板（与 `core/agent_files.parse_file_command` 的三行语法一致），光标留在第三行。
  - `/` → 命令面板：`/files`（切到文件列表）、`/clear`（清空输入）、`/new`（新建对话）。
  - 键盘：↑↓ 选择、Enter/Tab 选中、Esc 关闭；Enter 在选择时被拦下，避免误发送。
- 面板挂在 `document.body` 上并按 `getBoundingClientRect` 做 `position:fixed` 定位——放进 composer 会被 `header{overflow-y:auto}` 裁掉（这批踩到的坑）。
- 过滤状态与命令清单分开存（`state.fileAll` / `state.all`），否则先打 `/` 再打 `@` 会把命令当文件列出来（第二个坑）。

### 61.3 验收

- `tests/test_workspace_list_endpoint.py` 3 项：目录在前且跳过 `node_modules`、可进入子目录、`../` 越界 422。
- `scripts/_ui_check_composer_assist.py` 13 项：待办卡渲染/进度/状态/收起/刷新还原、`/` 面板与 Esc、`@` 列目录、选中文件写出 `/files` 模板、无前端报错。截图 `.cache/ui-check/chat-todos.png`、`composer-slash.png`、`composer-mention.png`。
- 回归：`_ui_check_chat_find.py`、`_ui_check_chat_plugins.py`、`_ui_check_plugin_widgets.py` 全过。

### 61.4 顺带更正

复核文档里「记忆整理只有前端缺」是误判：`skill-library.html` 第 2147–2175 行早就有「整理 / 撤销整理」，打的是 `path + '/dream'`。已从缺口清单移除，清单剩 8 项。

---

## 62. 对话页状态卡 / 活动卡（右栏工作区收尾前半）

接着 §61：待办卡之上再挂两块，数据全部复用现有事件与接口，没有新增后端。

### 62.1 状态卡

- 三个字段：**阶段**（最近一条 `progress` 文案，跑完清空）、**本轮**（工具调用次数 + 计时）、**会话**（请求数 · 累计 token · 费用）。
- 计时在 `begin()` 起 500ms 心跳，`settle()` 在 `finally` 里停表，所以报错和取消也会正确收尾。
- 会话累计读 `GET /api/agent/runs/usage?session=<cid>&limit=1`（`core/agent_usage.py: usage_summary`），费用取 `cost_by_currency`；没有 Key/没有账本时显示 `0 次请求 · 0 tok`，不报错。
- 上一轮的耗时与步数按会话存 `localStorage['xy_chat_run:<cid>']`，切回会话能看见「上一轮 3.4s · 2 次工具」。

### 62.2 活动卡

- 吃 SSE `tool` 事件：`running` 起一条、`completed / failed / denied` 收掉同名最后一条并记耗时；`progress` 只喂状态卡的阶段行，不单独成行（否则与 `tool` 重复）。
- 行形态：状态点（绿完成 / 青进行中 / 红失败 / 黄拒绝）+ 工具名 + 右侧「完成 · 1.2s」；最多留 20 条、显示最近 8 条。
- 按会话存 `localStorage['xy_chat_activity:<cid>']`，刷新与切会话都还原；`begin()` 时清空，所以这块表达的是「这一轮在干什么」。

### 62.3 接线与两个时序坑

- 控制器三处：`begin()` 放在 `readEvents` 之前；`tool`/`progress` 分支各加一行；`settle()` 放在请求的 `finally` 第一行。
- **坑一**：会话 id 是流里 `meta` 才回填的，`rememberConversation()` 会连带 `switchTo(newId)`。`switchTo` 里判 `phase === 'run'` 且 id 变了，就只把活动迁到新 id 并返回，别清掉刚起的计时。
- **坑二**：`startNewChat()` 里必须 `switchTo('')`，否则新对话还挂着上一个会话的活动。

### 62.4 验收

- `scripts/_ui_check_chat_run_cards.py` 15 项：初始隐藏、进行中徽标、阶段文案、2 次工具与计时、活动 2 条与完成/失败着色、两块可收起、结束后徽标与耗时落盘、刷新还原、切新会话隐藏、无前端报错。截图 `.cache/ui-check/chat-run-cards.png`。
- 回归：`_ui_check_chat_find.py`（16）、`_ui_check_composer_assist.py`（13）全过。

---

## 63. 结构化追问表单 `ask_user`（第二批第 2 项）

openhanako 的 `ElicitationForm` 是 MCP elicitation 的多字段表单。islechain 之前只有审批的「准 / 不准」，问参数只能一句句追问。这批补上：模型能弹一张表单，用户填完一次性交回。

### 63.1 后端：挂起一次工具调用

- 新增 `core/agent_ask.py`：`ASK_SPEC`（工具 schema）、`normalize()`（最多 6 个字段；`key` 限 `[A-Za-z0-9_-]{1,32}` 且不重复；`select/multi` 必须给 options）、`open_ask/resolve/close/close_session/wait_ask`，挂起态放在进程内 `_PENDING`。
- 字段类型四种半：`text`、`textarea`、`select`、`multi`（多选）、`confirm`（是 / 否）。
- `core/agent_runtime.run_model()` 新增 `ask=None` 参数；只有传了 `ask` 才注册 `ask_user` 工具（`RiskLevel.READONLY`，`timeout_ms=660_000`），画布 / 子代理等没有回填通道的渠道不暴露。处理器把回调结果包成 `{'answered': True, 'answers': {...}}`，超时则是 `{'answered': False, 'detail': ...}`，让模型改用一句话追问。
- 为什么不用审批：审批回调只回 `granted`，且对话页对需要授权的工具一律跳过；这里要的是「等用户填完再继续」，所以单开一条挂起通道。

### 63.2 后端：SSE 事件与回填接口

- `routers/chat.py` 的 `agent_stream()` 里实现 `ask(payload)`：`open_ask()` → 推 `{"type": "ask_form", "form": {...}}` → `await wait_ask()`（默认 600s）；队列循环里新增 `ask_form` 分支透传给前端。
- `work()` 的 `finally` 里 `close_session(conversation['id'])`：流被取消或结束时把挂起的 Future 撤掉，不留僵尸表。
- 新增 `POST /api/chat/ask/{form_id}`：`{answers: {...}}` → `resolve()`；表单不存在 404、校验不过 422（例如必填为空、选项越界）、已经用过 409。

### 63.3 前端：对话里的表单卡

- 新增 `static/modules/chat-ask-form.js` + `css/chat-ask-form.css`：`window.ChatAskForm = {open, expire, reset, pending}`。
- 卡直接插进 `#chatThread`（和消息同列），左侧青色描边；提交成功后本地冻结成「已提交，AI 会按这里的答案继续」，不再发第二次请求。
- 必填在前端先拦一遍（提示「还需要填写：风格、张数」），后端 `_coerce()` 再校验一遍，前端只负责体验。
- `chat-controller.js` 三处接线：SSE `ask_form` → `open()`；请求 `finally` → `expire()`（本轮已结束的表标「已结束」）；`startNewChat()` → `reset()`。
- **坑**：`.caf-row` 一开始只写 `display:flex; justify-content:flex-start`，在 `align-items:center` 的线程列里被压成 191px 宽。补 `width:100%; min-width:0` 后才和 `.chat-row` 一样铺满（量过：row 1400 / card 560）。

### 63.4 验收

- `tests/test_agent_ask.py` 10 项：字段归一化与非法参数、重复 key、挂起→回填拿到答案、必填缺失挡住且不销毁挂起、超时返回 None 并清注册表、`close_session` 只清本会话、接口 404 / 409 / 422 / 转发。
- `scripts/_ui_check_chat_ask_form.py` 12 项：卡片渲染与四种字段、必填标记、空提交被拦且不发请求、填完后提交带上完整答案、提交后冻结、失效后按钮禁用、无前端报错。截图 `.cache/ui-check/chat-ask-form.png`、`chat-ask-form-done.png`。
- 回归：`_ui_check_composer_assist.py`（13）、`_ui_check_chat_run_cards.py`（15）、`_ui_check_chat_find.py`（16）全过。
- 已知边界：`ask_user` 只在对话生图页（走 `agent_stream`）可用；画布 AI 暂时没有回填 UI，所以那边不暴露该工具。

---

## 64. 插件组件回写动作（第二批第 3 项）

openhanako 的 `WidgetButtons` 让插件卡片上的按钮能反过来驱动宿主（填输入框、发消息）。islechain 之前组件卡只读：能挂界面，点了没反应。

### 64.1 声明面：`contributions.widgets[].actions`

```json
{"slot": "chat.composer", "title": "行数统计",
 "actions": [{"key": "fill", "label": "填提示词", "kind": "prompt", "text": "帮我统计这段文本的行数"}]}
```

- `kind` 四种：`prompt`（追加进对话输入框）、`send`（填入并点发送）、`copy`（复制 text）、`event`（抛 `art-widget-action` 给宿主页面）。
- 约束：每个组件最多 4 个动作、动作名不重复、除 `event` 外必须给 `text`；`text` 上限 600 字。
- **关键**：`node_catalog.definition()` 里把空的 `actions` 与空 `text` 从序列化结果里删掉。不删的话老插件的定义哈希会变，已安装的插件会重新弹权限确认——这类「看起来只是加字段」的改动最容易在这里翻车。

### 64.2 宿主面：组件卡上的动作按钮

- `static/modules/plugin-widget.js`：卡片底部多一行 `.pw-actions`，每个动作一个胶囊按钮；点完就地反馈「已填入 / 已复制 / 已触发 / 已发送」，1.2s 后复原。
- `writeComposer()` 是**追加**而不是覆盖：用户已经打的字不动，写完把光标挪到末尾并派发 `input` 事件，`composer-assist` 的 `@` / `/` 面板能感知到。
- 画布页没有 `#prompt`，`prompt` / `send` 类动作直接 `disabled` 并给 title 说明，避免点了没反应。
- **坑**：`boot()` 会在启动后 12 秒内每 1.2s 重扫插槽，`render()` 原本无条件 `innerHTML=''` 重建——刚点过的按钮状态、以及沙箱 iframe 全被冲掉，测试里表现为「按钮反馈消失」。改成给宿主写 `data-pw-sig`（内容签名），内容没变就跳过重绘；`refresh()` 时再主动清签名。
- 市场页与对话页插件面板的「组件插槽」块里补一行「动作：填提示词（prompt）、…」，让插件作者知道声明被认了。

### 64.3 验收

- `tests/test_plugin_widgets.py` 新增 5 项（共 12 项）：动作透传安装与目录、空动作不落盘、动作名重复被拒、非 event 缺 text 被拒、未知 kind / 超过 4 个被拒。
- `scripts/_ui_check_widget_actions.py` 10 项：三个按钮渲染与文案、填入追加不覆盖、按钮反馈、复制进剪贴板、事件带 `{key, action, text}`、详情面板列出动作、画布页填入类动作禁用、无前端报错。截图 `.cache/ui-check/widget-actions.png`。
- 回归：`_ui_check_plugin_widgets.py`（15）、`_ui_check_chat_plugins.py`（19）全过。

---

## 65. 文件桌面：工作区文件抽屉（第二批第 4 项）+ 右栏文件监听

openhanako 的 `components/desk/*` 是一整套文件桌面（树 + 编辑器 + 拖放）。islechain 这批只做到「能看、能盯」，编辑仍交给 Agent 工具，避免和 `fs_write` 的检查点/权限打架。

### 65.1 后端：两个只读接口的补丁

- `core/workspace_files._describe()` 给文件补 `mtime`（毫秒整数），目录不带。监听靠它比对变化，不加就不必新开 stat 接口。
- 新增 `GET /api/packs/workspace/text?path=&offset=&limit=`：复用 `read_file()`，返回 `{path, total_lines, offset, returned, text}`，`text` 自带「行号 + Tab」格式；越界、二进制、超大文件沿用 core 里的现有拒绝逻辑（422）。原来只有 `/workspace/file`（按后缀直接吐原文件），`.py` / `.json` 之类读不了。

### 65.2 前端：右侧抽屉

- 新增 `static/modules/desk-files.js` + `css/desk-files.css`：顶栏注入「工作区文件」按钮（`#deskFilesBtn`，和插件/用量入口同一套重试挂载），点开右侧 840px 抽屉，分「树 / 查看器」两栏。
- 树：面包屑 + 目录在前、文件在后，文件右侧显示大小；点目录下钻，子目录有「上一层」；当前打开的文件高亮。
- 查看器：`<pre>` 直接渲染带行号正文，头部显示「总行数 · 已显示 N 行」；`加载更多` 每次追加 400 行（后端默认 400、上限 2000）。
- 监听：抽屉开着时每 4 秒拉一次当前目录的 list，比对 `mtime`——别的文件变了就在树里标「刚改过」，**正在看的文件**变了则在正文上方给一条「这个文件刚被改过 / 重新加载」提示，不自动刷新，避免把滚动位置冲掉。
- `Esc` 关闭（`stopPropagation`，别让画布面板那种全局 Esc 抢走）。

### 65.3 踩坑

- 抽屉头部一开始用 `<header class="df-head">`，结果被 `body.chat-layout header { order: 3 !important }` 挪到了抽屉最底部，标题栏跑到屏幕下方。改成 `<div class="df-head">` 就对了——这条规则之前坑过一次，别再给对话页的新容器用 `header` 标签。
- 抽屉里不要直接引用 `#prompt` 之类输入框 id，它是独立浮层；关掉后状态保留（路径、已打开文件），再点入口能接着看。

### 65.4 验收

- `tests/test_workspace_list_endpoint.py` 增到 7 项：文件带 `mtime` 且目录不带、按行读带行号、分页取下一段、二进制与越界 422。
- `scripts/_ui_check_desk_files.py` 14 项：入口按钮、初始隐藏、目录与文件排序、进子目录与「上一层」、打开文件显示带行号正文、分页按钮出现→加载更多追加到 800 行、监听轮询生效、打开文件被改给重载提示、重载后提示收起、Esc 关闭、无前端报错。截图 `.cache/ui-check/desk-files-tree.png`、`desk-files-view.png`。
- 回归：`_ui_check_chat_find.py`（16）、`_ui_check_plugin_market.py`、`_ui_check_nav.py` 全过。
- 已知边界：只读，没有就地编辑与拖放上传；改文件仍走 Agent 的 `fs_write` / `fs_edit`（带检查点）。这批同时把右栏「文件监听」这条小尾巴做掉了。

## 66. 系统级 computer-use（桌面控制）

对齐 openhanako 的 `ComputerUseOverlay.tsx` + `native/HanaComputerUseHelper`：让对话里的 AI 能看**整台电脑**的屏幕、切窗口、移鼠标、点、打字、按组合键，不只局限在受控浏览器里。islechain 这版是纯 Python + ctypes（不引入 `pyautogui` / `uiautomation`），只有 Windows 本机可用。

### 66.1 后端：`core/desktop_control.py`

- 渲染原语：`screenshot()` 用 `PIL.ImageGrab.grab(all_screens=True)` 截**全部显示器**，存到 `ability-library/desktop/<run>/shot-NN.png`，返回相对路径、字节数、虚拟屏范围（多屏时 `x` 会是负数，例如 4480×1440 @ (-1920, 0)）。
- 窗口：`windows()` 走 `EnumWindows` + `GetWindowTextW` / `GetWindowRect`，只有可见、有标题、面积为正的窗口才算，最多 40 条，标出 `active`；`activate()` 支持标题片段或句柄，最小化先 `SW_RESTORE` 再 `SetForegroundWindow`。
- 输入：`click()` 用 `SetCursorPos` + `mouse_event`（左右中键、双击），`type_text()` 用 `SendInput` 的 `KEYEVENTF_UNICODE`（中文、emoji 代理对都行，换行按回车），`press()` 解析 `ctrl+s` 这类组合（字母数字 + enter/tab/esc/方向键/Home/End/PageUp/PageDown/F1–F12 + ctrl/alt/shift/win，最多 4 段），`scroll()` 发 `MOUSEEVENTF_WHEEL`。
- 闸门与配额：`access_level()` 不是 `full` 直接拒（和浏览器工具同一套全局规则）；坐标必须落在虚拟屏范围内；一次输入最多 2000 字；每轮最多 80 次动作、30 张截图；`reset_run()` 在每轮开始时清零，否则上一轮会挤占这一轮额度。
- `resolve_shot()` 与 `GET /api/packs/desktop/file?path=`：只允许 `desktop/` 里的图片，`../` 越界 422。

### 66.2 接入工具循环与对话页

- `run_model(desktop=<run id>)`：只有传了非空值才挂 7 个工具（`desktop_screenshot` / `windows` / `activate` / `click` / `type` / `key` / `scroll`），同时把它们的 key 塞进 `preapproved`——「打开开关」本身就是这次授权，动作不再逐个弹确认，靠警示条 + 每轮配额兜底。画布 AI、子代理不传这个参数，所以压根没有这些工具。
- `routers/chat.py`：`payload.desktop` 且没有角色（`persona_id` 为空）时才武装，run id 用 `会话id-时间戳`；环境不支持时推一条 `progress` 说明原因（非 Windows / 缺 Pillow / 不是完全访问）。
- 前端 `static/modules/desk-control.js` + `css/desk-control.css`：输入按钮行末尾一个胶囊开关（`#deskControlBtn`，`aria-pressed`，开启变琥珀色），输入区上方一条警示条（`#deskControlBar`，「桌面控制已开启 / AI 可以截屏、移动鼠标、点击和输入 / 关掉」）。状态存 `localStorage['xy_desk_control']`，刷新后保留；只有开着时才在请求体里带 `desktop: true`。
- 事件回流：`desktop_shot` / `desktop_state` 走原有 `browse` 通道（`chat-browse-card.js` 增加两个分支），截图用 `/api/packs/desktop/file` 渲染，动作显示成「本机桌面 · click」+ 参数摘要。

### 66.3 踩坑

- 不能用 `keybd_event` 打中文：它只吃虚拟键码，只能 `SendInput` + `KEYEVENTF_UNICODE`，而且要按 UTF-16 码元发（>0xFFFF 的字符拆代理对），否则 emoji 会丢。
- `ImageGrab.grab()` 默认只截主屏；必须 `all_screens=True`，并且坐标用 `SM_XVIRTUALSCREEN` 那四个值，不能假设从 (0,0) 开始。
- 桌面截图存在 `ability-library/desktop/`，和浏览器的 `ability-library/browser/` 分开，所以服务端点也得单独一个，别复用 `browser/file`（它会把前缀拼成 `browser/desktop/...`）。

### 69.4 验收

- `tests/test_desktop_control.py` 11 项：坐标越界/非整数、按钮名、按键白名单与 5 段拒绝、文本空/超长/换行计数、滚动量上下限、每轮动作配额、截图落盘与张数上限、`resolve_shot` 越界与非图片、未知动作、7 个 spec 的 schema 形状。全部用桩，不真的动鼠标键盘。
- `scripts/_ui_check_desk_control.py` 18 项：按钮注入位置、默认关、点开变琥珀色、警示条文案、`body` 类、`localStorage`、刷新保留、拦截 `ChatSession.request` 断言 payload `desktop: true`、条上「关掉」后 payload 不再带该字段、无前端报错。截图 `.cache/ui-check/desk-control-on.png`。
- 本机实测（进程内临时放行，不动全局设置）：截屏 4480×1440 全屏、窗口列表 40 条、`resolve_shot` 命中文件。
- 已知边界：全局规则不是「完全访问」时开关能打开但这一轮会收到「桌面控制没启用」的提示；没有做「操作前逐次确认」，靠每轮 80 次动作 + 30 张截图上限；不支持拖拽与剪贴板读写。

## 67. 多通道会话（先 Telegram）

对齐 openhanako 的 `core/channel-manager.ts` + `components/channels/*`：外部渠道（先 Telegram）的会话在 islechain 里有一条本地副本，能看、能回、能自动回。不和应用里既有的对话存储混在一起——通道会话有自己的 transcript，删通道就一起清掉。

### 67.1 后端：`core/channels.py`

- 台账存 `<用户数据>/channels/channels.json`，一条通道含 `id/kind/name/token/enabled/auto_reply/persona_id/offset/chats/stats/last_error`。**token 永不出接口**：`public()` 只给 `token_hint`（尾 4 位）与 `has_token`，更新时传空表示不改、要清空得带 `clear_token`；启用中但没 token 直接拒。
- Telegram 走 `https://api.telegram.org`：`getMe` 验 token、`getUpdates` 拉更新（支持长轮询）、`sendMessage` 发消息。网络异常与 `ok:false` 都收口成 `ChannelError`，消息文案可直接展示。
- 入站：`poll_once()` 只认 `message` 里的文本（空文本、编辑消息、非文本一律跳过），按 `chat_id` 落 `<root>/<channel>/<chat_id>.json`（每会话最多留 400 条），推进 `offset` 防重复，`stats.received/sent` 计数；`chats` 里记标题与最后活跃时间，超过 200 个会话按最久未动淘汰。
- 自动回复：`auto_reply` 打开且传了 `llm` 回调时，用该会话最近 24 条拼 messages，跑一轮无工具对话再把结果 `sendMessage` 回去；单条失败只写 `last_error`，不打断整轮。
- 后台常驻 `run_poll_loop()`：有启用通道时每 15 秒长轮询一次，没有就 30 秒空转；lifespan 里起任务、退出时 cancel。

### 67.2 接口与页面

- `routers/channels.py`（前缀 `/api/channels`）：`GET ''`、`POST ''`（新建/改）、`DELETE /{id}`、`POST /{id}/probe`、`POST /{id}/poll`、`GET /{id}/chats`、`GET /{id}/chats/{chat_id}`、`POST /{id}/chats/{chat_id}/send`；全部走 `ensure_same_origin_request` + token。
- 自动回复的模型：通道填了 `persona_id` 就用该角色的 `preferred_chat_model`，否则默认 `comfly`；用线程里的 `asyncio.run` 包 `canvas_llm`，因为 `poll_once` 是同步函数、跑在 `to_thread` 里。
- 页面 `static/app/channels.html` + `css/channels.css` + `js/channels.js`：三栏「通道 / 会话 / 正文」。通道卡显示状态点、尾号、收发计数、会话数、错误行，操作为拉取/验 token/编辑/删除；会话列有最后一条预览；正文按 user/assistant 分左右气泡，底部发送框 Enter 发送、Shift+Enter 换行。新增/编辑用 `<dialog>`，token 输入框留空即「不改」。
- 入口 `static/js/channels-entry.js`：对话页顶栏一个气泡图标（和用量入口同款重试挂载），点开新标签页。

### 67.3 踩坑

- 幂等靠 `offset`：`getUpdates` 不传 offset 会重复吐同一批，所以每批都要把 `update_id+1` 写回；测试里桩固定返回同一批，`received` 只反映「本批入库条数」，不会假装去重。
- `chat_id` 可能是负数（群），文件名的过滤不能只留数字，得允许 `-`；`../` 这类传进来要在 `_chat_path` 里直接拒。
- 页面初次加载时若先装了 fetch 桩、后手动点通道，会话列表才会重新拉——否则看到的是装桩前的空列表（UI 脚本里就是这么排的）。

### 67.4 验收

- `tests/test_channels.py` 13 项：建通道脱敏、改通道保留/清空 token、类型与 token 形状校验、缺通道报错、transcript 往返与列表、删通道连目录、发送计数、入站去噪与 offset、自动回复与失败兜底、网络错误与 `ok:false` 映射、启用过滤。
- `scripts/_ui_check_channels.py` 20 项：真接口创建→响应与页面都不含明文 token→卡片显示尾号→编辑弹窗留空提示→会话/正文/发送（桩数据）→删除卡片消失→对话页顶栏入口存在；截图 `.cache/ui-check/channels-list.png`、`channels-thread.png`、`channels-entry.png`。
- 回归：`_ui_check_nav.py`、`_ui_check_desk_control.py` 全过；`pytest test_channels + test_desktop_control + test_agent_ask` 34 项全过。
- 已知边界：只做 Telegram；没有媒体消息（图片/文件）、没有「群里 @ 才算」的过滤；自动回复是无工具的一轮，不建应用内对话记录；后台轮询需要能连 `api.telegram.org`。

## 68. 手机端 / 配对 / 远程通道

对齐 openhanako 的 `MobileApp.tsx` + `components/BridgePanel.tsx`：电脑上出 6 位配对码，手机打开网页填码就拿到设备令牌，之后能挑会话、发消息、看逐字回复。令牌等价于一次登录，所以手机上的所有请求仍走原有鉴权与账号目录，不需要另开一套 API。

### 68.1 后端：`core/devices.py`

- 配对码：内存里存，6 位数字、5 分钟过期、**用一次就作废**；同一账号重新出码会把旧码一起清掉。同一来源 5 分钟内错 5 次就先拦住（6 位码太好猜），另有 10 次/分钟的硬节流。
- 设备令牌：`dev_` + 32 位十六进制，服务端只存 `sha256(salt+token)`，页面上永远看不到原文；`resolve()` 解析时顺手把 `last_seen` 回写（10 分钟节流），吊销即刻返回 `(None, None)`。
- 上限 20 台：新配对时按最久未用淘汰，避免无限长。
- 接入方式只有一处：`main.find_user_by_token()` 末尾加一个 `dev_` 前缀分支，解析成设备所属账号后返回同一个 user dict。其余接口（`account_dirname`、同源校验、对话流、图片、插件）一行不改。

### 68.2 接口与页面

- `routers/devices.py`（前缀 `/api/devices`）：`POST /pair-code`（电脑端，返码 + 局域网地址列表）、`POST /pair`（手机端，**不做同源校验**，靠一次性码 + 限流把关）、`GET ''`、`DELETE /{id}`、`POST /revoke-all`。
- 电脑页 `static/app/pair.html` + `js/pair.js` + `css/pair.css`：大号 6 位码 + 倒计时（最后 1 分钟变琥珀色）、局域网地址可点开、已配对设备列表带「吊销」、可全部吊销。入口是对话页顶栏的手机图标（`js/pair-entry.js`）。
- 手机页 `static/app/mobile.html` + `js/mobile.js` + `css/mobile.css`：没令牌先出配对表单（6 位码 + 设备名）；配对后把令牌写进 `localStorage` 和 cookie `xy_auth_token`（同源校验也就能过），进简版对话：左上角会话抽屉（`GET /api/conversations?limit=20` 选最近的对话）、正文气泡、底部输入框、`POST /api/chat/stream` 逐字读 `delta`。
- 手机端刻意不带工具（`use_tools: false`）：审批卡在手机上没法填，工具轮次会卡死；要工具就在电脑上用。

### 68.3 踩坑

- `chat_id` 那套「设备域名」思路不适用于手机：手机是浏览器，最省事的是把设备令牌写成同站 cookie，这样 `/api/packs/*` 这些强制同源的接口也能直接用，不必逐个加 `?token=`。
- `parse` SSE 时不能按行读一次就丢：一个 chunk 可能拆在两条消息中间，必须按 `\n\n` 缓冲切分，剩下的留着等下一块（移动网络下尤其明显）。
- 局域网能不能连不是我们这层决定的：`core/lan_sharing.guard` 在共享未开启时对非本机请求直接 403，配对页给出的地址只有在那边放行后才打得开。

### 68.4 验收

- `tests/test_devices.py` 11 项：配对码形状与旧码作废、配对 + 解析、只存哈希、码一次性、错码上限与五分钟拦截、过期码、假令牌、列表不含哈希、吊销与重复吊销、全部吊销、20 台上限淘汰、默认设备名、`find_user_by_token` 接设备令牌。
- `scripts/_ui_check_mobile.py` 26 项：真接口配对 → 码一次性 422 → 设备令牌读会话 200、假令牌 401；电脑页显示 6 位码/倒计时/局域网地址/设备列表、页面上的码真能配对、重新生成会换码；手机端先见配对页、错码提示、配对成功进对话、顶栏设备名、令牌进 cookie；会话抽屉、正文、发送（SSE 桩）逐字落地；吊销后令牌立刻 401；对话页顶栏入口存在。截图 `.cache/ui-check/pair-code.png`、`mobile-pair.png`、`mobile-chat.png`。
- 回归：`test_devices + test_channels + test_desktop_control` 35 项、`_ui_check_channels.py`、`_ui_check_nav.py` 全过。
- 已知边界：手机端是简版对话（纯文字、无工具、无生图卡片）；没有二维码扫码，只能手输 6 位码；多用户环境下设备令牌绑定到配对时的账号。

## 69. 对话页界面收口（输入区 dock + 顶栏收纳）

用户反馈「按键位置混乱、卡片重复叠加、挡住其他按键、和按键错位」。先用脚本量了一遍，问题不是观感，是几何：

- 状态卡 + 活动卡 + 待办 + 插件面板合计 **396px**，输入框 146px，顶栏 50px，一起把输入框顶到 `y=942`（视口 950）——**几乎整块在屏幕外**；
- 外层 `header` 是 `max-height:46vh; overflow:auto`，卡片内容 591px 塞进 437px，只能滚动找，越滚越乱；
- 顶栏平铺 **20 个控件**、输入区 7–12 个按钮，窄屏挤成一排互相压；
- 卡片宽度各不同（追问卡 560 / 插件卡 760 / 状态卡满宽），左边缘也对不齐，观感就是「错位」。

参考 ChatGPT / Claude：输入框永远贴底且只有一个，能力收进 `+` 菜单，过程信息在消息流里一行折叠。

### 69.1 输入区 dock

- `generation-workspace.html` 把 `#pluginWidgetSlot` / `#chatRunCardsHost` / `#chatTodosHost` / `#generationComposer` 收进 `#composerDock`，前三者再包一层 `#composerDockStack`。
- `css/chat-dock.css`：`header:has(#composerDock)` 取消 `max-height`/`overflow` 与收缩；卡片区 `max-height:min(30vh,280px)` 自己滚；输入框 `flex:0 0 auto`，永远在最底下。三套卡片统一 `width:100%` + 圆角；插件槽的多列 flex 在 dock 里改单列铺满；追问卡 `align-self:stretch`、`width:min(720px,100%)`。
- `chat-run-cards.js` / `chat-todos.js`：默认折叠（`openStatus/openActivity/open` 改 false），常态从 396px 降到约 **120px**，点标题才展开明细。

### 69.2 顶栏「更多」

- `js/chat-topbar-more.js`：把 通知 / 计划任务 / 用量账本 / 通道会话 / 手机配对 / 上下文 / 撤销 / 插件市场 搬进 `#chatTopbarMorePanel`（挂在 `#chatTopbar` 内，既有的 `#chatTopbar #xxxBtn` 选择器仍命中），外面只留 生成图 + 更多。
- 行内保留原按钮（事件、角标都在），补中文标签与行尾计数；`MutationObserver` 兜住后挂载的入口，`Esc`/外部点击/losing focus 收起。
- 数字角标（撤销 9 处）搬到行尾，图标里不再挤成一点。
- `css/chat-topbar-more.css`：248px、毛玻璃、最多 64vh 内滚；窄屏 86vw。

### 69.3 验收

- `scripts/_ui_check_dock_layout.py`：1440/1180/1024/820 四个宽度各 13 项 —— 输入框完整在视口内、卡片区可滚且 ≤32vh、卡片零重叠且同宽、顶栏常驻 ≤8 个、更多面板 8 项且在视口内、可开可收、追问卡不超宽、无前端报错。全部通过。
- 回归：`_ui_check_desk_control` `_ui_check_chat_find` `_ui_check_chat_plugins` `_ui_check_plugin_widgets` `_ui_check_plugin_market` `_ui_check_chat_run_cards` `_ui_check_chat_ask_form` `_ui_check_composer_assist` `_ui_check_nav` `_ui_check_desk_files` `_ui_check_subagent` `_ui_check_widget_actions` `_ui_check_channels` `_ui_check_mobile` 全绿。
- 顺手修掉两处历史遗留：验收脚本都补了 `xy_onboarding_v1`（一次性引导遮罩会拦点击）；`@` 面板改成等条目出现而不是死等 900ms（工作区目录读取慢时会误判空）。
- 截图：`.cache/ui-check/dock-wide.png`、`dock-mid.png`、`dock-narrow.png`、`dock-small.png`。

### 69.4 还没做的

- 状态卡与活动卡仍是两行（未合并成一条），但已从常驻大卡变成一行标题；
- 输入区按钮（提示词、参考图、角色、桌面控制、参数、模型、发送）尚未按 Claude 那样收进 `+`，窄屏 1024 下会露出 12 个；
- 画布模式的输入区未同步这套 dock。

## 70. 对话页界面收口（二）：输入区 `+` 菜单、单卡状态、⌘K 命令面板

§69 收完之后还剩三处：输入区仍平铺 7–12 个按钮、状态卡与活动卡各占一行、低频入口（通知/计划任务/用量/通道/配对/撤销/插件市场）只剩顶栏「更多」一个出口。参考 Claude 的 `+` 菜单分组、ChatGPT 的「Thinking / steps」一行折叠、Raycast 的命令面板，这一节把三件事一起做完。

### 70.1 输入区 `+`（`js/chat-composer-more.js` + `css/chat-composer-more.css`）

- 在 `#generationComposer .prompt-row` 首位 `prepend` `#composerMoreBtn`（`+` 图标，`aria-haspopup`/`aria-expanded`），把 提示词库（`#promptPickerBtn`）/ 添加参考图（`#refImageBtn`）/ 桌面控制（`#deskControlBtn`）搬进 `#composerMorePanel`。行内只剩「单人/多人 + 参数 + 模型 + 发送」四个，1024 宽下实测 3 个可见按钮。
- 面板挂 `document.body` + `position:fixed`、往上开（`bottom = innerHeight - rect.top`，左右夹在 12px 与 `innerWidth-300` 之间）；`#prompt` 所在 `header` 有 `overflow:auto`，面板放进去会被裁。
- 行结构 `.ccm-row[data-ccm-for=<原id>]`：原按钮（加 `ccm-icon`，内部文案用 `.ccm-text-hidden{font-size:0}` + `.ccm-row>.ccm-icon :is(.btn-text,#refImageBtnText,.sp-ai-name){display:none}` 视觉隐藏，id / 事件 / `aria-pressed` 全部不动）+ `.ccm-label` 文案 + `.ccm-hint` 一句说明 + 开态 `.ccm-state`。
- 点击：命中 `button` 就交给按钮自己，否则 `node.click()` 再收起；`Esc`、外部点击收起；`deskControlBtn` 是异步注入的，用 `setInterval(sweep, 1500)` 兜住。暴露 `window.ComposerMore = { refresh, close }`。

### 70.2 状态 + 活动合成一张卡（`modules/chat-run-cards.js`）

- `mount()` 从两张 `section` 改成一个 `[data-crc-status]`：折叠头 = `状态` + `[data-crc-phase]` + `[data-crc-act-count]`（`N 步` 青色胶囊 `.crc-steps`）+ `[data-crc-summary]`（耗时）+ chevron；body = 阶段 / 本轮 / 会话三行 + `[data-crc-activity]`（`最近动作` + `[data-crc-act-total]` + `[data-crc-act-list]`）。
- 整卡一个折叠开关（`[data-crc-status-toggle]`），`[data-crc-act-toggle]` 与 `state.openActivity` 的渲染分支删掉；`localStorage` 键仍是 `xy_chat_activity:<cid>` / `xy_chat_run:<cid>`，数据层不动。
- 效果：常驻高度仍是「一行状态 + 一行待办」，但展开时不再有两张卡对不齐的问题，`状态 已完成 2 步 18.4s` 一行读完。

### 70.3 `⌘K` 命令面板（`js/chat-command-palette.js` + `css/chat-command-palette.css`）

- `Ctrl/Cmd+K` 开关 `#chatPalette`（遮罩 `#chatPalette` + `#chatPaletteInput` + `#chatPaletteList` + `.cp-foot`）；`Esc` 关、`↑↓` 移动、`Enter` 执行、点条目执行、点遮罩关。
- 19 条命令：新建对话 / 对话历史 / 在对话中查找 / 工作区文件 / 生成图 / 通知 / 计划任务 / 用量账本 / 通道会话 / 手机配对 / 撤销 AI 的文件改动 / 插件市场 / 提示词库 / 添加参考图 / 桌面控制（开关）/ 清空输入框 / `/files` / `/clear` / `/new`。执行方式统一是 `click('#id')`（查找用 `[data-chat-find]` 属性选择器）或往 `#prompt` 插文本，所以不新增任何后端接口。
- `score()` 支持子串 + 跳字（`tjsc` → 提示词），按分数排序、首项 `.is-on`；`window.ChatPalette.commands()` 可读全表。

### 70.4 验收

- 新脚本 `scripts/_ui_check_ui_consolidation.py`：1440 / 1024 两轮各 16 项 —— `+` 在按钮行首位、三个按钮确实在菜单里、行内按钮 ≤6、菜单三行且在视口内、点行触发原按钮（`deskControlBtn` 的 `aria-pressed` 翻转）、触发后收起、状态只剩一张卡、折叠头含「状态 + 步数」、默认不展开、展开能看到动作列表、合并后输入框仍完整可见、`⌘K` 开关、搜索「用量」命中、回车执行、Esc 收起、无 pageerror。全部通过。
- 回归（全绿）：`_ui_check_dock_layout`、`_ui_check_chat_run_cards`、`_ui_check_composer_assist`、`_ui_check_desk_control`、`_ui_check_chat_plugins`、`_ui_check_chat_find`、`_ui_check_nav`、`_ui_check_channels`、`_ui_check_mobile`。`_ui_check_desk_control.py` 的「按钮在输入按钮行里」已改成「按钮已收进 `+` 菜单」，并补了「菜单行也能开/关」两项。
- 截图：`.cache/ui-check/composer-more-wide.png`、`composer-more-narrow.png`、`palette-wide.png`、`palette-open.png`。
- 已知边界：`+` 菜单里没有「角色 / 参数 / 模型」（这几个高频，留在行内）；命令面板只有前端动作，没有参数补全与最近使用排序；画布模式与手机端尚未同步这套 `+` / `⌘K`。

## 71. 附件升级：从「只收图片」到「图片 + 文档 + 文本」

§70 之后「添加参考图」只剩图片，而模型侧真正能读的只有 PNG/JPEG/WebP/GIF 四种；BMP/SVG/AVIF/HEIC/TIFF 会被上游拒或当空图。这一节把入口升级成「添加文件」，格式归一全部在后端做。

### 71.1 后端：`core/attachments.py` + `POST /api/chat/attachments`

- 入参 `files`（最多 10 个，单文件 ≤25MB），出参 `items[]`，每个条目自带 `kind`：
  - `image`：Pillow 解码（HEIC 走 `pillow-heif` 注册 opener）→ EXIF 摆正 → 长边压到 **1568** → 有 alpha 存 PNG、否则 JPEG(q88)，回 `data_url` + 原始宽高；
  - `document`：按扩展名分流 —— PDF（`pypdf`，按页拼，扫描件明确提示「需要 OCR」）、docx（段落 + 表格）、xlsx/xlsm（`openpyxl` read_only，每表前 400 行）、xls（pandas）、pptx（`python-pptx`，逐页取文本框与表格）、csv/tsv/md/txt/json/yaml/html/日志/各类源码（解码 utf-8→gb18030→utf-16，HTML 用 bs4 去标签）；
  - `error`：旧版 `.doc/.ppt`、SVG/PSD、超限、未知二进制都在这里给一句人话，**不影响同批其它文件**。
- 正文上限 200,000 字，超出截断并写进 `meta`；返回值不含二进制，前端只存文本。

### 71.2 对话链路：`documents` 字段

- `ChatRequest.documents: List[ChatDocument]{name,text,meta}`；`/api/chat` 与 `/api/chat/stream` 都把它写进该条用户消息（`documents`），历史回放也读得到。
- `main.upstream_message_from_record` 把附件摊成多个 `text` part，排在正文之后、图片之前；**限流**：单篇 12000 字、整轮 24000 字，超出写「已省略 N 字」，避免几十页 PDF 把上下文吃干。
- 前端 `js/chat-attachments.js` + `css/chat-attachments.css`：
  - `#chatAttachInput`（accept = `image/*` + PDF/Office/文本/代码白名单），接管 `#refImageBtn`（文案改「添加文件」），`+` 菜单行说明同步改成「图片 / PDF / Word / Excel / PPT / 文本」；
  - 图片回包转成 `File` 交给 `RefImageManager.addFiles()`，出图与识图链路一行不改；
  - 文档存进 `docs[]`，在输入框上方渲染 `.chat-doc` chip（文件名 + 页数/字数 + ✕），发送时 `ChatAttachments.collect()` → `payload.documents`，发完随 `resetChatInput()` 一起清空；
  - 用户气泡用 `renderInto()` 补一行 `.chat-docs`，历史回放同样渲染。

### 71.3 踩坑

- **不要先清 `input.value` 再读文件**：Chromium 会把 File 的底层 blob 置空，表现是 fetch 永远不返回、界面卡在「解析中」。正确顺序是先把内容读成 `arrayBuffer()` 再构造新 `File`，最后清 value。
- Playwright 的 `page.fill()` 对 contenteditable 是整体重写，会把已插入的图片 chip 一起抹掉（MutationObserver 回收 → 参考图被清空）。验收脚本要改成先 `keyboard.type()` 再塞文件。
- 页面刚打开时画廊扫描（`/api/gallery/scan-new`）会占住单进程事件循环十几秒，此时上传会排队；验收脚本必须先等页面稳定再传。

### 71.4 验收

- `tests/test_attachments.py` 17 项：类型判定、图片缩放与透明通道、docx 表格、xlsx 工作表、pptx 页、md/csv、旧版 Office 与 SVG 拒绝、未知二进制拒绝、未知文本回退、超限、长文截断、上游 part 拼装与限流。
- `scripts/_ui_check_chat_attachments.py`（接口 + 端到端）15 项：6 个文件混合上传、四类抽取结果、图片转 data URL 且长边保持、旧 doc 报错、带 `documents` 发一轮后会话里存住正文、上游 part 形状。
- `scripts/_ui_check_chat_attachments_ui.py`（浏览器）15 项：模块加载、accept 覆盖、`+` 菜单改名、docx/md 入库、chip 数量、图片进参考图链路、请求带 `documents` 与 `reference_images`、发送后清空、气泡附件列表、✕ 移除、无报错。
- 回归：`_ui_check_ui_consolidation`、`_ui_check_dock_layout`、`_ui_check_composer_assist`、`_ui_check_desk_control`、`_ui_check_chat_run_cards` 全绿。
- 已知边界：画布页与手机端未接；HEIC 依赖 `pillow-heif`；扫描件 PDF 不出 OCR；附件正文只进当前轮（历史里也存，但按预算截断）。

## 72. 本轮改动卡片：改了哪些文件 + 撤销 + 查看变更

Cursor / Claude 那种「已编辑 xxx.md +10 -5 ← 撤销 ↳ 查看变更」贴在回答下面。底座（`core/checkpoints.py` 的快照 + `POST /api/packs/workspace/undo`）原本就有，缺的是**按轮归属**、**行级 diff** 和**卡片**。

### 72.1 按轮归属：一轮 = 一段运行

- 原来按「15 分钟窗口」聚合运行段，卡片挂不到具体那一条回答上。现在 `checkpoints` 加了一个 `ContextVar` 轮次绑定：
  - `new_turn_id()` 生成 `turn-20261203-170102-abc12e`（能当目录名）；
  - `bind_turn()/unbind_turn()` 在 `routers/chat.py` 的 `agent_stream()` 开头绑、`work()` 的 `finally` 里解；
  - `snapshot()` 没显式传 `run_id` 时回落到这个值 —— **`fs_write` / `fs_edit` 一行不用改**；`asyncio.to_thread` 会复制 context，工具里跑的线程也拿得到。
  - `current_run()` 遇到不存在的 `run_id` 就直接用该 id 建段，不再另生成一个。
- 效果：一段 run = 一轮回答，撤销和 diff 都按轮算，不会把前后两轮混一起。

### 72.2 行级 diff：`core/checkpoints.py`

- `diff_text(before, after)` → `{added, removed, hunks[], binary, truncated}`，hunks 是 `@@` 头 + `[{kind, text}]`，上限 6000 行（超了只回统计）。
- `turn(owner, run_id)` → 这一轮的文件清单：**同一文件改多次合成一条**，行数拿「第一次改动前的快照」比「当前内容」，`steps` 是撤销要回退的步数；二进制/读不出标 `binary`，已撤销标 `undone`。
- `detail()` 补上 `added/removed/hunks`，老接口形状不破。
- 新接口 `GET /api/packs/workspace/turn?run_id=`（`routers/ability_packs.py`）；`/workspace/undo` 补传 `owner`，跨账号不再扫全库。

### 72.3 对话流与前端

- `agent_stream()` 循环结束后 `checkpoints.turn(owner=user_id, run_id=turn_id)`，有改动就推 `{"type":"file_edits","run_id","items"}`，同时写进 `assistant_message['file_edits']` —— **历史回放不靠重新查库，消息自带**。
- `js/chat-file-edits.js` + `css/chat-file-edits.css`，`ChatFileEdits.attach(row, data)` 把卡片插进 `.chat-stack`、`.chat-asst-foot` 之前：
  - 单文件：「已编辑 文件名」+ `+N -M` + 撤销 / 查看变更，形态对齐参考截图；多文件多行，顶部多一条「这一轮改了 N 个文件 / 全部撤销」；
  - 查看变更就地展开 unified diff（绿增红删，`@@` 头 + 等宽字体，最高 360px 可滚）；
  - 撤销走真实 `POST /api/packs/workspace/undo`（带 `path`、`steps`、`run_id`），成功后行置灰、按钮禁用、写「已撤销」；
  - 卡片渲染后会 `GET /workspace/turn` 拉一次最新状态，别处撤销过也能对上；快照被 7 天清理后静默沿用消息里那份。
- 挂载点：`chat-controller.js` 的流式循环处理 `file_edits`，`renderSavedMessages` 处理 `msg.file_edits`。

### 72.4 验收

- `tests/test_file_edits.py` 9 项：按绑定分组、多次编辑合并且行数按第一次快照算、hunk 带行、撤销后 undone 且文件还原、未知 run 空、二进制不出 hunk、detail 带 diff、跨轮隔离、**create_task 后绑定仍生效**（对话流就是这么跑的）。
- `scripts/_ui_check_file_edits_stream.py` 9 项：把 `agent_runtime.run_model` 换成直接写文件，验证流里真推 `file_edits`、`steps=2`、`+3 -0`、`done` 消息里存了 `file_edits`、文件真的落盘；跑完清理文件/快照段/会话。
- `scripts/_ui_check_file_edits.py` 26 项（浏览器）：接口数据 + 渲染、+N 显示、按钮齐全、多文件全部撤销、几何（卡片 520 宽不超列、行高 60、在时间戳上方、增行绿色）、展开 diff、单个撤销（文件还原且不连带别的文件）、全部撤销（新建文件被删）、接口状态同步、无 JS 报错。
- 回归：`_ui_check_dock_layout`、`_ui_check_chat_run_cards`、`_ui_check_ui_consolidation`、`_ui_check_chat_attachments_ui` 全绿。
- 已知边界：同一文件超 2MB 不备份（卡片标「跳过」）；diff 超 6000 行只给统计；卡片只挂对话页，画布页仍是顶栏那个撤销面板。

## 73. 上下文预算与压缩：历史不再每轮重发全文

原来对话页的上下文是「假的」：`history = messages[-MAX_HISTORY_MESSAGES:]` 硬截最近 30 条；`older` 只有角色会话才填，普通对话**永不压缩**；而且 `upstream_message_from_record` 对每条历史 user 消息都重新展开附件正文（每条 ≤24000 字）和图片 data URL —— 几轮带 PDF 就几十万字。这一轮按 openhanako 那套闭环补齐。

### 73.1 token 估算与预算：`core/context_window.py`

- `estimate_text_tokens`：中文 1 字 1 token、其余 4 字符 1 token（保守取高）；`estimate_message_tokens` 把图片算 850 token，附件按正文计。
- `model_window`：gemini 1M / claude 200k / gpt-4o 128k / qwen 131072 / 默认 128k；`budgets()` 扣掉 `OUTPUT_RESERVE=8000` 得可用窗口，`COMPACT_AT=0.85` 是自动压缩线。
- `plan_history(messages, model, pair_aligned)`：按预算从新往旧塞，返回 `recent` / `older` / `dropped`；`pair_aligned=True`（角色会话）时 user/assistant 成对保留，不把半轮塞进去；当轮那条消息永远留在 `recent`。
- `needs_compaction`、`digest_messages`、`build_summary_material`（每条取前 350 字）、`context_stats` 供压缩与统计使用。

### 73.2 历史「消脂」：`main.upstream_message_from_record`

- 新增 `full_docs` / `keep_media` 两个开关，默认关：历史附件变「【历史附件 · 名字（meta）· 共 N 字】+ 前 200 字」，历史图片变一句「本轮附了 N 张图，历史上下文里不再重复发送图片内容」。
- `routers/chat.py` 里逐条判断 `item['id'] == user_message['id']`（当轮那条）才传 `full_docs=True, keep_media=True` —— 当轮看全文，历史只看摘要。

### 73.3 压缩通用化：`routers/chat.py`

- `plan = context_window.plan_history(...)` 取代 `messages[-30:]`，`history/older` 都来自预算切分。
- `prepare_history` 的压缩门槛改成 `needs_compaction(compressible, tokens=estimate_messages_tokens(...))`，不再只在 persona 分支；批大小 `BATCH_MESSAGES=32`、摘要 `SUMMARY_CHARS=1800`，并写 `at` 时间戳。
- `finish()` 里非角色会话不再 `pop('history_summary')`，手动压缩结果能留住（角色会话仍 pop，走自己的记忆链）。

### 73.4 接口与前端

- `GET /api/conversations/{cid}/context?model=&system_chars=` → `{tokens, window, usable, percent, messages, turns, compact_at, keep_recent, summary, model}`；`system_chars` 按 0.75 token/字折进去。
- `POST /api/conversations/{cid}/context/compact` `{provider, model, ms_model, keep_ratio}` → `{ok, compacted, kept, summary, context}`。手动压缩按消息数比例 `kept = max(2, min(40, len*keep_ratio))`（默认 0.25），再用 token 上限反复收窄；`len(older) < 4` 回 422「至少要有两轮旧对话才能压缩」，模型失败回 502。
- `js/chat-context-chip.js` 整文件重写：环形按真实 `percent` 画弧（`RING` 旋转 -90°、`ARC=56.5`），菜单里给 `53.8k / 128k tokens`、轮次与条数、已压缩条数与摘要字数、进度条（`ok/warm/hot` 三档配色，85% 以上标红）、「立即压缩」「查看摘要」；压缩中 `is-busy` 转圈。监听 `xy:chat-done`、`visibilitychange` 和线程 DOM 变化（去抖 1200ms）自动刷新。
- `chat-controller.js` 请求前把 `systemPrompt.length` 写进 `window.chatContextSystemChars`，SSE 结束派发 `xy:chat-done`。
- ⌘K 命令面板新增「压缩上下文」「上下文占用」两条命令。

### 73.5 验收

- `tests/test_context_window.py` 17 项：估算、窗口表、预算、成对切分、当轮必留、压缩门槛、历史消脂、context/compact 接口（含 404/422/502）。
- `tests/test_attachments.py` 两条老断言改为按 `full_docs=True/keep_media=True` 验当轮，新增「历史用摘要且不带图片」。
- `scripts/_ui_check_context_ring.py` 23 项（浏览器，接口打桩）：环显示 42%、弧长按比例、悬停提示带 token、菜单各字段、进度条位置、摘要弹层开关、压缩请求真发出、压缩后刷新到 8%、91% 变 `is-hot`、命令面板回车真的触发压缩、无 JS 报错。
- 回归：`_ui_check_dock_layout`、`_ui_check_chat_run_cards`、`_ui_check_ui_consolidation`、`_ui_check_chat_attachments_ui`、`_ui_check_file_edits`、`_ui_check_file_edits_stream` 全绿。

### 73.6 面板改版：对齐 billion-context 的 `/acp`

对照开源项目 billion-context（`ranxianglei/billion-context`）的上下文面板，把「一个百分比」升级成一张能对上账的卡：

- **两个口径分开**：环和面板顶部是「已发 53.8k / 128k」，下面一行是「会话累计 96k · 14 轮 · 28 条（含已压原文）」——前者是这次真正发给模型的东西，后者只增不减，用来解释「为什么压缩后百分比掉了、会话却还是那么大」。
- **构成条形图**：系统提示 / 摘要 / 附件与图片 / 对话文本四摞，各带 token 与占比（`core/context_window.breakdown`，图片按 850 token、附件按正文估）。这是 `acp_status` 的 TOKEN BREAKDOWN 那块的等价物。
- **下次压缩还差多少**：`nudge` 字段给出阈值与剩余量，没到线显示「还差 48.2k」，到线显示「下一轮会压缩」——对应它的 growth-gate 提示。
- **摘要块账本**：`history_summary` 从一条字符串扩成 `blocks[]`，每块记 `{id, start, end, tokens, chars, topic, snapshot, digest}`；面板逐条列 `[b2] 12k → 1180 字 话题`，最近一块给「展开」，其余标「已折叠」。压缩（自动/手动）都会 `append_block`，块里存折完那一步的摘要快照。
- **展开**：`POST /api/conversations/{cid}/context/decompress {block_id}`，只允许展开最近一块（`422` 其它块 / 老版本单摘要），`drop_last_block` 把摘要退回上一块快照，`count` 跟着回退，下一轮这些原文重新进上下文。
- **输入区细状态**：`#composerDock` 里多一条 `上下文 42% · 53.8k / 128k`（带状态点，70% 转黄、85% 转红），点它直接开同一张卡——对标它放在客户端 footer 的那行 9% (93k/1.0M)。
- 老会话只有单条 `summary` 时，`summary_blocks` 会补一个 `legacy` 块，面板照常显示，只是不能展开。
