# 对齐 openhanako：1–6 项开发文档

## 背景

islechain 的对话侧已经具备文件读写、终端、网页抓取、记忆、全局规则、角色设定、模型渠道、MCP 开关，写操作统一走审批。与 `H:\AI-Tools\openhanako` 相比，剩下的差距集中在**会话生命周期**和**扩展层**。本文覆盖 6 项，按建议实施顺序排列。

| # | 能力 | 对应 openhanako | 优先级 | 预估 |
|---|------|-----------------|--------|------|
| 1 | 长会话压缩 | `session-compactor.ts` / `session-compaction-runtime.ts` | P0 | 2–3 天 |
| 2 | 文件检查点与撤销 | `data-epoch-checkpoint-provider.ts` / `data-epoch-restore.ts` | P0 | 2 天 |
| 3 | 会话分支 | `session-branch-head.ts` | P2 | 1 天 |
| 4 | 定时任务 | `automation-tool.ts` / `studio-cron-service.ts` | P1 | 2 天 |
| 5 | 浏览器与电脑操作 | `browser-tool.ts` / `computer-use-tool.ts` | P3 | 3 天起 |
| 6 | 通知与产物暂存 | `notify-tool.ts` / `output-file-tool.ts` / `show-card-tool.ts` | P2 | 1 天 |

依赖关系：1 与 2 互相独立；3 依赖会话存储结构（已有）；4 复用现有 `agent_schedule`；5 建议走 MCP 而不是自研；6 可随时插入。

---

## 1. 长会话压缩

### 现状

- `core/agent_context.py` 只有 `compact_tool_history()`：把早期工具结果替换成 `[早期工具结果摘要…]`，不动用户和助手的对话正文。
- `core/agent_runtime.py` 用 `context_limit = min(MAX_TOOL_CONTEXT_BYTES, context_window_tokens…)` 硬截断，超出部分直接丢。
- 会话以 `messages` 数组存在 `conversations`（`main.save_conversation`），没有摘要字段。

结果是：聊到几十轮后，早期约定会被静默丢弃，模型开始自相矛盾。

### 目标

- 超过阈值时，把「较早的对话」压成一条结构化摘要，保留最近 N 轮原文。
- 摘要落盘、可查看、可关闭；压缩过程不打断当前回复。

### 设计

1. **触发条件**（满足任一）：
   - 消息条数 > 40；
   - 估算 token > 模型上下文窗口的 60%；
   - 用户手动点「压缩上下文」。
   两次压缩之间至少间隔 6 轮，避免每轮都调用模型。
2. **保留策略**：
   - 保留最近 8 轮原文（可配置 `keep_turns`）；
   - 保留第一条用户消息（任务目标）；
   - 已被 `compact_tool_history` 处理过的工具结果直接丢弃，不再进摘要。
3. **摘要结构**（写进 `conversation['summary']`）：
   ```json
   {
     "text": "目标/已完成/未决/关键约束/涉及文件",
     "through_turn": 32,
     "created_at": "2026-12-02T10:00:00",
     "model": "freeapi/…",
     "tokens_before": 48000,
     "tokens_after": 12000
   }
   ```
4. **注入方式**：`messages` 组装时，把摘要作为一条 `system` 消息插在系统提示之后、最近 8 轮之前，抬头 `【早期对话摘要（原文已压缩）】`。
5. **渠道**：复用 `ability_packs.memory_channel_candidates()` 的逐个回退逻辑，失败时保留原文、只记健康状态，不影响本轮回复。
6. **手动入口**：会话菜单「压缩上下文」，走 `POST /api/chat/conversations/{id}/compact`。

### 改动文件

- `core/session_compactor.py`（新增）：`should_compact()`、`build_summary_prompt()`、`compact_conversation()`。
- `routers/chat.py`：组装 messages 前调用 `apply_summary()`；新增压缩路由。
- `main.py`：`load_conversation/save_conversation` 已能存任意字段，无需改结构。
- 前端：会话头部加「压缩上下文」，显示当前摘要条数与最后压缩时间。

### 验收

- 造 60 轮会话，触发一次压缩，`tokens_before/after` 有记录，最近 8 轮原文完整。
- 压缩后再聊 5 轮，模型仍能引用第 1 轮的目标（摘要里保留）。
- 渠道全部不可用时：不写摘要、不报错、健康文件记一条失败。

### 风险

摘要会丢细节，所以必须保留「原文仍在磁盘」的事实，并在 UI 提供「查看原始消息」。默认开启，设置里可关。

---

## 2. 文件检查点与撤销

### 现状

`fs_write` / `fs_edit` 写前只弹审批，写错无法回滚；只能靠项目自己的 git。

### 目标

每次由 AI 触发的文件写入都留一份快照，支持按次撤销；人工编辑不受影响。

### 设计

1. **快照目录**：`%APPDATA%\islechain\checkpoints\<owner>\<yyyyMMdd>\<run_id>\`，每条记录：
   ```json
   {"path": "src/app.py", "existed": true, "backup": "0001.bak", "at": "…", "tool": "fs_write", "run_id": "…"}
   ```
2. **写入流程**（`core/workspace_files.py` 的 `write_file/edit_file` 内）：
   - 目标存在 → 复制到快照目录；
   - 目标不存在 → 记 `existed: false`，撤销时删除该文件；
   - 单文件上限 2MB，超出只记元数据不备份并标注 `skipped`。
3. **撤销**：`fs_undo(path=None, steps=1)` 工具 + `POST /api/packs/workspace/undo`：
   - 指定 `path` 撤销该文件最近一次；
   - 不指定则回滚当前 run 的全部写入（逆序）。
   撤销本身也走审批。
4. **保留策略**：按天保留 7 天、总量 500MB，后台随记忆任务一起清理；固定（pinned）的 run 不清理。
5. **UI**：设置里「最近的文件改动」列表（时间 / 路径 / 工具 / 撤销按钮）。

### 改动文件

- `core/workspace_files.py`：新增 `_checkpoint()`、`undo()`。
- `core/checkpoints.py`（新增）：快照目录、清单读写、清理。
- `core/agent_runtime.py`：注册 `fs_undo`，审批白名单加它。
- `routers/ability_packs.py`：撤销接口。
- 前端：改动列表 + 撤销按钮。

### 验收

- `fs_write` 覆盖已有文件 → 撤销后内容逐字节一致。
- 新建文件后撤销 → 文件被删除。
- 连续两次写同一文件 → 撤销一次回到中间态，再撤一次回到最初。
- 超过 2MB 的文件写入 → 记录 `skipped`，撤销给出明确提示。

### 风险

快照会占磁盘，必须有上限；撤销只覆盖 AI 写入，不接管用户的编辑器保存。

---

## 3. 会话分支

### 现状

`conversation` 是 `messages` 数组，一个 id 一条线；想换方案只能新开会话，上下文全丢。

### 目标

从任意一轮分叉出新会话，原会话不动，新会话继承该轮之前的全部上下文。

### 设计

1. **数据**：新会话复制 `messages[:index+1]`，新增字段：
   ```json
   {"parent_id": "旧会话 id", "branch_at": 12, "branch_title": "…"}
   ```
2. **接口**：`POST /api/chat/conversations/{id}/branch`，body `{message_index, title?}`；返回新会话。
3. **UI**：每条消息悬浮「从这里分支」；分支后自动切到新会话并提示。
4. **摘要**：如果原会话有 `summary` 且 `through_turn <= message_index`，一并复制。
5. **限制**：最多 5 层分支；分支不复制「已归档」状态。

### 改动文件

- `routers/chat.py`：分支路由。
- `main.py`：`clone_conversation()`（若无）。
- 前端：消息操作 + 会话列表标记 `↳`。

### 验收

- 从第 10 轮分支，新会话 10 条消息 + 1 条摘要，原会话消息数不变。
- 分支里继续对话不影响原会话。
- 分支链在列表里能看出层级。

### 风险

低。主要是会话列表会变长，需要按 `parent_id` 折叠展示。

---

## 4. 定时任务

### 现状

`core/agent_schedule.py` 已有 cron 解析与调度，但只服务记忆提炼（`auto_summarize_accounts`、`distill_*`），用户无法创建。

### 目标

用户可以说「每天早上 9 点把 X 汇总发我」，AI 创建可管理的定时任务。

### 设计

1. **存储**：`ability-library/schedules.json`：
   ```json
   {"id": "sch-01", "title": "每日汇总", "cron": "0 9 * * *", "timezone": "Asia/Shanghai",
    "persona_id": "game:…", "prompt": "…", "enabled": true, "last_run": "", "last_status": ""}
   ```
2. **工具**：`schedule_create(title, cron, prompt, persona_id?)`、`schedule_list()`、`schedule_delete(id)`、`schedule_toggle(id, enabled)`；创建/删除/开关走审批，且要求主控会话。
3. **执行**：复用 `agent_schedule` 的调度循环，触发时以对应角色起一次无头会话，产物写到 `ability-library/schedules/<id>/<date>/`，结果通过第 6 项的通知推送。
4. **并发与失败**：同一任务不并发；连续失败 3 次自动停用并记 `last_status`。
5. **校验**：cron 用 `croniter` 校验（已是依赖），时区默认 `Asia/Shanghai`，只允许 5 段表达式。

### 改动文件

- `core/schedules.py`（新增）：存储、执行、状态。
- `core/agent_schedule.py`：循环里挂 `run_due_schedules()`。
- `core/persona_runtime.py`：4 个工具声明。
- `core/agent_runtime.py`：工具分发与审批。
- 前端：设置页「计划任务」列表（可停用/删除/看上次结果）。

### 验收

- 创建 `*/1 * * * *` 任务，1 分钟内执行一次，状态与产物正确。
- 非法 cron 被拒并给出原因。
- 停用后不再触发；连续失败 3 次自动停用。

### 风险

后台任务会消耗模型额度，需要「每日最多触发次数」上限（建议 50）与明显的停用入口。

---

## 5. 浏览器与电脑操作

### 现状

只把 `browserUrls` 的内容抓进上下文，不能点击、输入、截图。

### 目标

能打开页面、读取可见内容、点击、填表、截图；高风险动作逐步确认。

### 设计（优先接 MCP，不自研）

1. **首选**：接 `chrome-devtools` / `playwright` MCP 服务，内置工具只做代理：
   - `browser_open(url)`、`browser_snapshot()`（可访问性树/可见文本）、`browser_click(selector)`、`browser_type(selector, text)`、`browser_screenshot()`。
   - 截图落 `ability-library/browser/<run>/shot-01.png`，返回 `preview_page` 同款链接。
2. **权限**：`browser_*` 只在完全访问档位出现；`click/type` 每次审批，`open/snapshot/screenshot` 只读。
3. **人工接管**：遇到登录、验证码、二次验证，工具返回 `needs_user: true` 与说明，由用户在浏览器里完成，AI 只等待并重试 `snapshot`。
4. **不做**：系统级鼠标键盘（computer-use）先不碰，跨应用坐标操作风险与维护成本都高；确有需要时再接独立 MCP。

### 改动文件

- `core/browser_tools.py`（新增，MCP 代理 + 截图落盘）。
- `core/persona_runtime.py` / `core/agent_runtime.py`：工具声明、分发、审批。
- 前端：截图缩略图 + 「需要你接管」提示条。

### 验收

- 打开本地 `http://127.0.0.1:7000/static/app/skill-library.html`，snapshot 能拿到关键文案。
- 点击一个按钮后 snapshot 反映状态变化。
- 截图能在预览页打开。

### 风险

登录态与凭据不能进模型上下文；页面内容当不可信输入，工具结果统一标 `untrusted`。

---

## 6. 通知与产物暂存

### 现状

任务完成只能靠用户回到页面看；产物只能给链接。

### 目标

- AI 能主动发一条通知（系统通知 / 页面内提醒）；
- 产物统一收进一个可交付目录，并返回可点击链接。

### 设计

1. **`notify(title, body)`**：优先 Web 端通知（页面 Notification API），失败回落页面内 toast + 通知中心列表；桌面端后续再接 Windows Toast。需审批一次（防打扰）。
2. **`stage_file(path, name?)`**：把工作目录里的文件复制到 `ability-library/outputs/<date>/`，返回 `preview_page` 链接与绝对路径；同名自动加序号，单文件 20MB 上限。
3. **通知中心**：`ability-library/notifications.json` 保留最近 200 条，页面右上角铃铛展示未读。
4. **与定时任务联动**：第 4 项执行完自动 `notify`，正文带产物链接。

### 改动文件

- `core/notify.py`（新增）：写入通知、Web Push 复用现有 SSE。
- `core/workspace_files.py`：`stage_file`。
- `routers/ability_packs.py`：通知列表接口。
- 前端：铃铛 + 通知面板。

### 验收

- 触发 `notify` 后页面出现一条未读通知，刷新仍在。
- `stage_file` 后返回的链接可直接打开，原文件不变。
- 通知超过 200 条时最旧的被清理。

### 风险

通知是打扰性能力，必须限频（每分钟 3 条）并允许用户一键关闭。

---

## 测试与验收总表

| 项 | 单测 | 端到端 |
|----|------|--------|
| 1 压缩 | 触发条件、保留轮数、渠道失败降级 | 60 轮会话压缩后继续对话 |
| 2 检查点 | 覆盖/新建/连续写的撤销、超限跳过 | 页面列表撤销一次写入 |
| 3 分支 | 复制边界、摘要继承、层级限制 | 分支后继续对话互不影响 |
| 4 定时 | cron 校验、并发保护、失败停用 | 1 分钟任务真实触发 |
| 5 浏览器 | 工具参数校验、截图落盘 | 打开本地页 → 点击 → 截图 |
| 6 通知 | 限频、200 条清理、暂存重名 | 通知出现且可点开产物 |

## 建议排期

1. 第 1、2 项（P0，直接影响长任务可靠性）
2. 第 4、6 项（P1–P2，后台任务闭环需要通知）
3. 第 3 项（P2，成本低，随时可插）
4. 第 5 项（P3，先接 MCP 验证，再决定是否自研）

## 附：涉及的主要文件

- `core/session_compactor.py`（新）、`routers/chat.py`
- `core/checkpoints.py`（新）、`core/workspace_files.py`
- `core/schedules.py`（新）、`core/agent_schedule.py`
- `core/browser_tools.py`（新）、`core/persona_runtime.py`、`core/agent_runtime.py`
- `core/notify.py`（新）、`routers/ability_packs.py`
- 前端：`static/app/skill-library.html`、`static/js/canvas-agent.js`
