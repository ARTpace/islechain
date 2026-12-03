# islechain 对齐 openhanako：六项能力开发文档

| 项目 | 内容 |
| --- | --- |
| 文档版本 | v1.0（2026-12-02） |
| 适用代码 | `H:\AI-Tools\islechain`，服务 `http://127.0.0.1:7000` |
| 范围 | 对齐清单 1–6 的全部实现、真实界面验收、审批分级，以及剩余缺口盘点 |
| 关联文档 | `alignment-gaps-1-6.md`（后端方案）、`alignment-gaps-1-6-frontend.md`（前端落点）、`capability-invocation-development.md` §44–§51（逐次实现记录） |

六项排期 `1 → 6 → 2 → 4 → 3 → 5` 已全部实现、通过测试并上线；本文档是这一批工作的完整开发说明：设计取舍、数据结构、接口、前端落点、边界条件和验收结论都在这里，§44–§51 只作为过程记录保留。

---

## 1. 目标与已确定的决策

对齐目标不是"功能同名"，而是三件事同时成立：

1. **能干活**：模型真的能通过工具完成操作，而不是只在界面上摆一个按钮。
2. **不烦人**：高频低危操作不逐次弹审批，高危操作一次都不放过。
3. **可回退**：任何写操作都有快照、有历史、能撤销。

排期与用户拍板的决策：

| 序号 | 能力 | 排期位次 | 状态 |
| --- | --- | --- | --- |
| 1 | 长会话压缩 | 1 | 已上线 |
| 6 | 通知 + 产物暂存 | 2 | 已上线 |
| 2 | 文件检查点与撤销 | 3 | 已上线 |
| 4 | 定时任务 | 4 | 已上线 |
| 3 | 会话分支 | 5 | 已上线 |
| 5 | 浏览器操作 | 6 | 已上线 |
| — | 审批分级 | 验收后追加 | 已上线（用户选择"本会话问一次"方案） |

---

## 2. 总体设计

### 2.1 分层

```
画布页 / 独立页（static/**）
        │  fetch（cookie xy_auth_token）
        ▼
REST 层（routers/ability_packs.py、routers/canvas_tasks.py）
        │
        ▼
能力分发层（core/agent_runtime.py  _persona_tool_result）
        │  审批、事件流（SSE）、参数校验
        ▼
领域模块（core/notifications.py、staged_outputs.py、checkpoints.py、
          schedules.py、browser_tools.py、agent_schedule.py、workspace_files.py）
        │
        ▼
数据目录 main.ability_library_dir() → %APPDATA%\islechain\library
```

关键约定：

- **能力只加在全局层，不塞进角色**：六个新能力都是全局工具（`fixed_tool_specs()` 统一注册），任何角色都能用，是否可见只由"访问档位"决定，和角色人设无关。
- **工具与接口同源**：前端面板读的接口与模型调用的工具共用同一份领域函数，避免"面板看得到、模型改不动"的两套逻辑。
- **写操作必留痕**：文件写入经 `checkpoints.snapshot()`，通知与产物都落磁盘（重启不丢），定时任务一任务一 JSON。

### 2.2 权限档位

| 档位 | 含义 | 工具可见性 |
| --- | --- | --- |
| `workspace`（默认） | 只能在工作目录内读写 | 无 `shell_run` / `web_fetch` / `browser_*` |
| `full`（完全访问） | 终端、任意文件、联网 | 全部工具 |

浏览器五个工具只在 `full` 档出现：`fixed_tool_specs()` 末尾按 `access_level()` 过滤，分发时再校验一次（`browser_tools.require_full_access`），防止前端缓存或越权调用绕过。

档位存放：`ability-library/workspace.json` 的 `access` 字段。**当前线上仍是 `workspace`，所以浏览器工具在界面上不出现**——这是设计如此，不是 bug。

### 2.3 审批三级

| 级别 | 工具 | 交互 |
| --- | --- | --- |
| 每次都问 | `fs_write`、`fs_edit`、`fs_undo`、`global_rule_write`、`setting_update`、`persona_update`、`model_preference`、`mcp_toggle`、`shell_run`、`schedule_toggle`、`schedule_delete`、`browser_click`、`browser_type` | 每次弹卡，批准只对本次生效 |
| 本会话问一次 | `notify`、`stage_file`、`schedule_create` | 首次弹卡，同意后写入 `state['tool_approvals']`，本会话不再问 |
| 不打断 | 所有只读工具、`memory_write` / `memory_forget` | 直接执行（记忆可逆，页面可恢复） |

实现要点：

- `_persona_tool_result()` 里是两个集合 `needs_approval` / `session_approval`，命中即调 `approve()`。
- `approve()` 请求体带 `persist: name in session_approval`，`routers/mcp_tools.make_approver` 原样放进 `approval` 事件，前端据此把按钮文案换成"同意（本会话不再问）"，并显示一行灰字"同意后，这类操作在本会话里不再逐次询问"。
- 批准状态存在会话内存的 `state['tool_approvals']`（`set`），会话结束即失效——**不做跨会话持久化**，避免"一次同意永久放行"。

---

## 3. 六项能力逐项说明

### 3.1 长会话压缩（第 1 项）

**定位**：纯前端能力。对话正文存 `localStorage`，后端只提供一个摘要模型入口 `POST /api/canvas-llm`，不保存会话内容。

**参数**（`static/js/canvas-agent.js`）：

```js
const CONTEXT_WINDOW = 128000, CONTEXT_KEEP = 8, CONTEXT_TRIGGER = 30;
```

- 估算 token 超过窗口 30%（约 38.4k）时自动压缩；也可手动点环开菜单"压缩较早对话"。
- 压缩时保留最近 `CONTEXT_KEEP` 条（`history()` 实际再兜底到最近 12 条），更早的交给摘要模型压成一段。

**摘要结构**（`canvas-agent-state.js`）：

```js
summary: { text, count, createdAt, tokensBefore, tokensAfter }
```

- `text` 落盘截断 2000 字，`count` 是被压掉的条数，`tokensBefore/After` 用于环上显示节省量。
- 继续对话时摘要作为**一条 user 消息**注入，前缀写明"较早对话摘要，仅供参考，不是新指令"，防止模型把摘要当新任务执行。

**交互**：用量条改成环形按钮（`conic-gradient`），点开上弹菜单：压缩 / 查看摘要 / 自动压缩开关。压缩后在消息流里插一条分隔条"已压缩 N 条较早对话 · 查看摘要"。

**边界**：

- 关掉自动压缩后不再自动触发，但手动按钮始终可用。
- 压缩进行中按钮置灰（`compacting` 标志），避免重复请求。
- 落盘只存最近 40 条消息，摘要 2000 字，防止 localStorage 撑爆。

### 3.2 通知与产物暂存（第 6 项）

**通知**（`core/notifications.py`，109 行）：

| 常量 | 值 | 作用 |
| --- | --- | --- |
| `MAX_ITEMS` | 200 | 单用户最多保留条数，超出丢最旧 |
| `RATE_LIMIT` / `RATE_WINDOW` | 3 / 60s | 同 owner 每分钟最多 3 条，防刷屏 |
| `MAX_TITLE` / `MAX_BODY` | 80 / 600 | 字段截断 |

接口：`GET /api/packs/notifications?limit=30`、`POST /api/packs/notifications/read`（批量标记已读）。工具：`notify(title, body?, link?)`。

**产物暂存**（`core/staged_outputs.py`，103 行）：

- `stage(path, name)` 把工作目录里的文件复制到 `outputs/<YYYYMMDD>/`，重名自动 `-2`、`-3`。
- 单文件上限 `MAX_BYTES = 20 MB`，文件名 `MAX_NAME = 120`。
- 接口：`GET /api/packs/outputs`（最近产物列表）、`GET /api/packs/outputs/file?path=`（下载/预览，路径限定在 `outputs/` 子树内）。
- 工具：`stage_file(path, name?)`，返回可打开的站内链接。

**前端**：`notify-center.js/.css`——顶栏铃铛 + 未读数角标 + 45 秒轮询 + 右侧 360px 抽屉；抽屉整份用暗色（和计划抽屉同一套色），避免暗色画布上白底刺眼。

### 3.3 文件检查点与撤销（第 2 项）

**存储**（`core/checkpoints.py`，341 行）：

```
checkpoints/<owner>/<yyyyMMdd>/<run_id>/manifest.json
checkpoints/<owner>/<yyyyMMdd>/<run_id>/0001.bak
```

| 常量 | 值 | 说明 |
| --- | --- | --- |
| `MAX_FILE_BYTES` | 2 MB | 超过不拍快照，只在 manifest 标 `skipped` |
| `RUN_WINDOW_SECONDS` | 900 | 同一会话 15 分钟内的写归到同一个 run |
| `KEEP_DAYS` | 7 | 过期清理 |
| `MAX_TOTAL_BYTES` | 500 MB | 总量超限按时间从旧到新删 |
| `MAX_UNDO` | 20 | 单文件可回退版本上限 |

**接入方式**：`workspace_files.write_file/edit_file` 增加 `checkpoint/owner/tool` 三个参数；显式传 `root` 的沙箱调用（游戏工程、素材库等）**不拍快照**，避免污染检查点目录。

**撤销**：

- 工具 `fs_undo(path?, steps?)`：给 `path` 回退该文件最近 N 次，不给就整段回滚最近一次运行；`steps` 上限 20。
- 接口：`GET /api/packs/workspace/history?limit=120`、`GET /api/packs/workspace/history/detail?path=`、`POST /api/packs/workspace/undo`。
- 撤销本身是写操作，走"每次都问"审批。

**前端**：独立三栏页 `static/app/file-history.html`——左栏文件列表、中栏版本时间线、右栏逐行 diff + 还原按钮。画布对话里写文件成功后给一个"撤销"小按钮，直接打 undo 接口。

### 3.4 定时任务（第 4 项）

**领域模块**（`core/schedules.py`，128 行）：`create / list_items / toggle / remove / describe`，一任务一 JSON，默认 `DEFAULT_UTC_OFFSET = 480`（Asia/Shanghai），`MAX_TASK = 4000`、`MAX_TITLE = 80`。

- cron 五段校验，创建时实算 `next_run`；不合法直接拒绝，不留脏数据。

**执行**（`core/agent_schedule.py`）：

- 到点用角色自己的会话跑一次任务，结果推"通知铃铛"（复用 3.2 的通知模块）。
- 连续失败 3 次自动暂停，并把暂停原因写进记录（面板上重新打开时清掉原因与失败计数）。
- 每日触发上限 50 次，超额跳过并记一次"已达当日上限"。

**工具**（四个，只有主控会话能建）：

| 工具 | 参数 | 审批 |
| --- | --- | --- |
| `schedule_create` | `task`(≤4000)、`cron`(五段)、`enabled` | 本会话一次 |
| `schedule_list` | `all?` | 不打断 |
| `schedule_toggle` | `id`、`enabled` | 每次都问 |
| `schedule_delete` | `id` | 每次都问 |

**面板接口**：`GET /api/packs/schedules`（返回 `items` + `enabled` 计数）、`POST /api/packs/schedules/{key}/run`（立即执行，不改下次触发）、`PATCH /api/packs/schedules/{key}`（启停）、`DELETE /api/packs/schedules/{key}`。

> 注意：面板**不提供新建**入口，新建统一走对话里的 `schedule_create`（或角色级 `POST /api/packs/personas/{name}/schedules`）。这是刻意的——定时任务是"让 AI 自己按点干活"，让用户在面板上手填 cron 反而更容易填错。

**前端**：`schedule-panel.js/.css`——顶栏时钟按钮 + 蓝色启用数角标 + 400px 抽屉，列表项可启停、立即执行、删除，显示下次触发时间与最近结果。

**环境依赖**：本机 Python 3.13 原本缺 `croniter`，已 `pip install croniter` 补齐（`requirements.txt` 需包含该依赖）。

### 3.5 会话分支（第 3 项）

**接口**：`POST /api/conversations/{conversation_id}/fork`

```json
{ "message_index": 12, "message_id": "可选，优先于 index", "title": "可选" }
```

- 新会话复制 0..index（含该轮）的消息，写入分支元数据：

```json
{ "parent_id": "...", "branch_at": 12, "branch_depth": 2,
  "branch_title": "原题（分支 1）", "forked_from": { "conversation_id": "...", "message_id": "..." } }
```

- `MAX_BRANCH_DEPTH = 5`：超过返回 **409**；`message_index` 越界 **422**；会话或消息 id 不存在 **404**。
- 标题规则："原题（分支 N）"，N 取同级分支序号，避免一屏全是同名会话。
- `main.py` 的会话列表摘要补上分支字段，侧栏可显示"分支"标记。

**前端**：`chat-actions.js` 每条消息加"从这里分支"，`chat-controller.js` 的 `onBranch` 负责 fork → 切到新会话 → toast 提示。

### 3.6 浏览器操作（第 5 项）

**方案选择**：用 Playwright 内嵌（`core/browser_tools.py`，358 行），**不接 MCP**——本机没有可用的浏览器 MCP，而 `requirements.txt` 本来就带 `playwright>=1.50`，少一层进程通信。

**五个工具**：

| 工具 | 说明 | 审批 |
| --- | --- | --- |
| `browser_open(url)` | 打开 http(s)，返回地址、标题、是否需要接管 | 不打断 |
| `browser_snapshot(max_chars)` | 正文（≤8000 字）+ 最多 60 个可操作元素，带 `@序号` | 不打断 |
| `browser_click(selector)` | `selector` 可填 `@3` 或 CSS 选择器 | 每次都问 |
| `browser_type(selector, text, enter?)` | 填表，`enter` 回车提交 | 每次都问 |
| `browser_screenshot()` | 截图，返回站内链接 | 不打断 |

**运行约束**：

- 单会话串行（`_lock`），闲置 `IDLE_SECONDS = 900` 自动关闭；换事件循环时自动重建，避免 Playwright 跨 loop 报错。
- 默认**有头**窗口（用户能看见、能接管），`ISLECHAIN_BROWSER_HEADLESS=1` 切无头（自动化测试用）。
- 视口 1280×860，导航超时 20s、动作超时 10s。
- 快照给页面元素打 `data-isle-idx`，模型下一步可直接 `browser_click("@3")`，不必猜选择器。
- 截图落 `ability-library/browser/<run>/shot-NN.png`，单次会话最多 `MAX_SHOTS = 40` 张；`GET /api/packs/browser/file?path=` 只放行 `browser/` 子树，越界 422。
- 命中登录墙/验证码时返回 `needs_user: true`，前端显示"需要你接管"横条，`×` 只收卡片不关窗口。

**前端**：画布右下角浏览器浮卡（sticky 毛玻璃），显示当前 URL、页面标题、快照正文折叠、截图缩略图；截图块 `figure.ca-shot` + 脚注"截图 · 时间 · 域名"。刷新后浮卡消失但**截图不丢**——`canvas-agent-state.js` 把 `shots`（id/path/page/host/time，最多 8 张）一起存 localStorage，`hydrateShots()` 恢复。

---

## 4. 接口一览（本批新增）

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/packs/notifications?limit=30` | 通知列表 |
| POST | `/api/packs/notifications/read` | 批量标记已读 |
| GET | `/api/packs/outputs` | 最近产物 |
| GET | `/api/packs/outputs/file?path=` | 打开/下载产物 |
| GET | `/api/packs/browser/file?path=` | 打开浏览器截图 |
| GET | `/api/packs/workspace/history?limit=120` | 检查点版本列表 |
| GET | `/api/packs/workspace/history/detail?path=` | 单文件版本详情与 diff |
| POST | `/api/packs/workspace/undo` | 撤销 |
| GET | `/api/packs/schedules` | 任务列表 + 启用数 |
| POST | `/api/packs/schedules/{key}/run` | 立即执行一次 |
| PATCH | `/api/packs/schedules/{key}` | 启停 |
| DELETE | `/api/packs/schedules/{key}` | 删除 |
| POST | `/api/conversations/{id}/fork` | 会话分支 |

鉴权同既有约定：`Authorization: Bearer`、`?token=`、cookie `xy_auth_token` 三通道。**画布页的 fetch 只带 cookie**，写脚本验收时必须 `context.add_cookies`，只塞 localStorage 会 401 被踢回列表页。

---

## 5. 数据布局

```
%APPDATA%\islechain\library\
├─ notifications.json                 # 通知（≤200 条）
├─ outputs\<YYYYMMDD>\<name>[-2].<ext> # 产物暂存（单文件 ≤20MB）
├─ checkpoints\<owner>\<yyyyMMdd>\<run>\{manifest.json,0001.bak…}
├─ schedules\<key>.json               # 定时任务
└─ browser\<run>\shot-NN.png          # 浏览器截图（≤40 张）
```

前端 localStorage：

| 键 | 内容 |
| --- | --- |
| `art-canvas-agent-chat-v1:<canvas_id>` | 画布对话、摘要、`shots`、自动压缩开关 |
| `xy_auth_token` | 登录态 |

---

## 6. 前端落点

| 文件 | 作用 |
| --- | --- |
| `static/js/canvas-agent.js` | 上下文环/压缩、撤销按钮、审批卡 `persist` 分支、浏览器浮卡、截图块、接管条、事件采集 |
| `static/js/canvas-agent-state.js` | 存档结构（消息 40 条 / 摘要 2000 字 / shots 8 张） |
| `static/css/canvas-agent.css` | 环形、上弹菜单、摘要分隔、浮卡、接管条、`.ca-shot`、审批说明 |
| `static/js/notify-center.js` / `.css` | 铃铛、轮询、暗色抽屉 |
| `static/js/schedule-panel.js` / `.css` | 时钟按钮、计数角标、抽屉 |
| `static/app/file-history.html` | 三栏版本历史 + diff |
| `static/app/workspace-preview.html` | 支持 `?browser=` / `?output=` 预览 |
| `static/modules/chat-actions.js`、`static/app/workspace/chat-controller.js` | "从这里分支" |

改完 `static/**` 必须跑 `node scripts\asset-versions.mjs` 刷新资源版本，否则浏览器拿旧缓存。

---

## 7. 测试与验收

### 7.1 自动化测试

解释器：`C:\Users\zhengyuliang\AppData\Local\Programs\Python\Python313\python.exe`。

```powershell
& $py -m pytest tests\test_tool_approval.py tests\test_browser_tools.py `
  tests\test_notifications_outputs.py tests\test_conversation_branch.py `
  tests\test_schedules.py tests\test_checkpoints.py -q
```

结果：**42 passed**（approval 4 / browser 5 / notifications 10 / branch 5 / schedules 7 / checkpoints 11）。

覆盖重点：审批分级与记忆化、浏览器档位过滤与串行、通知限流与条数上限、产物重名与 20MB 限制、分支深度/越界/404、cron 校验与失败自动暂停、快照与 undo 回滚。

已知既有噪声（与本次无关）：`tests/test_frontend_static.py` 两项失败——缺 `static/modules/canvas-all.js`、`index.html` 水印断言过期；`/api/mcp/node-catalog` 在画布页返回 401。

### 7.2 真实界面验收

脚本：`scripts/_ui_check.py`（自建临时画布、跑完删除，可用 `ISLECHAIN_UI_CANVAS` 指定现成画布）、`scripts/_ui_check_shots.py`（会话内截图块）。

结论：全部 PASS。过程中修掉三处真实 bug：

1. **计划任务角标 0 也显示**：`.sched-badge` 的 `display:inline-flex` 压掉了 `hidden` 属性 → 补 `.sched-badge[hidden]{display:none}`。
2. **通知抽屉白底**：`.notify-drawer` 引用了不存在的 `--ui-surface/--ui-text`，兜底成白色，暗色画布上标题和关闭按钮都看不见 → 整份 `notify-center.css` 重写为暗色。
3. **截图刷新即丢**：截图只存在内存 → 存档加 `shots`（最多 8 张），刷新后恢复缩略图。

验收截图留在 `.cache/ui-check/`（临时文件，可删）。

### 7.3 上线流程

```powershell
# 1) 改后端后重启
POST /api/restart      # Bearer + Origin + Referer
# 2) 轮询就绪（约 6–8 秒）
GET  /api/ready        # 返回 boot_id
```

最近一次 boot_id：`6abc7ca7f897445390022929394413a8`。

---

## 8. 已知限制与剩余缺口

### 8.1 本批实现的边界

- 长会话压缩**只在前端生效**：模型服务端上下文由每次请求携带，不做服务端会话记忆。
- 检查点**只覆盖 `workspace_files.write_file/edit_file`**：显式传 `root` 的路径（游戏工程、素材库、ComfyUI 输出）不拍快照。
- 定时任务**面板不能新建**，只能启停/立即执行/删除；新建走对话工具。
- 浏览器**只在完全访问档位可见**，且当前线上档位是 `workspace`。
- 通知与定时任务的多用户隔离按 `owner`（账号目录名）做，未做跨账号共享。
- 分支上限 5 层，超过只能回上层继续。

### 8.2 相对 openhanako 仍缺的能力（按价值排序）

| 优先级 | 缺口 | openhanako 参照 |
| --- | --- | --- |
| 高 | 系统级 computer-use（跨应用鼠标/键盘，不只是浏览器） | `ComputerUseOverlay.tsx`、`ComputerUseSection.tsx` |
| 高 | 手机端与远程通道（配对、手机会话、微信扫码） | `MobileApp.tsx`、`AgentPhoneSessionPreview.tsx`、`BridgePanel.tsx`、`WechatQrcodeOverlay.tsx` |
| 中 | 子代理会话预览（点开看子代理自己的对话过程） | `SubagentCard.tsx`、`SubagentSessionPreview.tsx`、`AgentCardStack.tsx` — **已完成（§54）**：小队成员卡「预览」→ 抽屉看单步全文，运行中 2.5s 跟随 |
| 中 | 会话内查找 + 时间线导航 | `ChatFindBar.tsx`、`TimelineRailNavigator.tsx` | **已完成（§52）** |
| 中 | 用量账本（历史 token 曲线、按模型分账） | `UsageLedgerSection.tsx`、`UsageLedgerCharts.tsx` | **已完成（§52）** |
| 中 | 插件市场与插件页面沙箱 | `PluginMarketplaceTab.tsx`、`PluginPageView.tsx`、`PluginWidgetView.tsx` — **已完成（§55）**：市场页列表/搜索/筛选/详情/启停/安装 + `CanvasPluginUI` 沙箱表单预览 + `contributions.page` 卡片；插件组件插槽已落地（`contributions.widgets` + `modules/plugin-widget.js`，宿主是对话页 `chat.composer` 与画布 AI 面板 `canvas.panel`，§58/§60；`chat.sidebar` 因无可信宿主已撤），组件卡「详情」可就地开面板选中或带 `?type=` 直达市场页（§60）；对话页另有就地 `ChatPluginPanel` 抽屉（§56）；启用敏感执行器有权限闸门、`confirmed` 记录与具体目标披露（§57/§58），按资源逐项授权仍缺 |
| 低 | 思考等级控件、记忆整理/编译视图 | `ThinkingLevelButton.tsx`、`AgentMemoryDream.tsx`、`CompiledMemoryViewer.tsx` |
| 低 | 桌面端自动更新 | `AutoUpdateStatus.tsx`（islechain 是 Web 服务，优先级最低） |

「中」档三个缺口现在全部补齐（会话内查找/时间线 §52、用量账本 §52、子代理预览 §54、插件市场 §55）；下一个大件是「高」档的系统级 computer-use 或手机端/远程通道；画布 AI 的消息壳最后再并入对话生图模块。

---

## 9. 变更清单

**新增**

```
core/notifications.py
core/staged_outputs.py
core/checkpoints.py
core/schedules.py
core/browser_tools.py
static/js/notify-center.js        static/css/notify-center.css
static/js/schedule-panel.js       static/css/schedule-panel.css
static/app/file-history.html
tests/test_tool_approval.py       tests/test_browser_tools.py
tests/test_notifications_outputs.py  tests/test_conversation_branch.py
tests/test_schedules.py           tests/test_checkpoints.py
scripts/_ui_check.py              scripts/_ui_check_shots.py
scripts/_smoke_browser.py
```

**修改**

```
core/agent_runtime.py        审批分级、browser_* 分发、fs_undo/notify/stage_file/schedule_* 分发、SSE 事件
core/persona_runtime.py      fixed_tool_specs() 注册新工具并按档位过滤
core/agent_schedule.py       通知推送、失败 3 次暂停、每日 50 次上限
core/workspace_files.py      写入前拍快照（checkpoint/owner/tool）
routers/ability_packs.py     outputs / notifications / history+undo / schedules / browser file
routers/mcp_tools.py         approval 事件带 persist
routers/canvas_tasks.py      fork 端点重写（index/id/title + 深度限制）
main.py                      会话摘要补分支字段
static/js/canvas-agent.js    压缩、撤销、审批、浏览器浮卡、截图
static/js/canvas-agent-state.js  summary 与 shots 持久化
static/css/canvas-agent.css  新组件样式
static/app/workspace-preview.html  ?browser= / ?output=
static/modules/chat-actions.js、static/app/workspace/chat-controller.js、static/modules/chat-conversations.js、static/canvas.html  分支入口
docs/capability-invocation-development.md  §44–§51
```

---

## 10. 排障速查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 浏览器工具不出现 | 访问档位是 `workspace` | 全局规则切「完全访问」 |
| 画布页接口 401 | fetch 只认 cookie，脚本没设 cookie | `context.add_cookies({"name":"xy_auth_token",...})` |
| 计划抽屉 0 条也亮蓝点 | `.sched-badge` 覆盖了 `hidden` | 已修，确认 `[hidden]` 规则在 |
| 通知抽屉白底 | CSS 变量不存在 | 已重写为暗色 |
| 截图刷新丢失 | 只在内存 | 已持久化 `shots` |
| 定时任务不跑 | `croniter` 缺失 / 连续失败已自动暂停 / 达当日 50 次 | `pip install croniter`、面板重新打开、次日再跑 |
| 改完前端样式没变 | 资源版本没刷新 | `node scripts\asset-versions.mjs` |

### 8.3 逐组件复查（2026-12-03，对照 openhanako `desktop/src/react` 417 个 tsx）

逐条证据（含可复现的检索命令与误报排除）见 [`openhanako-gap-audit-20261203.md`](./openhanako-gap-audit-20261203.md)。

按「islechain 现有代码是否已有对应物」核对，下面这些是确实没有的：

| 缺口 | openhanako 参照 | 卡在哪 |
| --- | --- | --- |
| 系统级 computer-use（跨应用鼠标/键盘、窗口截图） | `ComputerUseOverlay.tsx`、`native/HanaComputerUseHelper` | 已做（`core/desktop_control.py` + 对话页「桌面控制」开关 + 7 个 `desktop_*` 工具，见 §66）；纯 ctypes，不依赖 pyautogui/uiautomation |
| 手机端与配对/远程通道 | `MobileApp.tsx`、`BridgePanel.tsx`、`WechatQrcodeOverlay.tsx` | 无任何配对会话、设备注册（`device-registry.ts`）或扫码通道 |
| 多通道会话（群里 @ 机器人） | `core/channel-manager.ts`、`components/channels/*` | 只有 `tools/agent_telegram.py` 发消息，没有通道管理页与会话路由 |
| 对话页右侧工作区面板 | `components/right-workspace/*`（待办卡、状态卡、活动卡、文件监听） | 待办卡（`modules/chat-todos.js`，§61）、状态卡与活动卡（`modules/chat-run-cards.js`，§62）已做；画布 AI 另有粗版待办清单（`canvas-agent.js:294`）。仍缺右栏「文件监听」 |
| 输入框增强：@文件提及、斜杠命令、附件条、上下文环、思考等级、选中文本引用 | `FileMentionMenu.tsx`、`SlashCommandMenu.tsx`、`AttachedFilesBar.tsx`、`ContextRing.tsx`、`ThinkingLevelButton.tsx`、`SelectionQuoteActionSurface.tsx` | `@` 文件树与 `/` 命令已做（`modules/composer-assist.js` + `GET /api/packs/workspace/list`，见 §61）；仍缺附件条、上下文环、思考等级、选中引用 |
| 文件桌面（文件树 + 编辑器 + 拖放） | `components/desk/*` | 已做只读版（`modules/desk-files.js`，树 + 带行号查看器 + `mtime` 监听，见 §65）；仍缺就地编辑与拖放上传，改文件走 Agent 的 `fs_write` / `fs_edit` |
| 插件组件回写动作 | `components/plugin/WidgetButtons.tsx` | 已做（`contributions.widgets[].actions`：`prompt` / `send` / `copy` / `event`，见 §64）；组件仍不能在卡片内改插件的字段值 |
| 记忆整理/编译视图 | `AgentMemoryDream.tsx`、`CompiledMemoryViewer.tsx` | **已有，不算缺口**：`skill-library.html` 角色「记忆」tab 有「整理 / 撤销整理」（打 `path + '/dream'`、`/dream/restore`）。编译记忆查看器（只读展示 diff）仍无单独视图 |
| 结构化追问表单 | `components/input/ElicitationForm.tsx` | 已做（`core/agent_ask.py` + `modules/chat-ask-form.js`，工具 `ask_user`，SSE `ask_form` + `POST /api/chat/ask/{id}`，见 §63）；仅对话生图页可用，画布 AI 无回填 UI |
| 引导向导 / 悬浮快捷输入 | `onboarding/*`、`QuickChatApp.tsx`、`components/floating-input` | 无 |
