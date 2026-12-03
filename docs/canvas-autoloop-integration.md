# 画布自治内核（Canvas Autoloop）整合开发文档

## 已内嵌的执行能力

对话生图的 `/派工` 通过 `core/party_engine.py` 调度角色。并发领取规则移植自 AutoLoop `kernel/decide.ts` 的 `claimNext`（提交 `9f3e4a8`，MIT）。同一轮内每位成员串行执行，成员空闲且依赖满足时立即领取下一步。任务和结果继续记录在现有小队运行中。

对话生图的小队派工通过同一任务记录保存队列、状态、审批和产物。调度与退避移植自 AutoLoop 的 `claimNext` 和 `retryLater`，确定性任务接续和一次性审批采用 `finish` 与 `answer` 的处理顺序。小队工具在审批时保存待执行调用和模型上下文，回答后沿用角色、已完成步骤和先前工具结果。

选好小队后可直接发送以下命令。

- `/派工 整理目录 "D:\待整理"` 扫描本机文件夹。审批卡列出每项的源路径和目标路径，点「确认移动」后执行。文件回执显示已移动、跳过、失败和未移动的项目。同名目标保留原件。
- `/派工 @2026-12-01T20:00+08:00 整理目录 "D:\待整理"` 指定带时区的单次开始时间。
- 在任务下一行写 `完成后派工 下一项任务`，同一小队在本轮完成并通过适用的验收后继续。每条链最多接续 8 次。
- `/派工 重复文字 每10分钟 共3次 汇总本周目标` 立即运行第一轮，由队长模型交付文字。上一轮成功后才开始计算下一轮的间隔。间隔可选 1 至 1440 分钟，总次数可选 2 至 9 次。任务可取消，出现失败、空回复或重启后无法确认前一轮结果时停止继续排队。
- `/派工 自动续写 每10分钟 最多3次 起草并完善本周总结` 立即运行第一轮。队长交付本轮文字并决定是否有下一轮，后续轮次收到原始目标和上一轮文字。续写仅处理纯文字，模型提交的下一轮内容不会被解析成派工命令。轮数包含第一轮，单轮最多 120 秒。模型完成、重复任务、返回格式无效、超时或恢复时执行结果未知都会结束该轮续写链。等待中的轮次和执行结果通过小队运行记录恢复。

本机小队可处理指定目录中的资料。把最多八个文件写在第二行，这些文件的限量正文会发给当前对话所选的模型。模型完成后，审批卡显示完整的 Markdown 及目标路径。点击「允许」后，任务在该目录新建 `islechain-result-<任务编号>.md`。

```text
/派工 处理目录 "D:\项目资料"
发送给模型 ["需求.docx", "参考.pdf", "备注.txt"]
汇总需求，列出待确定事项。
```

排队中、执行中和待确认的任务可在任务卡直接点「取消任务」。文件整理会在当前单文件操作结束后停止，并保留已经移动的文件。删除含未结束任务的对话时，先在任务卡取消或等任务结束。断线时点任务卡的「找回任务」可沿用原提交；已收到回执的任务会自动恢复状态查询。

在人设库打开角色详情，点「任务」可创建 Cron 计划或私有书桌投递。Cron 按创建时电脑的时区偏移运行，例如 `0 9 * * 1-5` 在周一到周五上午九点触发。私有书桌任务创建后，在该任务下输入正文并点击「投递」。计划读取最新 `jian.md`，用持久指纹防止重复处理最近 128 份投递。文件监听唤醒调度，并保留定期扫描。结果在原任务下显示，最近 10 条结果同时写入该计划目录的 `exec-log.md`。创建者可直接启停计划。

API 沿用 `POST /api/packs/personas/{name}/schedules` 创建计划，例如 `{"desk_trigger":true,"task":"概括投递内容"}`。通过 `PUT /api/packs/personas/{name}/schedules/{id}/jian` 提交 `{"text":"本次投递正文"}`。

Telegram 桥接支持 `--party-chat` 和小队 ID，直接调用相同队列。发送 `/状态` 查询本私聊最近接收的任务，发送 `/状态 任务编号` 查询该私聊接收的指定任务。回复包含运行状态、已完成步骤数和可用摘要。各模式均可发送 `/帮助` 查看当前用法。文件整理与移动确认在本机工作台操作。

普通文字对话可使用 `--chat`，沿用 `/api/chat/stream` 和现有对话记录。指定已启用的 OpenAI 兼容渠道及其聊天模型。例如，在项目目录用已有 `ISLECHAIN_TELEGRAM_TOKEN` 和 `ISLECHAIN_TOKEN` 环境变量运行：

```powershell
python tools/agent_telegram.py - 123456789 --chat --state telegram-chat.json --provider your-provider --model your-model
```

`123456789` 改为与机器人私聊的 Telegram 聊天 ID。每个机器人、私聊及模型绑定使用单独的状态文件。程序在收到对话 ID 后立即保存，重启后继续同一对话。普通文字模式关闭本地工具。已推进游标的消息在重启后跳过，避免重复提交给模型。

游戏工作台的本机 Codex 执行器采用 AutoLoop 的 Windows 桌面 CLI 查找和会话续接参数，源码已移植到 `core/game_studio_sessions.py`。游戏工作台仍通过原有任务记录和工程副本启动 Codex。启动脚本内直接复制了 AutoLoop 的 Codex 完成判定源码，移除了 TypeScript 类型声明。启动脚本和 [MIT 许可](../tools/game-runtime/LICENSE.agent-autoloop.txt) 随工作台运行文件分发。

> 状态：设计草案 v0.1 · 2026-11-25 · 待主人确认后进入 P0
> 依据：参考 [agent-autoloop](https://github.com/KKKKhazix/agent-autoloop) 的架构思想，下文描述画布编排草案
> 参考工程已克隆到 `H:/AI-Tools/agent-autoloop`（只读参考，不改动、不被 islechain import）
> 适用范围：`H:/AI-Tools/islechain` 画布与 AI 助手链路

---

## 1. 背景与目标

### 1.1 要解决的问题

当前画布里的 AI 助手是「人守着用」：

- `core/canvas_agent.py` 的 `settle_job()` 用 1250 秒长轮询等后台任务，Agent 工具循环和连接一直挂着；
- AI 给出的 `canvas_propose_workflow` 方案只在前端内存里（`static/js/canvas-agent.js` 的 `candidate`），页面一关就没了；
- 用户点「采用到画布」后流程结束，**没有「采用后接着干完剩余步骤」的闭环**；
- `routers/canvas_tasks.py` 的任务存在进程内存字典 `_main.CANVAS_TASKS`，服务重启即丢；
- 任务中断没有统一恢复入口，只有 `core/game_development_tasks.py` 局部实现了「不自动重放付费调用」。

一句话：**AI 能出方案，但不能自己把一件事跟到底。**

### 1.2 目标（可验收）

| 编号 | 目标 | 验收方式 |
|---|---|---|
| G1 | 关页面 / 锁屏后 AI 继续干活 | 关闭浏览器 10 分钟，回来结果已在画布上 |
| G2 | 等拍板时零消耗 | 挂起 1 小时，进程无 Agent 调用、无 Token 增量 |
| G3 | 拍板后自动续接 | 点「采用/回答」后 AI 接着干完，不重做已完成步骤 |
| G4 | 重启不丢、不重放 | 强杀服务重启后任务继续，已确认的付费调用不重复 |
| G5 | 可追溯 | 一条命令/一个侧栏面板能看到某轮为什么跑、改了什么 |
| G6 | 无限套娃熔断 | 事件派生超过 8 层自动停并提醒 |

### 1.3 非目标（明确不做）

- 不接 agent-autoloop 的 MCP / HTTP 接口，不装它的 Node 运行时；
- 不把画布 JSON 改成事件溯源存储（**双写**：画布 JSON 仍是展示真相，事实日志是流程真相）；
- 不改现有 `PROPOSAL_SCHEMA` 的校验规则，只在其上追加事实类型；
- 不做云端中台、多机 Worker、飞书/钉钉通道（卡片先落在画布侧栏，通道留作后续策略缝）。

---

## 2. 参考架构拆解

### 2.1 四个机制

| 机制 | 原项目做法 | 本项目采用方式 |
|---|---|---|
| 挂起零消耗 | 等拍板时进程退出，状态存 DB | Agent 跑完一轮写 `ask` fact 后结束本轮；不保留长轮询 |
| 事件溯源 | 只追加事实日志 + 状态投影，同事务落盘 | 每画布一份 `facts.jsonl`，状态由投影函数算出 |
| 指令数据分离 | 外部文字只作资料文件，不拼提示词 | 生成结果 / Issue 正文写入资料文件，prompt 只带校验过的 id/类型/链接 |
| 跳数熔断 | 类 TTL，派生事件层数累加，超 8 停 | `fact.hop` 随派生累加，**人工回答和定时复查都不清零** |

### 2.2 为什么不直接搬代码

技术栈对齐是复用铁律的第一判据：agent-autoloop 是 **TypeScript / Node 24**，islechain 是 **Python 3.10 + FastAPI**。跨栈照搬等于「看着源码重写一遍」，正好违背复用原则。

正确做法：**只搬四个设计思想和协议形状，用 Python 落在 islechain 自己的 `core/` 分层里**，复用现有 `json_store`、`user_paths`、`game_development_tasks` 的锁与恢复机制。

### 2.3 本地参考工程的源码锚点（P0 对照用）

| 想核对什么 | 看哪个文件 | 关键结论 |
|---|---|---|
| 事实日志如何追加 | `agent-autoloop/kernel/store.ts` | 只有此模块可 append；日志与投影同事务落盘 |
| 跳数熔断 | `agent-autoloop/kernel/decide.ts` | `MAX_HOPS = 8`，`event.hops > 8` 只记录不派活；`card.answered` 事件沿用原 hops |
| 卡片类型 | `agent-autoloop/kernel/query.ts` / `card-page.ts` | `kind` 只有 `ask` / `notice`；`later` 是任务输出里的定时项，不是卡片类型 |
| 规则形状 | `agent-autoloop/kernel/rules.ts` | `when / to / cwd / skill / parallel / maxActive`；`tell` 控制通知策略 |
| 定时计算 | `agent-autoloop/kernel/cron.ts` | 五段 cron + `latestBefore()` 补算休眠期欠的运行；`timer.due` 事件在 `decide.ts` 里生成，`hops` 继承不清零 |
| 协议校验 | `agent-autoloop/protocol/validate.ts` | `later` 项带 `key + at + about` 或 `cancel:true`，最多 10 项 |

> 本地副本 commit：`9f3e4a8`（2026-11-25）。后续若要对照更新版本，先在 `H:/AI-Tools/agent-autoloop` 里 `git pull`，再回来更新本节锚点。

---

## 3. 现状盘点

### 3.1 已有零件（约 60%）

| 已有能力 | 文件 | 可复用点 |
|---|---|---|
| 有界工具循环 | `core/canvas_agent.py` → `run_model()` | 轮次上限 24、工具调用上限 8、512KiB 上下文上限、`invalid_json_counts` 防重复 |
| 严格方案校验 | `core/canvas_agent.py` → `validate_proposal()` | 节点/连线/端口绑定/环检测/schema 校验全已实现，**直接当守门员** |
| 后台任务 + 锁 | `core/game_development_tasks.py` | OS 文件锁、`cursor`/`events`、`recover()`、`paused/interrupted`、**不自动重放付费调用** |
| 原子写入 | `core/game_projects.py` → `atomic_write()`、`core/json_store.py` | 事实日志落盘用 |
| 用户数据路径 | `core/user_paths.py` → `user_data_dir()` | 事实日志/规则/卡片存储位置 |
| 拍板 UI 雏形 | `static/js/canvas-agent.js` → `proposalBlock()` | 「采用到画布」按钮、SSE 事件流、方案预览 |
| 工具池 | `core/mcp_tools.py` → `tool_pool()` | 只读/风险分级/授权回调已有 |

### 3.2 四个差距

| 差距 | 现状 | 改造方向 |
|---|---|---|
| D1 挂起不退出 | `settle_job()` 1250 秒轮询 | 改成「写 fact → 结束本轮」，复查走新事件 |
| D2 无持久化 | 方案在前端 `candidate`，任务在内存字典 | 事实日志落盘，前端只做投影渲染 |
| D3 无续接闭环 | 采用后流程结束 | 追加 `answer` fact → 内核重建会话 → 下一轮 |
| D4 无跨轮熔断 | `MAX_TOOL_ROUNDS=24` 只管轮内 | 新增 `hop` 字段，跨轮累加 |

### 3.3 关键代码锚点

| 位置 | 函数 / 变量 | 改造动作 |
|---|---|---|
| `core/canvas_agent.py:55` | `settle_job()` | 增加 `detach=True` 分支：写 `later` fact 并立即返回，不轮询 |
| `core/canvas_agent.py:325` | `run_model()` | 结束时把 `trace`/`usage`/`proposal` 交给内核兑现成 fact；不改工具循环本身 |
| `core/canvas_agent.py:627` | `run_agent()` | 接收 `context_file` 而非长 `history`，实现指令数据分离 |
| `core/canvas_agent.py:80` | `validate_proposal()` | 保持不动，作为事实写入前的唯一守门员 |
| `routers/canvas_tasks.py:81` | `_main.CANVAS_TASKS` | 不删除（兼容旧调用），新链路走内核投影 |
| `static/js/canvas-agent.js` | `proposalBlock()` / `apply()` | 卡片从「一次性前端对象」改为「投影出的待办卡」 |

---

## 4. 架构设计

### 4.1 分层与依赖方向（只允许向下）

```
static/js/canvas-agent.js         画布 UI：节点 / 侧栏卡片 / 采用按钮
        ↓ 只读投影 + 写 answer fact
routers/canvas_autoloop.py        接口层：SSE 流、卡片回答、why 查询
        ↓
core/autoloop/engine.py           编排：一轮的生命周期、调度、熔断
        ↓                    ↓                    ↓
core/autoloop/cards.py     core/autoloop/projection.py   core/autoloop/rules.py
        ↓                    ↓                    ↓
core/autoloop/fact_log.py         事实日志（append-only + 读）
        ↓
core/user_paths.py / core/json_store.py / 标准库
```

**硬约束**：`core/autoloop/` 不改 `core/canvas_agent.py` 内部逻辑，只调用它；不 import 任何 `routers/`；模块间通信只经 `engine.py`。

### 4.2 一轮完整时序

```
1. 触发   规则命中 / 用户消息 / 生成任务完成 → engine.append(event fact, hop=0)
2. 派活   engine 读规则，选出 agent + cwd + skill，写 dispatch fact
3. 跑一轮 run_agent(..., context_file) → {text, proposal, asks, trace, usage}
4. 兑现   engine 把结果写成 facts：tool / proposal / ask / usage
5. 退出   本轮结束，进程不再持有等待（G2）
6. 拍板   用户在画布卡片点「采用/回答」→ 写 answer fact（hop 不变）
7. 续接   engine 从日志重建会话 → 回到 2，hop+1
8. 熔断   hop > 8 → 只写 stopped fact + 卡片提醒，不再派活
```

---

## 5. 契约先行（P0 冻结，之后只加不改）

### 5.1 fact schema

```jsonc
{
  "seq": 42,                    // 单调递增，原子分配
  "type": "event|dispatch|tool|proposal|ask|answer|notice|later|usage|stopped",
  "canvasId": "0"*32,
  "owner": "username",
  "ts": 1764000000.0,
  "hop": 0,                     // 跨轮累加；answer/later 不清零
  "payload": {}                 // 类型决定形状，见 protocol.py
}
```

### 5.2 card schema

```jsonc
{
  "id": "card_xxx",
  "kind": "ask|notice",         // 与参考工程一致，只有这两种卡片类型
  "title": "怎么发货？",
  "text": "两种方式今天都能发出。",
  "options": ["快递", "自提"],   // notice 无按钮；ask 必填
  "key": "shipping",            // 幂等键：同 key 的 open 卡片不重复问
  // 注：later 不是卡片类型，它是 fact 类型（定时复查事件），
  //     到期由 rules.py 扫描后写 event fact 触发新一轮，原工程亦如此
  "factSeq": 41,                // 由哪条 fact 产生
  "status": "open|answered|resolved|cancelled"
}
```

### 5.3 runner protocol

```python
class TurnResult(BaseModel):
    text: str
    proposal: dict | None            # 必须过 validate_proposal
    asks: list[dict]                 # 卡片草稿
    trace: list[dict]
    usage: dict
    session: dict                    # 可序列化的续接句柄

async def run_turn(prompt: str, context_file: Path, session: dict | None) -> TurnResult: ...
```

### 5.4 rule schema

```jsonc
{
  "name": "每日素材整理",
  "when": {"cron": "0 9 * * *"},     // 或 {"source": "canvas.task.done"}
  "to": "canvas-agent",
  "cwd": "H:/AI-Tools/islechain",
  "skill": "docs/autoloop-skills/material-tidy.md",
  "parallel": 1,
  "maxActive": 1
}
```

### 5.5 演进缝（八条硬约束）

| 缝 | 做法 |
|---|---|
| 配置缝 | 阈值（hop 上限、轮次、超时）进 `config.json`，三级覆盖：默认 / 用户 / 画布 |
| 策略缝 | `projection` 与 `rules` 走接口 + 注册表，可换实现 |
| 接口缝 | `engine` 只依赖 `Runner` Protocol，不 import 具体 Agent |
| 数据缝 | fact / card 类型注册表驱动，禁 `if type == ...` 长龙 |
| 版本化 | `protocolVersion` 只加不改，弃用走 deprecation |
| Feature Flag | `autoloop.enabled` 默认关，按画布灰度 |
| 多实例 | `canvasId` 天然隔离，默认支持 |
| 性能 | 计时埋点 + `tests/bench/`，预算进配置 |

---

## 6. 目录与文件分层

| 文件 | 职责 | 行数预算 |
|---|---|---|
| `core/autoloop/__init__.py` | 导出公共接口 | < 20 |
| `core/autoloop/protocol.py` | fact / card / rule schema 与常量 | ≤ 200 |
| `core/autoloop/fact_log.py` | append-only 写入、按 seq 读、原子分配 | ≤ 200 |
| `core/autoloop/projection.py` | 从事实算「画布待办 + 卡片 + 会话」 | ≤ 280 |
| `core/autoloop/cards.py` | 卡片生命周期、幂等键、回答落 fact | ≤ 200 |
| `core/autoloop/rules.py` | 规则匹配、cron、并发控制 | ≤ 250 |
| `core/autoloop/runner.py` | `Runner` Protocol + 现有 `run_agent` 适配器 | ≤ 250 |
| `core/autoloop/engine.py` | 一轮生命周期编排、hop 熔断 | ≤ 300 |
| `routers/canvas_autoloop.py` | SSE / 回答 / why / 规则管理接口 | ≤ 250 |
| `docs/autoloop-skills/*.md` | 任务手册（数据，不是代码） | 不限 |

**红线**：单文件 ≤300 行、类 ≤200、函数 ≤50。超限按职责 / 流程步骤拆分，不建 `utils.py` 垃圾桶。

---

## 7. 四机制详细设计

### 7.1 挂起零消耗

- `settle_job(read, value, event, detach=False)`：`detach=True` 时写 `{type:"later", payload:{jobId, dueAt, hop}}` 后立即返回；
- 到期由 `rules.py` 的 cron/due 扫描发新 `event fact`，`hop` 保持累加；
- 禁止在 `run_agent` 内部 `await` 超过单轮预算；单轮 `asyncio.timeout(600)` 已是硬上限，保持不变。

### 7.2 事件溯源

- 存储：`user_data_dir()/autoloop/<canvas_id>/facts.jsonl`，每行一条 fact，`atomic_write` 追加；
- 写入顺序：先落盘再发 SSE，断电最多丢一条未确认通知，不丢已确认事实；
- 投影：`projection.project(facts) -> {cards, pendingRuns, sessions, stats}`，纯函数、无 IO、可缓存；
- 格式变更：从日志重建，不写迁移脚本；
- `why <seq>`：返回该 fact 的触发链、规则版本、回执。

### 7.3 指令数据分离

- 外部文字（工具输出、Issue 标题/正文、生成结果）写入 `contexts/<seq>.md`；
- prompt 只带：校验过的节点 id、节点类型、资料文件绝对路径、问题摘要；
- 事件里出现 `cwd` / `agent` / `access` 字段直接拒收（422）；
- 复用 `validate_proposal()` 作为事实写入前的最后一道校验，不改变其语义。

### 7.4 跳数熔断

- 每条 fact 带 `hop`；Agent 派生事件 `hop = parent.hop + 1`；
- `answer` 与 `later` **不清零**（这是与原项目的关键一致点）；
- `hop > MAX_HOP(8)` → 写 `stopped` fact + 卡片，不再派活；Agent 自己改不了 hop；
- `MAX_HOP` 进配置缝。

---

## 8. 分阶段实施

| 阶段 | 交付 | 验收 | 风险 |
|---|---|---|---|
| **P0 契约** | 4 份 schema + 契约测试 + Feature Flag | `tests/contract/autoloop/` 全绿，生产行为零变化 | 低 |
| **P1 事实日志** | `fact_log.py` + `projection.py` + `why` 接口 | 强杀 100 次，已确认事实不丢 | 中 |
| **P2 卡片** | `cards.py` + **静态 HTML 展示稿** | 主人确认展示稿后才写生产 UI | 低 |
| **P3 单轮续接** | `runner.py` + `engine.py` + `settle_job(detach)` | G1/G2/G3 全部满足 | 高 |
| **P4 规则熔断** | `rules.py` + cron + hop 熔断 | G5/G6 满足 | 中 |

**P2 的 UI 门禁**：遵守 [UI 规范第 7 节](ui-design-rules.md)。未确认的新设计先展示；仅请求原型不等于授权业务开发。已有实施授权且设计已确认时直接推进，不重复申请开发确认。

---

## 9. 测试策略

```
tests/
├── unit/autoloop/                   纯内存，禁 DB / 网络 / UI
│   ├── test_fact_log.py             追加/读取/seq 分配
│   ├── test_projection.py           投影纯函数
│   ├── test_cards.py                幂等键/状态机
│   ├── test_rules.py                匹配/cron
│   └── test_engine.py               hop 熔断
├── integration/autoloop/            真内核 + 临时目录
│   ├── test_runner_roundtrip.py     单轮 → fact → 续接
│   └── test_restart_recovery.py     强杀恢复、不重放
├── contract/autoloop/
│   └── test_protocol.py             schema 版本兼容
├── bench/autoloop/
│   └── bench_projection.py          10 万条 fact 投影耗时
└── fixtures/autoloop/               固定样本，git 跟踪
```

- 命名：`<被测模块>.test.py` 对应 `core/autoloop/<模块>.py`，一对一可反查；
- 假实现放 `tests/helpers/fakes/`（`FakeRunner` / `FakeClock`），优先于 mock 库；
- 禁 `tests/` 与 `core/` 互相 import；
- `scratch/<日期>_<主题>/` 放探查脚本，用完即删，禁止被 `core/` import。

---

## 10. 风险与边界

| 风险 | 缓解 |
|---|---|
| 双写不一致（画布 JSON vs 事实日志） | 画布 JSON 仍是展示真相；事实日志只记「意图 + 回执」，冲突时以画布为准并记录 `stale` fact |
| 付费调用重放 | 事实写入先落盘再发起调用；`runner` 收 `started: true` 后才认为在途 |
| 并发写同一画布 | 复用 `game_development_tasks.project_lock()` 的 OS 排他锁 |
| 凭据泄露 | 事件只带资料文件路径，密钥留在节点面板绑定，不进事实日志 |
| 旧画布兼容 | 无 `facts.jsonl` 的画布按空日志处理，行为与今天一致 |
| Token 失控 | `MAX_TOOL_ROUNDS=24` + `MAX_HOP=8` 双层上限，埋点统计每轮 Token |

---

## 11. 开放问题（需主人拍板）

1. 卡片落点：只进画布侧栏，还是同时发桌面通知？（建议先只进侧栏）
2. `facts.jsonl` 是否随画布备份一起打包？（建议是，`pack-exclude.txt` 不排除）
3. 定时规则的配置入口：放现有「设置」页，还是独立 JSON 文件？（建议先 JSON 文件，UI 后补）
4. P3 的 Agent 复用现有 LLM 渠道，还是允许用 CLI Agent（Codex / Claude Code）跑长任务？（建议先复用现有 LLM 渠道，CLI 留接口缝）
5. 是否允许 AI 自主「采用」方案？（建议不允许，拍板必须人工）

---

## 12. 验收清单

- [ ] 四个 schema 冻结并有契约测试
- [ ] `core/autoloop/` 每个文件 ≤300 行
- [ ] `CODEMAP.md` 已同步新增条目
- [ ] P2 静态展示稿经主人确认
- [ ] G1–G6 六项逐条实测通过
- [ ] `tests/` 分层镜像、无临时文件混入 `core/`
- [ ] 回滚开关 `autoloop.enabled=false` 时行为与改造前一致
