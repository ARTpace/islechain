# IsleChain Agent 能力对齐开发方案

> 对标对象：HanaAgent（`H:\AI-Tools\openhanako`，Apache-2.0）
> 目标：让 IsleChain 的 Agent 具备「能读写文件、能跑受限命令、记得住、敢主动、可扩展」的完整形态，同时保住现有创作产能优势。
> 版本：v1.3（附实施进度）　日期：2026-12-02　状态：开发中

---

## 0. 结论摘要

**不做复刻，做补齐。** 逐文件比对后，IsleChain 的 Agent 底座完成度约 65%，缺的不是"Agent 引擎"，而是引擎外面的几件事：

| 缺口 | 现状 | 补齐成本 |
|---|---|---|
| 上下文压缩 | 无，靠 512 KiB 硬上限报错 | 1.5–2 人周 |
| 记忆系统（编译式、可检索） | 只有 `memory.json` + 每日 LLM 提炼 | 3.5–4 人周（详见 `docs/memory-alignment-spec.md`） |
| 工具通用化（文件/联网） | 文件能力存在但锁在小队域，联网无 | 1.5–2 人周 |
| 执行沙盒 | 只有审批，无路径/进程隔离 | 2–3 人周 |
| 扩展面（插件 UI/路由） | 只有画布节点插件 | 3–4 人周 |

**已经领先或打平的部分不要重写**：多轮工具循环、审批链、运行账本、多 Agent 小队、技能装备与渐进披露、角色卡。这些 HanaAgent 有，你也有，部分实现更细（`persona_runtime.py` 的完成清单防虚报、`agent_contracts.py` 的四级风险与幂等契约）。

**总工期：12.5–17 人周**（含 1 人周安全审计）。单人全职约 3 个月；两人并行 7–9 周。

---

## 0.1 按现有代码最快交付

首个可用版本走现有对话和小队入口。先让用户选定目录，直接对当前目录发起任务，完成列目录、读取文本、整理结果和写回。下表定义实际开工顺序，后文 P0–P5 保留完整能力的设计和验收，阶段编号用于定位需求。

| 顺序 | 功能 | 源码和接入位置 | 最小验收 |
|---|---|---|---|
| 1 | 文件任务 | 直接复用 `core/party_files.py` 的目录校验、扫描和移动。参考 openhanako `lib/tools/file-tool.ts` 的工具契约，用 Python 补限量文本读取和指定目录写回，注册到现有 `ToolGateway`，沿用 `core/canvas_agent.py` 和 `routers/party_chat.py` 的真实入口。P0 只提取这批工具接入所需的分派逻辑。 | 用户选目录后一次发任务即可读文件和写结果。越界访问被拒绝，写操作沿用审批，恢复后已完成的操作不会重放。 |
| 2 | 长任务与角色记忆 | 参考 openhanako `core/session-compactor.ts` 的消息边界和相关测试。先在 `run_model` 请求前实现旧轮次摘要，保持调用和结果成组，再复用 `ability_packs` 的关键词召回、已有 pinned 字段、编辑与摘要入口，补按时间编译、模型主动查询和注入预算。缓存前缀优化随实际 provider 收益排期。 | 长任务能压缩后继续运行。审批暂停前后的工具调用对应正确，固定记忆重启后可查，注入遵守预算。 |
| 3 | 多角色持续协作 | 复用 `core/party_engine.py` 的派工、依赖和验收。参考 openhanako `lib/tools/subagent-tool.ts` 的续聊契约，先给已派工成员保存子会话标识、允许在当前任务里直接追问，权限取父任务和成员权限的交集。 | 队长追问已有成员时能引用前次结果，重启后可继续，且无法扩大成员权限。 |
| 4 | 联网工具与工具目录 | 优先通过现有 MCP 网关复用已配置的搜索和网页读取。参考 openhanako `lib/tools/web-fetch.ts`、`core/tool-catalog.ts`，按角色和任务筛选 schema；交互浏览器按实际任务需要接入。 | 角色能搜索、读取公开网页，结果作为数据进入上下文；未授权和未启用工具不会出现在可调用目录中。 |
| 5 | Windows 执行隔离和受限任务 | 开工时就评估 openhanako `lib/sandbox/index.ts`、`lib/sandbox/win32-sandbox-helper.ts` 与 `scripts/smoke-windows-sandbox-helper.mjs`。优先验证固定版本 helper 能否独立构建、打包并由现有桌面链调用。隔离验证通过后，再接现有工具网关和进程回收链。 | openhanako Windows helper 提供写隔离，读取与网络沿用当前用户权限。分别验证写隔离、凭据读取和网络边界，按产品目标补足其余约束，并验证子进程与超时回收。启动隔离失败时拒绝执行。 |
| 6 | 后台任务、插件和渠道 | 优先扩展 `core/agent_schedule.py` 和现有小队 Telegram 桥接。插件先复用已安装工具和经过授权的 worker，页面与路由贡献按 P4 单独验收。 | 重启恢复后同一任务不会重复派发。现有 Telegram 小队任务可复用，插件实际权限符合声明。 |

openhanako 的参考基线为 `9a6cabf`。可独立复用的组件先核对其文件及依赖许可证，复制时保留适用的版权声明、LICENSE、NOTICE 和来源版本。与 Pi SDK、Electron 或 openhanako 状态管理紧耦合的模块，优先复用工具契约和测试场景。首轮排期按首个文件闭环验收，完整对齐工期在隔离原型和压缩验证后更新。

---
## 1. 双方实现盘点

### 1.1 HanaAgent 的分层

```
desktop/   Electron 42 + React 19 + Zustand（872 文件 / 15.9 万行）
   ↕ WebSocket
server/    Hono HTTP + WS，独立 Node 进程（89 / 2.4 万行）
   ↕
core/      引擎编排 + 12 个 Manager（198 / 7.2 万行）
   engine.ts            3427 行，装配 Preferences/Model/Media/MCP/Channel/Agent/Bridge/Terminal/Plugin/Skill
   agent.ts             1441 行，单个 Agent 的身份、目录、提示装配
   session-compactor.ts 1893 行，上下文压缩
   tool-catalog.ts       379 行，工具目录（延迟加载 schema）
   plugin-manager.ts    1633 行，插件生命周期
hub/       后台调度：scheduler / event-bus / channel-router / dm-router / agent-executor
lib/       320 文件 / 6.7 万行
   pi-sdk/    对 @earendil-works/pi-coding-agent 0.80.3 的唯一适配层
   memory/    记忆编译（compile / fact-store / session-summary / deep-memory / search）
   sandbox/   PathGuard + Seatbelt + Bubblewrap + Windows restricted token
   tools/     29 个自有工具（file / terminal / browser / computer / subagent / automation / session / notify / pin_memory / install_skill / loop_control …）
   desk/      书桌、心跳巡检、cron
   skills/    技能包安装与快照
tests/     765 文件 / 20 万行（Vitest）
```

关键设计信号：**它的复杂度集中在三处**——上下文压缩（1893 行）、记忆编译（1051 行 + 5 个配套文件）、沙盒（23 个文件）。这三块正是它反复迭代过的区域，也是"看起来简单、做起来贵"的区域。

### 1.2 IsleChain 的分层

```
static/    原生 JS 页面 + esbuild（646 个前端文件）
   ↕ SSE / fetch
routers/   77 个路由模块（HTTP 层）
main.py    FastAPI 装配 + 认证中间件（8727 行）
core/      124 个平铺模块（Python 8.4 万行）
   canvas_agent.py     1002 行，多轮工具循环 + MCP 网关 + 断点续跑
   agent_tools.py       589 行，ToolGateway（注册表 + schema 校验 + 审计 + 审批消费）
   agent_contracts.py   230 行，RiskLevel / SideEffect / ToolDescriptor / ToolCallStatus / RunStatus 契约
   agent_policy.py      102 行，纯函数授权求值
   agent_runs.py        840 行，RunRecorder + RunManager（submit/get/events/report/cancel/resume）
   agent_approvals.py   290 行，审批记录与一次性消费
   agent_store.py       958 行，JSON 账本
   agent_schedule.py     72 行，5 秒 tick + 每日记忆清理
   persona_runtime.py   436 行，技能三档披露 + 完成清单 + 上下文装配
   party_engine.py      765 行，小队（plan → waves → review → 队长总结）
   party_files.py       139 行，本地文件扫描 / 方案 / 安全移动（指纹 + 冲突 + 回执）
desktop/   Tauri 壳
tests/     318 个测试文件
```

**这套底座比多数自研 Agent 项目规范**：`ToolDescriptor` 已带 risk / side_effect / idempotency / preconditions / revision，`PolicyContext` 已做工具白名单与 MCP 边界交集，`RunRecorder` 已实现 prepared → dispatched → finish 三段记账，`RunManager` 已支持幂等提交、取消、续跑。这些是"长出来的"，不是玩具——**所以本次方案的主基调是接线与补齐，不是替换**。

### 1.3 已可复用的现成能力（v1.1 补充）

上一版漏了这三块，它们直接改变 P3/P5 的估工：

- **本地文件操作**：`core/party_files.py` 的 `folder()` / `scan()` / `plan()` / `apply()`。已实现：拒绝相对路径、拒绝 `..`、拒绝 UNC 与网络路径、拒绝符号链接与 junction、拒绝盘根；扫描与执行之间用 `_identity()` 比对根目录指纹防 TOCTOU；200 文件上限；冲突检测；移动回执。这是"应用层路径守卫"的现成骨架。
- **持久派工队列**：`routers/party_chat.py` → `core/party_engine.py`，同一条队列已支持对话、定时、Telegram 三种来源，且带审批检查点。
- **Telegram 入口**：`tools/agent_telegram.py`，读取落盘小队 ID、私聊 ID、状态文件，走小队运行接口派工并回传成员状态。

### 1.4 逐项能力对照

| 能力 | HanaAgent 实现 | IsleChain 现状 | 判定 |
|---|---|---|---|
| 多轮工具循环 | Pi SDK `runAgentLoop` + `loop-controller.ts` 状态机 | `canvas_agent.run_model` 自研循环 | 打平 |
| 轮次预算与收敛 | `maxTurns` + 连续失败暂停 + 守恒闹钟 | `max_rounds` + 剩 5 轮注入收敛提示 | 打平 |
| 中断与续跑 | session 状态机 + `operation-lock` | `checkpoint` 快照 + `RunManager.resume` | 打平 |
| 工具注册与 schema 校验 | `ToolDefinition` + catalog | `ToolGateway.register` + 手写严格校验 | IsleChain 略强 |
| 工具目录渐进披露 | `tool-catalog.ts`：30 个工具只占几百字节 | 已有 `search_tools` 按角色范围查名称，缺少按需加载 schema | **落后** |
| 审批与风险分级 | 两级权限 + 审批网关 | 四级 RiskLevel + 一次性消费 + 指纹校验 | IsleChain 更细 |
| 运行账本与事件 | session JSONL + WS | `RunRecorder` 三段记账 + `RunManager.events` | 打平 |
| 本地文件操作 | `file` / `stage_files` + Pi 内置 read/write/edit/grep/find/ls | `party_files.py` 已有扫描/安全移动，锁在小队入口 | **部分（未通用化）** |
| 文件读写编辑 | 同上 | 无 Agent 可调用的读写工具 | **缺失** |
| 终端会话 | `terminal`（node-pty，常驻 shell） | 无（仅 Unity/游戏域 subprocess） | **缺失** |
| 浏览器操作 | `browser` + `computer` | Playwright 依赖在，未接成工具 | **缺失** |
| 联网搜索/抓取 | `web_search` / `web_fetch` | 无 | **缺失** |
| 记忆 | 传送带：session 摘要 → daily → week → longterm + 可编辑事实 | `memory.json` 条目 + 每日 LLM 提炼 + 去重 | **落后** |
| 记忆检索 | `memory-search.ts` + `recall_experience` | 已有 `recall_persona_memory` 按关键词召回，另有档案和事故查询，缺少分期检索 | **落后** |
| 上下文压缩 | `session-compactor` 三级 | 无，超 512 KiB 直接报错 | **缺失** |
| 固定记忆 | `pin_memory` / `unpin_memory` + `pinned.md` | 已有 pinned 字段、编辑接口与优先召回，缺 Agent 主动固定和取消固定工具 | **部分具备** |
| 路径与进程沙盒 | PathGuard 四级 + OS 级（Windows 受限令牌） | 已有审批、局部路径校验与专用 Codex workspace-write，普通 Agent 工具和 Python worker 缺少统一进程隔离 | **缺失** |
| 技能系统 | SKILL.md + 社区安装 + 快照 + 分组启用 | SKILL.md + 拖拽装槽 + 三档披露 + 完成清单 | 打平 |
| 角色卡 | 角色卡 zip（人格 + 记忆 + 技能白名单） | PNG 内嵌角色卡 v3（含视觉身份、装备、模型偏好） | IsleChain 更强 |
| 多 Agent | 多 Agent 独立记忆/人格/定时 + 频道群聊 | 小队（plan/waves/review）+ `call_persona` / `command_member` | 打平（形态不同） |
| 插件 | manifest + 工具/页面/路由/Provider/Widget/后台任务 | 画布节点插件 + 可信 Python worker | **落后（仅限 agent 侧）** |
| 主动行动 | 心跳巡检 + 笺扫描 + cron + 事件总线 | 固定 tick 定时任务 + 角色每日记忆 | **落后** |
| 多渠道 | Telegram / 飞书 / QQ / 微信 + PWA + LAN | Telegram 派工 + LAN Web（无通用对话入口） | **部分** |
| 桌面控制 | `computer` 工具 | 无 | 缺失（优先级低） |

---

## 2. 差距诊断

### 2.1 五个真差距

**① 工具能力没有通用化。** 文件扫描与安全移动其实已经写好了（`party_files.py`），但只挂在小队派工入口上，Agent 在普通对话里调不到。缺的不是能力，是"把能力接到 Agent 手上"。真正零基础的是读写编辑、终端、联网三类。

**② 没有记忆的时间维度。** `memory.json` 是扁平条目池，只能"记住事实"，不能"记得这周发生了什么"。传送带结构把"近期牢固、远期压缩"做成了文件流水线，这是体感差异最大的部分。

**③ 上下文没有减压阀。** 现在的做法是超限直接抛 `MCPError('工具调用上下文超过 512 KiB，请拆分任务')`。长任务一定撞墙——这不只是体验问题，是能力上限问题。且它同时卡着另一处：审批挂起时的续跑载荷也走同一个 512 KiB 判定（`'审批续跑上下文超过 512 KiB，工具未执行'`）。

**④ 没有执行边界。** `agent_policy` 解决"批不批"，但批准之后工具能在整机任意路径读写、任意起进程。`canvas_test_plugin` 的审批文案自己写了"不是操作系统沙箱，可访问当前用户文件、网络并创建进程"——这句就是当前的风险说明书。`party_files.folder()` 是唯一的路径校验，且只在文件整理这一条路上生效。

**⑤ 扩展面只有节点。** 插件能往画布加节点，不能往界面加页面、侧栏、设置项，也不能给 Agent 加工具。

### 2.2 三个伪差距（别浪费工期）

- **不要移植 Pi SDK。** 它是 npm 包（`@earendil-works/pi-coding-agent` 0.80.3），TypeScript。HanaAgent 为接住它写了 250 行适配层，注释里记着一堆坑：`prepareCompaction` 只能深路径导入、`pi-ai` 存在嵌套双实例导致模块级注册表互不可见、`ModelRegistry` 构造函数私有化、session 里的 model 对象烤死 baseUrl 需要手动重绑。你的循环已经有了，没必要引入 Node 运行时替别人偿还技术债。
- **不要迁 SQLite。** 它的 `better-sqlite3` 是配合 Electron 单进程模型的选择。你用 `json_store.py` 的原子写 + 目录即数据，备份迁移是拷目录，这是优势，别丢。
- **不要重写前端框架。** 它的 React 19 + Zustand 是为 872 个桌面文件的复杂度付的账。你 646 个原生 JS 页面 + iframe 分页，改造成本远大于收益。

---

## 3. 目标架构

### 3.1 分层

```
routers/agent.py              新增：Agent 会话 HTTP/SSE 入口（与 chat.py 并存，逐步收编）
        ↓
core/agent/                   新增包（现有模块只做扩展，不搬家）
  runtime.py                  通用循环：轮次预算 / 超时 / 断点 / 事件流 / 审批挂起
  context.py                  上下文装配：系统提示分层 / 技能披露 / 工具目录裁剪 / token 预算
  compactor.py                三级压缩
  session.py                  会话存储与状态机（复用 agent_store 的 JSON 账本）
  tools/
    __init__.py               TOOL_REGISTRY（薄封装，执行一律走 agent_tools.ToolGateway）
    canvas.py                 现有 canvas_* / comfy_* / dcc_* / unity_* / game_* 迁入
    fs.py                     list_dir / read_file / write_file / edit_file / glob / grep / move_files
    shell.py                  run_task（模板白名单）/ run_command（受控，默认关闭）
    web.py                    web_fetch / web_search
    memory.py                 recall_memory / remember / pin_memory / unpin_memory
    skill.py                  search_skills / read_skill / install_skill
  memory/
    layout.py                 目录与文件名唯一来源
    compile.py                摘要传送带
    recall.py                 检索
    facts.py                  可编辑事实（唯一写入源）
  sandbox/
    policy.py                 由 agent_policy 派生路径/网络策略
    path_guard.py             应用层四级访问控制（抽自 party_files.folder + _identity）
    win32.py                  Windows 受限令牌 + Job Object
```

**原则：`core/agent_tools.py`、`agent_contracts.py`、`agent_policy.py`、`agent_runs.py`、`agent_approvals.py`、`party_files.py` 保持原位并被新包复用。** 它们是对的，缺的只是"谁来调、调到哪"。

### 3.2 运行时主循环（修订版）

```python
async def run(spec: RunSpec, ctx: ToolContext, emit) -> RunResult:
    messages = context.assemble(spec)                      # system 分层 + 历史 + 记忆 + 工具目录
    for round_index in range(spec.max_rounds):
        messages = await compactor.fit(messages, ctx)      # 见阶段 P1，轮开始前减压
        envelope = await model.chat(messages, tools=context.tool_specs(messages))
        if not envelope.tool_calls:
            return finish(envelope)

        batch = envelope.tool_calls[:8]
        for index, call in enumerate(batch):
            descriptor = registry.resolve(call.name)       # 注册表定位，但只负责"找到"
            recorder.prepare(call)                         # 落 prepared
            decision = policy.evaluate(descriptor, ctx.policy)

            if decision.requires_approval and not preapproved(descriptor):
                checkpoint = save_checkpoint(messages, pending=batch[index:])  # 同批剩余全部保留
                return suspend(checkpoint, decision)

            recorder.dispatched(call.id)                   # 落 dispatched：崩溃即 unknown
            outcome = await gateway.execute(               # 唯一执行边界：校验/审批消费/审计/超时
                call.name, call.arguments, ctx.effective,
                approve=gateway_approve, step_id=f'round-{round_index}',
                operation_id=call.id, recorder=recorder)
            recorder.finish(call.id, outcome)              # 落 confirmed / failed / unknown
            messages.append(tool_result(call, outcome))

    return converge(messages)                              # 轮次耗尽：强制收尾，不静默失败
```

三条**硬约束**，写进 `core/agent/runtime.py` 的模块注释并在 code review 里守：

1. **禁止直接调用 `descriptor.handler`。** 所有副作用必须经 `ToolGateway.execute`——参数 schema 校验、审批一次性消费、`arguments_hash` 指纹、审计事件都在那里，绕过就是重新打开一条无审计的侧门。
2. **记账只走 `RunRecorder`（`agent_runs.py` 的 prepare / dispatched / finish）。** 不许在新 runtime 里另写一套账。P0 最大的重构风险不是"漏了新设计"，而是"把旧保护留在旧路径"。
3. **崩溃恢复依赖 `ToolCallStatus.DISPATCHED → UNKNOWN`，不重放。** 已 dispatched 但无 finish 记录的调用一律标 unknown，交回给模型和人决定，绝不自动重试——这与现有 `_mark_interrupted` / `_interruption_report` 的语义一致。

### 3.3 系统提示分层

现状：`canvas_agent.run_agent` 里一段 40 行、1000 多字的硬编码字符串（第 999–1033 行），混着画布规则、ComfyUI 规范、插件 SDK 契约、DCC 投递纪律。

目标结构（`prompts/` 目录，按任务加载）：

```
prompts/
  base.md                身份、语气、禁止虚报、工具使用通则（~400 token，永远加载）
  canvas.md              画布规则（仅画布任务加载）
  comfy.md               ComfyUI 纪律（仅 Comfy 任务）
  dcc.md                 DCC 投递纪律（仅 DCC 任务）
  safety.md              凭据、路径、危险命令（永远加载，置底且不可被技能覆盖）
```

`context.py` 按 `task_tags` 选择注入，并对 `safety.md` 做不被后续内容覆盖的断言。

---

## 4. 分阶段路线

> 每个阶段独立可验收、可上线、可回滚。开工顺序见 §0.1。扩大记忆注入前先完成上下文压缩，文件任务可先交付。

### P0 · 运行时解耦（2 人周）

**做什么**

1. 抽出 `core/agent/runtime.py`：把 `run_model`（第 479–926 行）的循环、预算、checkpoint、插话、流式回退搬过去，签名改为 `run(spec, ctx, emit)`。**只搬不改**。
2. 工具分派改注册表：把第 682–890 行的 `if/elif` 链拆成 handler 注册，但执行统一回到 `Gateway.execute`（见 3.2 硬约束 1）。
3. 系统提示拆文件（见 3.3）。
4. 事件流：**P0 只做内部适配层，新旧格式双发**。前端代码零改动，协议统一推迟到 P4 与助手页一起做。
5. `routers/chat.py` 与画布入口改为转调新 runtime（薄适配，不改行为）。

**不做什么**：不新增任何用户可见能力，不改前端，不改事件协议，不动审批交互。

**改动的文件**：`core/canvas_agent.py`（瘦身为画布任务的 spec 构造器）、`core/agent_tools.py`（加 `register_builtin` 便捷入口）、新增 `core/agent/{runtime,context}.py`、新增 `prompts/*.md`、`routers/chat.py`。

**验收**（全部为可执行断言）

- `test_agent_runtime.py::test_gateway_validation_not_bypassed`：注册一个 handler 但绕过 gateway 直接调用时，测试应失败（用 lint 断言或 monkeypatch 计数）；非法参数被 gateway 拦下而非进入 handler。
- `test_agent_runtime.py::test_second_call_in_batch_waits_for_approval`：同一批 3 个调用，第 2 个需审批——第 1 个已执行、第 2 个挂起、第 3 个未执行；恢复后只执行第 2、3 个，第 1 个不重复。
- `test_agent_runtime.py::test_crash_after_dispatch_marks_unknown`：在 `dispatched` 之后、`finish` 之前模拟中断，重启后该调用状态为 `unknown`，`RunManager.resume` 不自动重放，报告中带 `interrupted` 事件。
- `test_agent_runtime.py::test_checkpoint_resume_after_approval`：审批挂起后从 checkpoint 续跑，pending 工具不重复执行。
- `test_agent_runtime.py::test_builtin_dispatch_via_registry`：新增一个测试用 handler 只需注册，不改循环文件。
- `test_agent_runtime.py::test_converge_when_rounds_exhausted`：轮次耗尽返回收敛结果而非抛错。
- 回归基线：先录制 10 条现有画布任务的完整事件流作金标准，P0 结束后逐条比对（允许新增字段，不允许缺失或改变顺序语义）。
- 现有 `test_agent_tools.py`、`test_agent_runs.py`、`test_agent_approvals.py` 全绿且未修改。

**风险**：循环是核心路径，回归面大。做法是"只搬不改进"，一个行为都不许变。

---

### P1 · 上下文压缩（1.5–2 人周）

**为什么单列**：主循环依赖它，总验收的 40 轮长任务依赖它，而它和"token 预算"不是同一件事。上一版把它写成"实现细节"，导致没有任何阶段负责交付——这是排期漏洞。

**三个预算必须分开定义，各自有触发器**

| 预算 | 上限 | 现有约束 | 处理 |
|---|---|---|---|
| A. 模型上下文 token | 按 provider 窗口 × 0.85 硬截断阈值 | 无 | 触发压缩 |
| B. 请求体字节 | ≤ 512 KiB | `_payload_size(payload) > 512000` 抛错 | 压缩后重试，仍超则拆任务 |
| C. 审批续跑快照 | ≤ 512 KiB | `_payload_size(state) > 512000` 抛错 | 挂起前先裁剪（见下） |

**做什么**

1. 三级降级，实现顺序 1 → 3 → 2：
   1. 原生压缩：调模型摘要旧轮次，保留最近 N 轮原文 + 全部工具结果摘要；
   2. 保缓存压缩：摘要前缀不动，只压中段，保住 prompt cache（依赖 provider 是否支持 cache，先验证再投入）；
   3. 有损本地：纯文本截断 + 关键工具结果保留，不调 LLM。
2. 触发点两处：**每轮开始前**（预算 A）、**审批挂起前**（预算 C）。挂起前先剥离 inline media、截断超长工具输出，再做 512 KiB 判定，避免走到"审批续跑上下文超限，工具未执行"这条老路。
3. 剪枝保留优先级：任务目标 > 已完成步骤清单 > 未完成的工具调用 > 最近 3 轮原文 > 更早的对话。
4. 压缩事件可观测：每次压缩发 `type: compact` 事件，带前后 token 数、级别、丢弃条目数，进运行账本。

**验收**

- `test_compactor.py::test_token_budget_triggers_native_compaction`：构造超 0.85 阈值的会话，压缩后下降且保留最近 3 轮原文。
- `test_compactor.py::test_request_body_cap_after_compaction`：压缩后 payload ≤ 512000 字节；仍超时抛出可识别的"请拆分任务"而非通用错误。
- `test_compactor.py::test_pause_snapshot_pruned_before_cap_check`：挂起前裁剪生效，快照不因 inline media 撞 512 KiB。
- `test_compactor.py::test_long_run_40_calls_with_approvals`：**同一会话内 40 次工具调用 + 3 次审批挂起 + 1 次进程中断**，全程不超限，中断后继续，最终任务目标与已完成步骤在摘要中可见。

**风险**：压缩是最容易"看起来能用、实际丢关键信息"的一环。必须用真实任务录制的会话回放验证，而不是合成对话。

---

### P2 · 记忆（3.5–4 人周）

> 完整实现规格、schema、流水线与验收判定见 **`docs/memory-alignment-spec.md`**。本节只保留阶段目标。
> 当前实现沿用 `memory.json` 作为唯一可编辑源，四段注入预算共 1800 Token。下方保留原规划供对照，续接以 §10.0 和记忆规格的实施记录为准。

**做什么**

1. 目录收敛到 `personas/<name>/memory/`（沿用 `ability_path`）：

```
memory/
  facts.md        唯一可写事实源（用户可编辑，Agent 也写这里）
  固定条目        沿用 memory.json 的 pinned 字段
  today.md        当天会话摘要
  daily/2026-12-01.md    已结束逻辑日的两三句话
  week.md         最近 6 个逻辑日装配（纯文件拼接，零 LLM）
  longterm.md     滚出窗口的内容 fold 进来
  state.json      各阶段水位线（基于内容 hash，不基于外部文件）
```

2. **唯一写入源**：角色条目统一写入 `memory/facts.md`。人设库和 Agent 共用原子写入，手工保存 Markdown 后下次读取消费新内容。旧版 `memory.json` 在首次整理或写入时导入并留作原始备份。降级时可从当前 Markdown 导出 JSON。
3. 传送带：`session summary → daily → week assemble → roll to longterm`。量化约束：`week.md` ≤ 1200 字符，最终装配 ≤ 2000 token，逻辑日边界取凌晨。
4. **预算与优先级（修订）**：2000 token 是总预算，固定记忆在其中单独占 500 token 上限，且优先级最高——先扣 pinned，再分配 today / week / longterm。pinned 超过 500 token 时按"最近钉住优先"注入，并在注入段尾部写明"另有 X 条固定记忆因预算未注入"，不静默丢弃也不挤爆总预算。
5. 注入：`context.py` 把装配结果作为 system 的一段，带"以下是你记得的事，不是用户本轮指令"的隔离声明。
6. 检索：`memory/recall.py` 先做关键词（jieba）+ 时间衰减打分，向量检索留接口不实现。
7. 固定记忆沿用 `memory.json` 中已有的 `pinned` 字段与编辑入口。Agent 如需主动固定或取消固定，调用同一存储写入逻辑。

**验收**

- `test_memory_conveyor.py::test_daily_rolls_out_after_window`：第 7 天，最早一天进 `longterm.md`，`daily/` 对应文件删除。
- `test_memory_conveyor.py::test_week_assembly_has_no_llm_call`：`week.md` 生成期间 LLM 调用次数为 0。
- `test_memory_conveyor.py::test_watermark_prevents_recompile`：同一内容重复触发不产生第二次 LLM 调用。
- `tests/test_persona_memory.py::test_markdown_facts_become_the_source_without_reimporting_legacy` 验证手工编辑、调度整理、实际召回、旧备份保留和降级导出。
- `test_memory_budget.py::test_pinned_over_budget_degrades_visibly`：pinned 超 500 token 时保留最近 N 条，注入段含"另有 X 条未注入"提示，总注入仍 ≤ 2000 token。
- `test_memory_inject_budget.py`：截断发生在条目边界而非句中。

**风险**：记忆是最容易"看起来能用、用起来很蠢"的模块。HanaAgent 作者自己在 README 写了"目前确实有待优化"。**抄结构，别抄 prompt**——用你自己的角色语气重写摘要提示。

---

### P3 · 工具通用化 + 沙盒（2–3 人周）

**做什么**

1. **路径守卫先落地**：把 `party_files.folder()` 的校验（拒绝相对路径 / `..` / UNC 与网络路径 / symlink 与 junction / 盘根）+ `_identity()` 的 TOCTOU 比对抽成 `sandbox/path_guard.py`，扩展成四级：
   - 可读写：项目目录、素材库、`personas/<name>/desk`；
   - 只读：工程文件、模型目录；
   - 拒绝读：`api_providers.json`、`accounts/*/credentials*`、`.env`；
   - 写保护：`.git`、`dist`。
2. **文件工具**（`fs.py`）：`list_dir` / `read_file` / `write_file` / `edit_file` / `glob` / `grep` / `move_files`。其中 `move_files` 直接复用 `party_files.plan/apply/receipt`；`scan` 的 200 文件上限与冲突检测沿用。图片读取走现有视觉链路。

> **文档解析**：小队文件报告已接入 `core/document_extract.py`，支持 PDF 文字层和 DOCX 正文与表格。完整规划见 §10.2 B3，当前实现及验证见 §10.0。
3. **联网**（`web.py`）：`web_fetch`（httpx + 正文抽取）、`web_search`（可配置搜索 API，不绑厂商）。
4. **终端按两级交付（修订）**：
   - `run_task`：**命令模板白名单**。只允许预注册的模板（如 `pytest`、`npm_run_build`、`git_status`），参数走结构化字段且不允许出现路径分隔符、URL、`&&`、管道。默认开启，风险等级 MUTATING。
   - `run_command`：任意 shell。**默认关闭，系统隔离未通过验收前不开放。** 理由：路径校验、命令黑名单、人工审批都只约束"启动前"，管不住 shell 启动后的文件与网络访问；只验证 Job Object 的超时回收也证明不了隔离。这不是可以"降级上线"的能力。
5. **系统隔离（后做，不阻塞）**：Windows 受限令牌（`CreateRestrictedToken` + `CreateProcessAsUser`）+ Job Object 限制进程树与内存。仅对 `run_command` 与 `worker.python` 生效。**如果 3 天内跑不通，就走"不开放 `run_command`"，而不是放宽条件上线。**
6. 审批接线：新工具全部注册进 `ToolGateway`，按现有 `RiskLevel` 分配——`read_file` / `list_dir` / `glob` / `grep` = READONLY，`write_file` / `edit_file` / `move_files` / `run_task` = MUTATING，`run_command` = DANGEROUS。

**验收**

- `test_path_guard.py::test_deny_read_credentials`：读 `accounts/*/credentials.json` 返回 `denied`，日志不含内容片段。
- `test_path_guard.py::test_symlink_escape_blocked`：符号链接指向白名单外路径时被拦截（先 realpath 再比对）。
- `test_path_guard.py::test_toctou_identity_mismatch`：扫描后替换目标目录，`move_files` 拒绝执行。
- `test_fs_tools.py::test_move_reuses_party_files_receipt`：移动回执与现有小队路径一致。
- `test_terminal.py::test_run_command_absent_when_sandbox_off`：隔离未启用时 `run_command` 不出现在工具列表里（不是出现后拒绝）。
- `test_terminal.py::test_run_task_rejects_shell_metacharacters`：模板参数含 `&&`、`|`、`>`、盘符路径时直接拒绝。
- `test_terminal.py::test_dangerous_command_denied_without_approval`：若 `run_command` 已启用，`format c:` 无审批时直接 denied，不弹给用户。
- `test_terminal.py::test_output_truncated_not_lost`：超长输出保留头尾各 16 KiB 并标注截断。

---

### P4 · 扩展面与主动行动（3–4 人周）

**做什么**

1. 插件贡献面（`core/plugin_surface.py`）：`manifest.json` 可声明 `tools`（给 Agent 加工具）、`routes`（注册 HTTP 路由）、`pages`（前端页面，iframe 隔离 + ticket 鉴权）、`widgets`（侧栏卡片）。两级权限：`restricted` 只有 tools，`full-access` 才有路由与页面。
2. 主动行动：
   - cron 表达式替代 `interval_minutes`（兼容旧记录）；
   - 心跳巡检：**文件系统监听（watchdog）为主，5 分钟兜底扫描为辅**。变化时起一轮轻量回合，并写活动日志；
   - 笺（`jian.md`）：用户投递任务文件，指纹未处理过才执行，结果写回同目录 `exec-log`。
3. 工具目录渐进披露（`agent/context.py`）：工具超过 20 个时，只暴露名字 + 一行描述 + 桥接工具；模型要详情时再加载 schema。
4. 前端：新的"助手页"（`static/app/agent.html`），复用 `chat-transcript.js` / `chat-actions.js` / `chat-session.js` / `page-lifecycle.js`，新增工具卡片、审批弹层、运行时间线。**事件协议统一在这一阶段做**，与 P0 的双发兼容层一起收口。

**验收**

- `test_plugin_surface.py::test_restricted_plugin_cannot_register_route`：restricted 插件声明 routes 时安装失败并给出原因。
- `test_heartbeat.py::test_desk_change_triggers_one_turn`：监听可用时投递后 10 秒内触发一轮；关闭监听时 5 分钟兜底扫描内触发；两者都不重复触发。
- `test_tool_catalog.py::test_deferred_schema_loaded_on_demand`：30 个工具时首轮上下文只含目录，模型请求后才注入完整 schema。
- 插件 dev loop：`POST /api/plugins/dev/install` → `reload` → `invoke_tool` 三段可用。

**风险**：开放"注入页面和路由"后攻击面立刻扩大。必须前置 ticket 鉴权、iframe 沙箱、manifest 声明与实际能力的一致性校验（不是只看声明）。

---

### P5 · 消息渠道（1–2 人周，可选）

**已有基础**：`tools/agent_telegram.py` 的派工入口 + `routers/party_chat.py` 的持久队列（已支持对话/定时/Telegram 三来源）+ `core/lan_sharing.py` 的鉴权。

- 补齐 Telegram 的**通用对话入口**（现在是派工专用）：抽 `MessageBridge` 接口（收消息 → 起回合 → 回推），接现有队列。1 人周。
- 飞书从零：2 人周，仅在确有需求时做。

**优先级最低**：渠道是放大器，底座不牢时只会放大问题。

---

## 5. 关键决策记录（ADR）

**ADR-1 不引入 Pi SDK。** 执行层用现有循环泛化。代价：压缩与工具目录自己写；收益：单一语言、Tauri 打包不变、无 0.80.3 这类版本漂移风险。

**ADR-2 执行只走 Gateway，记账只走 RunRecorder。** 注册表只负责"找到工具"，不负责"执行工具"。这条是为防止重构期把既有的校验、审计、未知状态保护弄丢。

**ADR-3 工具走注册表 + 延迟加载。** 现在全量 schema 进上下文，20 个工具约 6–8k token。目录模式压到几百字节，这是"工具变多以后还能用"的前提。

**ADR-4 记忆用文件传送带，不用向量库。** 本地优先、可备份、可人工编辑、零依赖。代价：语义检索弱；接受。事实源唯一为 `facts.md`。

**ADR-5 压缩三级，按 1 → 3 → 2 落地。** 原生摘要 → 有损本地 → 保缓存。第二级依赖 provider 的 cache 支持，先验证后投入。

**ADR-6 沙盒先应用层后系统层，终端能力按隔离结果开关。** 应用层 PathGuard 一周内覆盖绝大多数误伤场景；系统层只在 P3 后半段做。**任意 shell 不作为降级项上线**，未隔离就不开。

---

## 6. 复用映射表

| HanaAgent 文件 | 可复用的东西 | IsleChain 落点 |
|---|---|---|
| `lib/sandbox/policy.ts` | 白名单/只读/拒绝/写保护四类路径的组织方式 | `agent/sandbox/policy.py` |
| `lib/sandbox/path-guard.ts` | 路径规范化 + 符号链接解析后再比对 | `path_guard.py`（骨架已存在于 `party_files.folder`） |
| `lib/memory/compile.ts` | 传送带流水线、水位线、逻辑日、量化上限 | `memory/compile.py` |
| `lib/memory/fact-store.ts` | 增量编译事实、唯一写入口 | `memory/facts.py` |
| `lib/tools/pinned-memory.ts` | pin/unpin 语义与注入位置 | `tools/memory.py` |
| `core/tool-catalog.ts` | 目录 + 打分检索 + 按需 describe | `agent/context.py` |
| `core/session-compactor.ts` | 三级降级顺序、0.85 硬截断阈值 | `agent/compactor.py` |
| `lib/loop/loop-controller.ts` | 轮预算、连续失败暂停、守恒检查 | `agent/runtime.py` |
| `lib/desk/cron-scheduler.ts` | 调度与 LLM 解耦、执行超时 | `core/agent_schedule.py` 改造 |
| `lib/desk/heartbeat.ts` | 文件指纹差量、笺注册表、exec-log | `core/heartbeat.py` |
| `PLUGINS.md` 的 manifest 结构 | tools/routes/pages/widgets 四类贡献 + 两级权限 | `core/plugin_surface.py` |
| `core/skill-manager.ts` | 技能快照与名字翻译缓存 | 可略（`persona_runtime` 已够） |

**不建议复用**：`core/engine.ts`（3427 行上帝对象）、`session-compactor.ts` 的具体实现（深度绑定 Pi SDK 类型）、`lib/pi-sdk/*`（语言不通）。

---

## 7. 工期与里程碑

| 阶段 | 内容 | 人周 | 里程碑验收 |
|---|---|---|---|
| P0 | 运行时解耦 + 工具注册表 + 提示分层（事件双发） | 2 | 回归基线 10 条逐条一致；gateway 未被绕过；未新增用户可见能力 |
| P1 | 三级压缩 + 三预算分离 | 1.5–2 | 40 调用 + 3 审批 + 1 中断的会话跑通 |
| P2 | 记忆传送带 + 唯一事实源 + 固定记忆预算 | 3.5–4 | 用户手改 facts 不被覆盖；pinned 超预算可见降级 |
| P3 | 路径守卫 + 文件工具 + 联网 + `run_task` | 2–3 | 文件闭环可用；`run_command` 在隔离未通时不出现 |
| P4 | 插件面 + 心跳/笺 + 工具目录 + 助手页（协议统一） | 3–4 | 第三方插件可加工具与页面；投递 10 秒内触发 |
| P5 | 渠道（Telegram 通用入口；飞书可选） | 1–2 | 双向可用 |
| — | 安全审计（P3 之后必做一轮） | 1 | 见 §8 第 3、11 条 |

**合计 14–18 人周。** 单人全职约 3–3.5 个月；两人并行 8–10 周。

**建议节奏**按 §0.1 先交付文件闭环，同期开启 Windows 隔离验证。后续分别验收长任务、角色续聊及扩展能力。表中按完整范围估算。

---

## 8. 总验收清单

全部完成时，以下每条都应能在真实环境复现：

1. 用户给出一个本地目录，Agent 能列出、读取、批量改写其中的文本文件，并把结果写回指定子目录；移动操作复用现有安全移动回执。
2. `run_task` 的模板参数含 `&&`、管道、重定向、盘符路径时被拒绝；`run_command` 在系统隔离未通过时不出现在工具列表中。
3. Agent 读 `api_providers.json` 或账号凭据文件时被拒绝，事件流中有 `denied` 记录且不含内容片段。
4. 一次跨越三天的对话中，Agent 能正确引用第一天说过的事实，并区分"上周"与"今天"。
5. 同一会话内 40 次工具调用 + 3 次审批挂起 + 1 次进程中断，全程不超限，恢复后不重复执行已完成调用。
6. 用户手工编辑 `facts.md` 后触发重新编译，编辑内容保留；用户钉住一条记忆后重启服务仍生效。
7. 用户在书桌放入 `jian.md`：监听可用时 10 秒内处理，关闭监听时 5 分钟内处理；结果写回同目录，不重复执行。
8. 安装一个 `restricted` 插件后 Agent 多出一个工具；安装一个 `full-access` 插件后多出一个页面。
9. 30 个工具同时可用时，首轮上下文里的工具段不超过 1k token。
10. 在 `dispatched` 之后、`finish` 之前杀掉进程，重启后该调用状态为 `unknown`，不被自动重放，运行报告标明中断点。
11. 审批弹层能对 DANGEROUS 工具显示完整参数（已脱敏）与风险说明，并支持"记住本次会话"。
12. 全部新增模块有对应 pytest，与现有 318 个测试一起在 CI 跑通。

---

## 9. 明确不做

- 不移植 Pi SDK、不引入 Node 运行时。
- 不从 JSON 文件存储迁到数据库。
- 不重写前端框架（保留原生 JS + iframe 分页）。
- 不做 5 语言 i18n（当前无海外诉求）。
- 不做 computer use / 桌面自动化（P5 之后再评估，与创作工作台定位关联度低）。
- 不复制 HanaAgent 的记忆提示词与人格文案（许可证允许参考，语气必须自建）。
- 不在系统隔离未通过时开放任意 shell。

---

## 10. 功能缺口补充（v1.3 逐项核查）

前面 P0–P5 覆盖的是"引擎能力"，但对照两边代码逐项核查后，有 4 项**属于地基却完全没写进方案**，还有 3 项建议补。每一项都标了核查结论与插入位置。

### 10.0 实施进度（2026-12-02）

| 交付项 | 当前状态 | 已接入能力与验证 |
|---|---|---|
| P0 提示词与运行时 | 提示词分层，首批专用操作已迁移 | 画布系统提示拆为六个文件，按任务、节点和所选服务加载 ComfyUI、插件及 DCC 规则，安全段固定置底。提示装配 3 项及既有入口 2 项通过。`core/agent_runtime.py` 由画布、聊天、小队和代码候选共用。Unity 地表生成、DCC 投递与回收、ComfyUI 推理测试与取消、安装任务的重试与取消、节点插件安装走 `ToolGateway` 校验、审批和持久派发。ComfyUI 固定版本安装、实例重启及可信 Python worker 测试继续使用专用审批。运行时组合回归 72 项通过、2 项跳过，含 32 个通过的子测试。 |
| A1 统一事件总线 | 已接通主要生产者、运行时间线与插件订阅 | 画布、小队、调度与插件发布事件。本机 SSE 按账号过滤元数据。「生成数据」显示最近 10 次运行并展开步骤。插件订阅绑定已启用版本的定义摘要，只收到本账号、本插件安装和文本路由完成的元数据。隔离浏览器与账号隔离测试通过。 |
| A2 产出物交付 | 账号内图片、视频和 3D 模型已接通 | 小队本地图片、在线生成、聊天出图、本地视频与程序化 GLB 共用 `artifact_id`。新登录提交的云端 3D 任务持久记录归属，下载使用账号输出目录，状态、历史和素材库导入共用产出物身份。素材存储 13 项、3D 模拟回归 40 项通过。缺少归属记录的旧共享文件保留原访问路径。 |
| A3 用量账本 | 画布预算、缓存统计和 3D 对账已接入 | 「生成数据」显示调用、Token、上游报告的缓存命中和分币种费用。画布输入区设置 Token 与费用上限，委派共享预算。云端 3D 终态按账号和任务号补齐同一笔账，已有费用保留。3D 与账本模拟 58 项通过。已发出的请求可能超额，真实渠道账单待实测。 |
| A4 工具模式 | 画布、流式对话 API 与对话页已接通 | 画布输入区直接选查询、计划、执行或验证。对话页识别 `/ask`、`/plan`、`/execute`、`/verify`，只读轮次跳过派工、生图、生视频以及失败出图降级。保留原命令供历史重发。画布计划可生成待采用草案。通过模式与对话模拟测试。 |
| P1 上下文压缩 | 三种预算、审批续跑和重启隔离已验收 | 超限优先模型摘要，再本地裁剪。启用 Token 上限走本地裁剪。API 可设置 `contextWindowTokens` 与 `maxRounds`。模拟完成 40 次调用和 3 次审批恢复。独立进程在工具派发后退出，重启显示 `run_interrupted`，结果未知且拒绝自动重放。运行存储相关 61 项通过。已展示上游报告的缓存命中，真实渠道缓存收益待测。 |
| P2 记忆 | 事实源已收口，四段预算和双段摘要已接通 | `memory/facts.md` 供人设库、角色卡、自动提炼、中文 FTS5 和召回共用。旧 JSON 在首次整理或更新时导入并备份，支持直接编辑 Markdown 和导出当前 JSON。角色会话每完成十轮更新「重要事实／事情经过」双段摘要，续聊校验同账号同会话的消息来源。角色、记忆、调度及提示词组合 65 项通过，最终变更后重新验证迁移和并发编辑保护两项。日稿合并仍需账号私有的日期与来源记录。 |
| B1 子 Agent | 画布委派续聊及结束已接通 | 委派支持按 ID 或最近子会话续聊。按账号、画布、发起角色和成员保留最近六轮脱敏文本，续聊重核权限。执行模式经批准可以结束指定子会话，并保留记录。 |
| P3 文件任务和 B3 文档解析 | 画布读取、搜索、保存、编辑与移动已接通 | 画布用 `/files "目录"`、JSON 文件名列表、任务三个输入行。可请求新建 Markdown、在已选文本替换唯一片段、或将选中文件移到现有分类。审批直接展示路径、正文或变更内容。小队用 `/派工 处理目录 "绝对路径"`。支持文本、PDF、DOCX、XLSX 和 PPTX。验证审批中的新版文件会保留。 |
| P3 文字助手文件读取 | 已接入同源本机文字对话 | 开启工具调用后用同一三行 `/files` 命令。只暴露所选文件的列表、读取和搜索，角色技能白名单继续生效。会话只保存任务描述。画布、文字助手和小队复用文件指纹及应用私有目录检查。文件、模板、文字助手及小队回归 13 项通过、1 项跳过，真实模型待验收。 |
| P3 受限任务模板 | 固定 JSON 和 CSV 校验已接入 | 在画布执行模式用 `/files` 选文件，审批后复核指纹。JSON 优先使用通过探测的 Windows x64 AppContainer helper，包缺失时使用固定 Python 解析器。CSV 用标准库检查 UTF-8、引号和每行列数，返回行列数或问题行。文件及模板 7 项通过，系统解释器跳过 1 项需打包 helper 的测试。 |
| P3 联网工具 | 公开网页读取、限址快照与预览已接入 | 输入区可直接联网。`/browse https://地址` 下一行写任务，读取明确授权的正文、标题和链接，重定向重核名单。配置 Brave Key 后可请求经审批的搜索。动态页面待实现专用浏览器出站隔离，现有 Playwright 会话可复用生命周期和有界交互，公开 HTTPS 抓取器可复用地址校验。 |
| P3 Windows 执行隔离 | 固定 JSON 的读写、网络和进程回收已验收 | 无网络能力 AppContainer 下，打包 Python 能读取授权样例，受保护文件拒读、样例目录拒写。本机回环与本机私有 IPv4 的 TCP 探针均超时，验证监听器无隔离连接，正常退出及超时均回收实际子进程。互联网、IPv6、UDP 未实测。通用终端需独立验证解释器、挂载和子进程的权限边界。 |
| 完成提示和会话分支 | 首批入口已实现 | 小队运行从活动转为完成时复用 UIKit 提示。历史列表直接点「分支」打开复制的会话，API 支持指定消息作为分支起点。会话后端 5 项、前端 2 组回归通过。 |
| 项目指令、todo、斜杠命令 | 首批入口已实现 | 画布与小队只从显式选中的 `AGENTS.md` 或 `CLAUDE.md` 加载写作和交付格式，复核文件指纹并脱敏。画布接通 `todo_write` 实时步骤清单和四个模式斜杠命令。 |
| P4 工具目录 | 角色 MCP 按需加载已实现 | 角色可用 MCP 超过 20 个时，首轮先提供 `search_tools`。下一轮只加载搜索命中的参数描述，未加载的工具不可调用。已有授权范围、只读模式和审批继续生效。 |
| P4 文字助手 | 主侧栏入口已实现 | 主侧栏「文字助手」复用现有对话、角色、历史及模型选择。默认查询，可直接切换四个工具模式。渠道不可用直接显示错误。文字助手发送和重试限文字工具链。隔离浏览器验证入口和验证模式切换。 |
| P4 插件工具 | 文本工具、卡片、隔离表单、独立页面与固定路由已接入 | `.artnode` 可从画布 AI 插件菜单或「工作流与节点包」预览卡片、表单和独立说明页。`contributions.page` 经本机登录、启用状态和定义哈希校验后渲染转义纯文本。固定 POST 复用文本执行器。8 项 Python 定向测试、2 组前端回归和隔离服务的浏览器 Cookie 鉴权请求通过，页面视觉待验收。 |
| P4 定时调度 | 角色 Cron、书桌投递和文件监听已接通 | 「任务」标签直接新建、暂停、启用、删除与查看结果。Cron 使用创建时 UTC 偏移，遗漏触发合并一次。私有 `jian.md` 由文件监听唤醒，按指纹去重，结果同步到同目录 `exec-log.md`。监听存活时每 5 分钟兜底扫描。角色、记忆和小队调度组合 45 项通过。 |
| B2 受限循环 | 固定次数和自动续写已接入 | `/派工 重复文字 每10分钟 共3次 汇总本周目标` 运行固定轮次。`/派工 自动续写 每10分钟 最多3次 起草并完善本周总结` 允许队长按结构化结果决定是否续写。纯文字运行，限轮次和时间，重复任务、无效回复或执行状态不明确时停止。队列恢复、停止条件模拟通过。 |
| P5 Telegram | 普通文字会话、帮助与小队状态已接入 | 沿用桥接脚本和 `/api/chat/stream`，`--chat` 可按指定私聊续接。两种模式均支持 `/帮助`，小队支持 `/状态` 和 `/状态 任务编号`，仅查询当前私聊受理的任务。2 项模拟测试覆盖断线、重复投递、私聊隔离和陌生任务编号。真实渠道待联调。 |
| 重复功能整合 | 对话、网页工具、摘要、运行查看与定时唤醒已整合 | 四个旧对话地址转向共享工作区，旧浏览器出图历史可经原地址查看。网页正文读取统一为 `web_fetch`。角色续聊将新登记轮次交给后台摘要，早期未登记的历史继续支持回退压缩。画布和小队在「生成数据」共用运行列表及详情，小队详情来自已有状态和步骤。角色和小队的定时唤醒归入同一个后台服务，角色 Cron 和小队限次执行沿用各自的任务记录。定向 Python 回归 54 项，前端回归 3 组通过。 |
| 重复入口的后端接口 | 小队提交、角色编辑和 Tripo 已收口 | 人设库快捷运行与对话页共用 `POST /api/party/stream`，快捷运行保留成员选择、讨论、旧记录和续跑。对话派工继续使用持久队列。人设库和对话页通过 `PUT /api/packs/personas/{name}` 更新模型，同一处校验、仅写提交字段。两处角色卡导入复用同一上传处理。Tripo Studio 和 3D 生成的 Tripo API 共用请求客户端与本机服务，项目更新经同一代理。旧小队接口供游戏工作台、Telegram 项目派工及旧调用方兼容。 |

接口整合验证覆盖旧任务续跑、角色模型保存和无效模型拒绝、角色卡往返、Tripo 项目更新及请求校验。文件派工恢复测试首次遇到 Windows 临时文件替换拒绝，换用独立临时目录复测通过。角色详情的旧装备网格断言仍从 HTML 读取样式，当前样式定义在独立 CSS。未进行付费生成和桌面端联调。

全量路由静态基线仍有历史差异，提取器会遗漏别名路由。桌面侧车装配核对了 93 个必需入口，359 个 HTML、CSS、JS 与源码逐文件一致。Windows x64 NSIS 路径为 `desktop/src-tauri/target/release/bundle/nsis/IsleChain_1.0.0_x64-setup.exe`，SHA-256 为 `208E00B36840E58C7D1D45A5B8163B42A37928FE091C4548741E7310B017EBFF`。上一构建的解包侧车通过本机 HTTP 启动、插件页 Cookie 鉴权和原生 JSON 校验，最终构建直接解包校验了本轮更新的文件边界、会话、记忆和安全提示源码。安装和 WebView2 启动待实机验收。

既有隔离浏览器验收覆盖文字助手模式切换、运行时间线、画布预算与插件菜单、人设库任务和记忆筛选。剩余开发包括动态网页交互、任意命令的生产隔离、增量摘要与日稿合并，以及通用插件代码路由。实际 Unity 编辑器写入、安装后启动、真实模型费用和 Telegram 待实机或真实渠道验收。

### 10.1 核心缺口（必须补，否则已有阶段交付不出去）

| # | 缺口 | HanaAgent 对应 | 开发前的 IsleChain 基线 | 插入位置 | 工期 |
|---|---|---|---|---|---|
| A1 | **统一事件总线** | `hub/event-bus.ts`（202 行）+ `hub/scheduler.ts` | 现在只有 `RunManager.events()` 的**单次运行内**事件，跨运行、跨域（Agent / 插件 / 后台任务 / UI）没有公共出口 | P0 | 0.5 |
| A2 | **产出物交付链** | `lib/session-files/`、`stage_files`、`materialize`、全屏媒体查看器 | `asset_repository.py` 只被 `routers/asset_library.py` 引用；Agent 产出的图片只落盘或给 URL，**没有统一文件身份**，素材库、画布、前端各认一套 | P2 之后、P3 之前 | 1.0 |
| A3 | **用量与成本账本** | 全链路 `usageLedger`（每次 LLM 调用都记账） | `prompt_tokens/completion_tokens` 只在 `core/game_code_candidates.py` 出现，"cost" 15 处全是生成域价格展示，**没有按 Agent / 会话 / 工具汇总的账** | P1 | 0.5 |
| A4 | **工具模式 ASK / PLAN / EXECUTE / VERIFY** | `session-permission-mode.ts` + plan mode | `ToolMode` 只在 `agent_contracts.py`（定义）与 `agent_policy.py`（判定）出现，**全仓没有任何调用方设置它**，永远走默认 `EXECUTE` | P2 | 0.5 |

**为什么这四项是地基**

- **A1**：P4 插件面的"插件贡献工具/页面/路由"必须有事件源才能工作；P0 的"事件双发"如果还按现在的 per-run 回调做，到 P4 要推倒重写。先抽总线，成本 0.5 周，返工省 2 周。
- **A2**：P1 压缩做完、P3 文件工具做完，Agent 能生成也能读写文件了，但**东西交给谁**没定义。你已经有画布、素材库、桌面端、局域网四个消费方，没有文件身份就只能靠路径猜。这条不补，P3 的文件闭环是断的。
- **A3**：创作类工具是**付费**的（生图、生视频、3D），一年下来模型账单和算力账单都远高于聊天。没有账本就没有"本次任务已花 X"的提示，也没有预算熔断。HanaAgent 没这个压力，你有。
- **A4**：`PLAN` 是压缩和审批的最佳搭档——先出方案让用户确认，再执行，能大幅减少"跑了 20 轮才发现方向错"。契约已经写好了，只差把它接进 runtime。

### 10.2 建议补（可裁剪，按取舍决定）

| # | 缺口 | HanaAgent 对应 | 开发前的 IsleChain 基线 | 插入位置 | 工期 |
|---|---|---|---|---|---|
| B1 | **子 Agent（隔离子会话）** | `subagent` / `subagent_reply` / `subagent_close`（`subagent-tool.ts` 900+ 行） | 有小队（`party_engine`）做角色协作，但**没有"脏活丢给子会话、不污染主上下文"**的机制 | P4 | 1.0 |
| B2 | **自主循环 / 闹钟** | `loop-control-tool.ts` + `alarm-service.ts` + `loop-controller.ts` 守恒检查 | `docs/canvas-autoloop-integration.md` 仍是 v0.1 草案，代码里写"未开始实施" | P4 | 1.5 |
| B3 | **文档解析（PDF / Office）** | `lib/document-extract/` | **净缺**：无解析模块、无依赖（详见 §4 P3 勘误） | P3 | 0.5 |

- B1 与压缩是同一件事的两种解法：压缩是"事后瘦身"，子 Agent 是"事先隔离"。上下文一长，后者更稳。
- B2 是"长时间无人值守"的前提。它有独立价值，但与"创作工作台"的关联度低于 A1–A4，建议 P4 再评估。
- B3 只在"用户丢一份 PDF 让我照着做"的场景才需要，可以先只支持 `txt/md/csv/json`。

### 10.3 顺手能补的小件（合计 <1 周）

| 项 | 说明 |
|---|---|
| 项目指令注入 | 你仓库自己有 `AGENTS.md` / `CLAUDE.md`，Agent 却不读；加一个"读工作区指令文件并注入 system"的小步骤 |
| todo / 步骤清单工具 | `agent_runs` 已有 step 记录，但没有给模型一个显式的"列计划、勾完成"的工具，长任务容易跑偏 |
| 完成通知 | `notify` 全仓仅 1 处引用；长任务跑完至少要有托盘/消息提示 |
| 斜杠命令 | 全仓 0 处，纯缺。低成本，高感知 |
| 会话分支 | 有 `archived`（`list_conversations(archived=)`）无 fork；创作场景"从这一步试另一组参数"会用得上 |

### 10.4 明确不写进方案（避免噪音）

日记（`lib/diary`）、经验库（`recall_experience`）、代码审查（`agent-review`）、computer use、5 语言 i18n、PWA/多端联邦、向量记忆。理由统一：与"本地创作工作台"的定位关联度低，或已被现有技能/角色体系覆盖。

### 10.5 工期影响

| 范围 | 增量 | 新的总工期 |
|---|---|---|
| 只补 A1–A4（推荐） | +2.5 人周 | **16.5–20.5 人周** |
| A + B 全补 | +5.5 人周 | **19.5–23.5 人周** |
| A + B3 + 小件 | +4.0 人周 | **18–22 人周** |

推荐 **A1–A4 + B3 + 小件**：把地基补齐，把长任务留到下一轮。单人约 4–5 个月，两人并行 9–11 周。

---

## 11. 修订记录

**实施更新（2026-12-02）**

- 完成状态、实际验证渠道、兼容路径和生产验收缺口集中记录在 §10.0。前文的现状对照和工期是开发前基线。
- 本轮优先复用现有 `ToolGateway`、素材输出目录、小队队列、角色编辑入口和节点包。借鉴 openhanako 固定基线的压缩边界、中文全文检索、子会话及 Windows 沙盒验证。

**v1.3（2026-12-02，功能缺口核查）**

- 新增 §10：4 项核心缺口（事件总线、产出物交付链、用量账本、工具模式）+ 3 项建议项 + 5 项小件。
- 勘误：§4 P3 原写"文件读取自动识别 PDF/Office，复用已有 document_extract"，核查后不成立——该模块与相关依赖均不存在，已改为净新增能力并计入工期。
- 总工期由 14–18 人周更新为 16.5–20.5 人周（推荐范围）。

**v1.2（2026-12-01，记忆专项）**

- 新增 `docs/memory-alignment-spec.md`：记忆子系统完整规格（分层、流水线、双轨内容、FTS5 检索、预算、迁移、判定表）。
- 修正 v1.1 的一处事实错误：IsleChain 已有 `recall_persona_memory`（pinned 全量 + 关键词 top3 + 2400 字符上限），不是"只有 recall_archive"。
- P2 工期由 2–3 人周上调为 3.5–4 人周（补双轨拆分、格式契约、迁移回滚）；总工期 14–18 人周。

**v1.1（2026-12-01，评审修订）**

| # | 评审意见 | 处理 |
|---|---|---|
| 1 | 伪代码绕过 `ToolGateway.execute`；未定义同批剩余调用恢复；未覆盖"已 dispatch、结果未落盘"崩溃 | 主循环改为经 `gateway.execute`；checkpoint 保存 `pending=batch[index:]`；补两条硬约束与三条验收（同批第 2 个挂起、崩溃标 unknown 不重放、校验未被绕过）。**补充**：明确指出 P0 的真实风险是把 `RunRecorder` / `ToolCallStatus` 的旧保护留在旧路径 |
| 2 | 终端降级方案不能作为上线条件 | 拆成 `run_task`（模板白名单，默认开）与 `run_command`（默认关，隔离未通不出现）；系统隔离失败即不开放，工期不再假设降级可交付 |
| 3 | 压缩有总验收无交付阶段 | 单列 P1，排在记忆之前；区分 token 预算 / 512 KiB 请求体 / 审批续跑快照三种上限；40 轮测试改为"40 调用 + 3 审批 + 1 中断"并归入 P1 |
| 4 | 记忆写入源冲突；pinned 与总预算冲突 | `facts.md` 为唯一可写源，`memory.json` 降级为只读导入视图；pinned 独立 500 token 上限、优先级最高、超限可见降级；补两条验收 |
| 5 | 漏掉已有小队文件能力与 Telegram 入口 | 新增 §1.3，对照表三类改为"部分"；`move_files` 复用 `party_files`；P5 由 2 人周降为 1 人周 |

**排期冲突修正**

- P0「行为不变」与「统一事件协议 / 承诺画布外能力」冲突 → P0 仅内部双发，协议统一挪到 P4，并明确 P0 不新增用户可见能力。
- 书桌 30 分钟巡检与「1 分钟内处理」冲突 → 改为 watchdog 监听 + 5 分钟兜底，验收按两种条件分别写。
- 总工期由 9–14 人周重算为 12.5–17 人周（新增压缩阶段与安全审计）。

---

## 12. 一句话提醒

HanaAgent 的 56 万行里，真正决定"像个助理"的只有约 1.5 万行：**压缩、记忆、沙盒、工具目录**。其余 54 万行是 UI、渠道、多语言、插件市场的工程账。

按这个方案，你要补的是这 1.5 万行的等价物，而不是复刻一个 56 万行的项目。
