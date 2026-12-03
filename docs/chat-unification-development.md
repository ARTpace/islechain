# islechain 对话模块整合：开发文档

| 项目 | 内容 |
| --- | --- |
| 文档版本 | v1.0（2026-12-02） |
| 适用代码 | `H:\AI-Tools\islechain`，服务 `http://127.0.0.1:7000` |
| 范围 | 画布 AI 对话（`canvas-agent.js`）与生成工作台对话（`chat-*` 模块）合并为一套对话内核 |
| 关联文档 | `alignment-gaps-1-6-frontend.md`（六项前端落点）、`alignment-1-6-development.md`（六项开发说明） |

**一句话结论**：两套对话各自长成了 100KB 级的单文件，消息渲染、动作行、流式解析、持久化各写一遍。整合的动作是**抽出「对话内核」**——传输做适配器、消息渲染留一份、输入框槽位化、会话存储抽象——后端接口不改，前端分五步迁移，每步可独立上线。

---

## 1. 为什么要整合（现状盘点）

### 1.1 两套实现对照

| 维度 | 画布 AI 对话 | 生成工作台对话 |
| --- | --- | --- |
| 入口页 | `static/canvas.html` → 右侧 `aside.canvas-agent-sidebar` | `static/app/generation-workspace.html` → `#chatTopbar` + 聊天区 |
| 核心文件 | `static/js/canvas-agent.js`（106KB） | `static/app/workspace/chat-controller.js`（104KB）+ `static/modules/chat-*.js`（约 20 个） |
| 传输 | `POST /api/mcp/agent`（SSE，带画布快照 / `canvasFingerprint` / `runId`） | `POST /api/chat/stream`（SSE，`chat-session.js`） |
| 会话持久化 | `static/js/canvas-agent-state.js`（随画布存） | `static/modules/chat-conversations.js`（独立会话 + `conversationPersistence`） |
| 请求取消 | `/api/agent/runs/{id}/cancel` | 前端 `AbortController` |
| 上下文压缩 | ✅ `/api/canvas-llm` + 摘要 + 自动压缩（`canvas-agent.js:542`） | ❌ |
| 预算 | ✅ token / 费用上限（`:850`） | ❌ |
| 工具执行与预授权 | ✅ 核心能力 | ❌ |
| 生图 / 生视频 | ❌ | ✅ 参数、模型、图库、任务 |
| 附件 / 参考图 | 仅引用节点、浏览器 URL | ✅ 多图上传、拖拽、`ref-image-manager` |
| 消息动作 | 复制 / 采纳+XP / 记住习惯 / 撤销文件 / 重试 | 重发 / 填回输入框 / 删除 / **分支** / 查看提示词 |
| 多人格 | persona + 技能装备 | 派对模式（多人格同场） |
| 文件与浏览器可视 | 产物卡、截图、浏览器浮卡、接管条 | 内容预览 |

已经共享的只有两处：`static/js/canvas-agent-markdown.js`（Markdown 渲染）、`ui-kit` / `ui-confirm` 与 `--ui-*` 变量。

### 1.2 重复实现的具体位置

| 重复项 | 画布侧 | 工作台侧 |
| --- | --- | --- |
| 消息流渲染 | `canvas-agent.js:298-303`（`shotBlock`、`assistantBlock`、`.canvas-agent-actions`） | `chat-transcript.js` + `chat-controller.js` 的 `paint*` 系列 |
| 动作行 | `data-copy / data-xp / data-habit / data-undo / data-retry` | `window.ChatActions.create({onResend,onToInput,onDelete,onBranch,onViewPrompt})`（`:507`） |
| 流式解析与错误处理 | 自写 fetch + `signal` | 自写 fetch + `AbortController` |
| 会话列表与切换 | 画布状态里的 `chat` | `chat-conversations.js` + `chat-navigator.js` |
| 输入框控件 | `canvas-agent-compose-actions`（`:819-849`） | `chat-composer.js` + `chat-parameters.js` |

### 1.3 已经暴露的裂缝

1. **能力不互通**：会话分支在工作台侧已实现（`chat-controller.js:540` → `POST /api/conversations/{id}/fork`），画布侧没有；反过来压缩、预算、文件撤销、浏览器浮卡只有画布侧有。
2. **入口写死单页**：`notify-center.js:98` 与 `schedule-panel.js:207` 都把按钮 `prepend` 到 `#quickToolbar .toolbar-fixed`，工作台没有这个 DOM，于是「通知」「计划任务」在工作台一个都看不到——这是「功能开发了不知道去哪了」的直接原因。
3. **样式两套**：`.canvas-agent-*` 与 `.chat-*` 各维护一份，改一版视觉要做两次。

---

## 2. 目标与边界

### 2.1 目标

1. **一份渲染**：消息列表、动作行、产物卡、工具轨迹只有一套实现。
2. **一份会话模型**：消息数组、runId、分支、压缩摘要、持久化只有一套抽象。
3. **能力按能力注册，不按页面复制**：新增一个动作 = 在渲染层注册一次，两个页面自动都有。
4. **页面差异用适配器和槽位表达**：画布有 BO 工具与快照，工作台有生成参数与图库，互不污染。

### 2.2 明确不做

- **不改后端接口语义**：`/api/mcp/agent`（run + 工具 + 快照）与 `/api/chat/stream`（生成任务）职责不同，只在适配器里做事件翻译。
- **不做一次性重写**：禁止「停掉旧实现、另起一版」。按第 5 节五步走，每步单独可回滚。
- **不把画布概念下沉**：`nodeId`、`canvasFingerprint`、快照只能放进 `context` 对象，不能进通用组件签名。
- **不合并样式文件到一锅**：`chat-core.css` 只放共用部分（消息、动作行、输入框骨架），页面皮肤留在各自文件。

---

## 3. 目标架构

### 3.1 分层

```
页面壳（canvas.html / generation-workspace.html）
   │  只负责布局：侧栏 or 整页、宽度、拖拽
   ▼
ChatPanel（chat-core/panel.js）
   │  组合：MessageList + Composer + 会话头
   ├── MessageList（chat-core/message-list.js）
   │      └── ActionRegistry（chat-core/actions.js）
   ├── Composer（chat-core/composer.js）
   │      └── SlotPlugin：canvas-context-slot / chat-params-slot / attach-slot
   └── ConversationStore（chat-core/store.js）
          ├── Transport（transport/mcp-agent.js | transport/chat-stream.js）
          └── Persistence（persistence/canvas-state.js | persistence/conversation.js）
```

### 3.2 统一事件协议

两个 transport 都必须把自家流映射成同一组事件。名称固定，字段可按需扩展：

| type | 关键字段 | 说明 |
| --- | --- | --- |
| `start` | `runId`, `messageId` | 一次回答开始，前端据此建占位消息 |
| `delta` | `text` | 正文增量 |
| `reasoning` | `text` | 思考过程增量，折叠显示 |
| `tool_start` | `id`, `name`, `args` | 工具调用开始 |
| `tool_progress` | `id`, `text` | 工具中间输出（可选） |
| `tool_end` | `id`, `ok`, `summary` | 工具结束，失败带 `error` |
| `artifact` | `kind`, `path`, `name`, `size` | 产物文件，渲染成文件卡 |
| `shot` | `path`, `host`, `url` | 浏览器截图 |
| `takeover` | `hint`, `reason` | 需要用户接管 |
| `usage` | `tokens`, `cost`, `currency` | 用量，喂给上下文环与预算条 |
| `done` | `messageId`, `final` | 结束，可带摘要/压缩标记 |
| `error` | `code`, `message`, `retryable` | 统一错误，禁止各页自造 toast 文案 |

适配器约定：

- `transport/send(payload, {signal, onEvent})`，`payload` 由页面组装（画布带 `snapshot`、`preapproved`，工作台带生成参数）。
- 未知事件一律忽略并 `console.debug`，不允许抛错打断流。
- `network` 级失败统一抛 `ChatError`，由 `ChatPanel` 层转成一条系统消息 + toast。

### 3.3 ConversationStore 接口

| 方法 | 说明 |
| --- | --- |
| `open(id, {context})` | 打开/新建会话，`context` 由页面提供（canvasId 或 conversationId） |
| `append(message)` / `patch(id, diff)` | 追加与增量更新，触发 `change` 事件 |
| `send({text, refs, options})` | 组装 payload 交给 transport，返回 `runId` |
| `cancel(runId)` | 取消，画布走 `/api/agent/runs/{id}/cancel`，工作台走 `AbortController` |
| `fork(messageId)` | 分支，统一走 `POST /api/conversations/{id}/fork`；画布侧若无 conversationId 先建会话 |
| `compact({force})` | 压缩；无压缩能力的 transport 返回 `{supported:false}`，UI 自动隐藏入口 |
| `summary()` | 读取摘要，没有则 `null` |
| `persist()` | 交给 persistence 适配器，节流 500ms |
| `capabilities` | `{tools, compact, budget, branch, attachments, generation}`，供 UI 决定渲染哪些控件 |

`capabilities` 是这套设计的关键：**入口是否出现由能力声明决定，不由页面写死**。

### 3.4 持久化适配器

| 适配器 | 存储 | 何时用 |
| --- | --- | --- |
| `persistence/canvas-state.js` | 画布状态里的 `chat` 字段，随画布保存 | 画布侧 |
| `persistence/conversation.js` | `chat-conversations.js` 现有接口 | 工作台侧 |

接口统一为 `load(context)` / `save(context, state)` / `remove(context, ids)`。画布的 `context` 只多一个 `canvasId`，不改调用方语义。

### 3.5 MessageList 渲染契约

- 输入：`{message, capabilities}`；输出：一个 `.chat-row` 节点，不再自己管滚动与生命周期（由 `ChatPanel` 统一）。
- 消息体三态：`text` / `toolTrace`（可折叠）/ `artifact[]`。
- 动作行通过 `ActionRegistry.register({id, icon, label, when, run})` 注册：

| action id | when | 归属 |
| --- | --- | --- |
| `copy` | 总有 | 共用 |
| `retry` / `resend` | 最后一条 assistant 或用户消息 | 共用（两套语义合并成一个） |
| `to-input` | 用户消息 | 共用 |
| `delete` | 任意消息 | 共用 |
| `branch` | `capabilities.branch` | 共用 |
| `undo` | 该轮 trace 含 `fs_write`/`fs_edit` | 画布能力 |
| `xp` / `habit` | 有 persona | 画布能力 |

`when(ctx)` 返回 false 即不渲染，避免再出现「按钮常驻噪音」和「入口散落各页」两种极端。

### 3.6 Composer 槽位

```
[+] 附件/引用/工具  |  persona · skill · mode  |  ……  |  参数 或 上下文  |  模型 · 发送
     attach-slot        identity-slot              params-slot / context-slot   submit
```

- 槽位插件接口：`{id, order, mount(el, ctx), update(state), destroy()}`。
- 画布注册 `context-slot`（上下文环 + 预算）与 `attach-slot`（引用选中节点、MCP 工具、浏览器 URL）。
- 工作台注册 `params-slot`（尺寸/画质/张数/模型）与 `attach-slot`（多图上传、参考图管理器）。
- 提交按钮、停止按钮、快捷键、Enter 行为由 Composer 统一，页面不得自己监听。

---

## 4. 目录与文件规划

新建 `static/modules/chat-core/`：

| 文件 | 职责 | 预算行数 |
| --- | --- | --- |
| `panel.js` | 组合壳：头部、滚动、汇总、系统消息 | ≤400 |
| `message-list.js` | 单条消息渲染 + 虚拟滚动入口 | ≤500 |
| `actions.js` | `ActionRegistry` 与内置 action 实现 | ≤250 |
| `composer.js` | 输入框、槽位管理、提交/停止/快捷键 | ≤350 |
| `store.js` | `ConversationStore` | ≤450 |
| `transport/mcp-agent.js` | 画布 transport，事件映射 | ≤250 |
| `transport/chat-stream.js` | 工作台 transport，事件映射 | ≤250 |
| `persistence/canvas-state.js` | 画布持久化适配 | ≤120 |
| `persistence/conversation.js` | 工作台持久化适配 | ≤150 |
| `plugins/canvas-context-slot.js` | 上下文环 + 预算 + 压缩菜单 | ≤220 |
| `plugins/chat-params-slot.js` | 生成参数面板 | ≤220 |
| `plugins/attach-slot.js` | 附件、引用、工具 | ≤260 |

样式：新增 `static/css/chat-core.css`（消息行、动作行、输入框骨架、工具轨迹、产物卡），颜色一律引用 `--ui-*`。

改造后预期体量：`canvas-agent.js` 106KB → 约 35KB（只剩画布工具逻辑与快照），`chat-controller.js` 104KB → 约 60KB（只剩生成流程与图库联动）。

---

## 5. 迁移步骤

每步都要求：改完能跑、可单独回滚、旧路径保留一个版本周期。

### 步骤 1：外围入口 `mount` 化（半天）

- 目标：通知、计划任务、用量入口不再依赖 `#quickToolbar`。
- 改动：`notify-center.js`、`schedule-panel.js`、`usage-entry.js` 各自暴露 `mount(parent)`，内部先尝试 `#quickToolbar .toolbar-fixed`，失败退到 `#chatTopbar`，都没有则挂到 `body` 右上角。
- 验收：工作台顶栏出现铃铛与「计划」，两页数据一致；画布页行为不变。
- 回滚：`mount` 保留旧默认参数即可。

### 步骤 2：`chat-core` 传输与 store（2–3 天，纯重构）

- 目标：把两套「发请求 + 解析流 + 取消 + 错误提示」收进 `store` + `transport`，**界面不动**。
- 改动：新增 `store.js` 与两个 transport；`canvas-agent.js` 的请求段与 `chat-session.js` 的流解析改为调用适配器。
- 验收：两页对话、停止、错误提示、产物卡与改造前逐条对比无差异；`/api/mcp/agent` 收到的 `snapshot`/`preapproved` 字段不变（抓包核对）。
- 回滚：适配器内 `legacy: true` 分支直接调旧函数。

### 步骤 3：`MessageList` 替换（3–4 天）

- 目标：消息渲染统一，动作行走注册表。
- 改动：先替换画布侧（消息结构简单、回归面小），工作台用 `?chatv2=1` 灰度；`chat-transcript.js` 与 `assistantBlock` 保留旧分支。
- 验收清单见 §6 前四条；重点核对 Markdown、代码块、工具轨迹折叠、截图、产物卡五个渲染分支。
- 回滚：URL 参数关闭灰度即可。

### 步骤 4：`Composer` 槽位化（3–4 天）

- 目标：一个输入框，两种能力组合。
- 改动：迁移 `canvas-agent-compose-actions`（`:819-849`）为槽位插件；工作台迁移 `chat-composer.js` + `chat-parameters.js`。
- 验收：画布的上下文环、技能、工具模式、预算照常；工作台的尺寸/画质/张数/模型照常；Enter/Shift+Enter、输入法组合、粘贴图片三项必测。
- 回滚：`composer.js` 支持 `legacyMarkup` 开关，直接把旧 DOM 塞进容器。

### 步骤 5：能力回填与删重复（2 天）

- 画布获得：分支、删除、填回输入框（复用工作台已有的 `onBranch` / `onToInput`）。
- 工作台获得：上下文压缩（`capabilities.compact` 打开后自动出现环）、预算、文件撤销、文件历史、浏览器浮卡与接管条。
- 删除：`chat-transcript.js` 冗余渲染、`canvas-agent.js` 内联动作行、两套 toast 文案。
- 验收：见 §6 后半。

---

## 6. 验收清单

**消息渲染**

- [ ] 纯文本、Markdown、表格、代码块、超长消息不撑破布局
- [ ] 工具轨迹可折叠，失败工具红色标记，参数可展开
- [ ] 产物卡：打开 / 定位 / 复制路径三个动作可用
- [ ] 截图卡：宽度自适应，点击打开原图
- [ ] 空态、加载态、错误态各一条固定文案

**输入与提交**

- [ ] Enter 发送、Shift+Enter 换行、中文输入法组合中不误发
- [ ] 发送后按钮变停止，停止后保留已收到的内容
- [ ] 粘贴图片、拖拽图片进输入框
- [ ] 骨架屏/忙碌态只出现一次（不叠两套）

**能力与权限**

- [ ] `capabilities` 缺哪项，对应控件就不出现（不留空壳按钮）
- [ ] 画布分支后原会话未被改动，面包屑显示层级
- [ ] 工作台压缩后出现分隔条与「查看摘要」
- [ ] 受限访问档位下浏览器浮卡不出现

**回归**

- [ ] 画布页 `Ctrl+F` 查找、会话切换、画布切换不丢消息
- [ ] 工作台会话列表、删除、生图参数、图库联动正常
- [ ] 通知与计划按钮在两页都能打开同一个抽屉

---

## 7. 风险与对策

| 风险 | 表现 | 对策 |
| --- | --- | --- |
| 事件语义错位 | 画布的 `tool_end` 与工作台的生成完成被当成同一件事 | 事件表以 §3.2 为准，适配器逐条映射，未知事件忽略不抛错 |
| 持久化竞态 | 快速切换会话时旧请求把消息写进新会话 | `store` 统一用 `runId + context` 双校验，落盘前比对当前上下文 |
| 输入框回归 | 中文输入法、粘贴、拖拽这些边缘路径最容易坏 | 步骤 4 单独排一天专测这三项，`legacyMarkup` 可随时回退 |
| 画布快照体积 | 每次请求带全量快照，合并后误带进工作台请求 | payload 由页面组装，`ChatPanel` 不读画布全局变量 |
| 灰度期双份样式 | 新旧 DOM 混用导致按钮错位 | `chat-core.css` 只写骨架，页面皮肤用 `.canvas-agent-*` / `.chat-*` 前缀隔离 |

---

## 9. 实施进度

**2026-12-03 · 步骤 1 已完成（外围入口 mount 化）**

- 新增 `static/js/chat-shell.js`：`ChatShell.host()` 按 `#quickToolbar .toolbar-fixed` → `#chatTopbar` 顺序选宿主，`ChatShell.mount(button)` 负责挂载并按宿主补 `tool-btn` / `chat-top-btn` 样式类。
- `notify-center.js`、`schedule-panel.js`、`usage-entry.js` 去掉写死的 `#quickToolbar .toolbar-fixed` 查询，改为调用 `ChatShell.mount`；找不到宿主时静默退出，不再抛错。
- `generation-workspace.html` 引入 `chat-shell.js` + 三个入口模块与两份抽屉样式；`canvas.html` 在原有三个脚本前插入 `chat-shell.js`。
- `node scripts/asset-versions.mjs` 已刷新版本号。

验收（无头浏览器实测，`127.0.0.1:7000`）：

| 页面 | 通知 | 计划 | 用量 | 抽屉内容 |
| --- | --- | --- | --- | --- |
| `generation-workspace.html?chat=1`（对话生图） | 1 | 1 | 1 | 通知 1 条、计划空态正常 |
| `generation-workspace.html?chat=1&assistant=1`（文字助手） | 1 | 1 | 1 | 同上 |
| `canvas.html?id=…`（画布） | 1 | 1 | 1 | 顺序保持 `用量 / 计划 / 通知 / AI 对话 …` 不变 |

下一步按 §5 步骤 2 继续：`chat-core/store.js` + 传输适配器，把上下文环与压缩入口接到工作台，再接文件与浏览器能力。

**2026-12-03 · 步骤 2 第一片已完成（上下文入口）**

- 新增 `static/js/chat-context-chip.js` + `static/css/chat-context-chip.css`：工作台顶栏一个圆环按钮，显示当前会话轮数；点开是「N 轮 · M 条消息 / 较早 N 轮已压缩 / 查看摘要」，有摘要时可弹层看原文。
- 数据只读：`GET /api/conversations/{id}`，不新增接口，不写会话。
- `chat-controller.js` 只在 `rememberConversation()` 与 `startNewChat()` 各加一行 `window.chatCurrentConversationId`，纯暴露、不参与任何对话逻辑。
- 刻意**不做定时轮询**：会话接口返回整段对话，长会话轮询会拖慢页面；改为消息列表变更（MutationObserver，1.5s 合并）、切回前台、点开菜单三种时机刷新。

原有功能回归（无头浏览器实测，`?chat=1`）：

| 检查项 | 结果 |
| --- | --- |
| 发送按钮 `#mainGenBtn` | 存在、输入后可用 |
| 输入框（contenteditable） | 可输入，7 字正常回显 |
| 模型选择 `#chatModelToggle` | 可打开菜单 |
| 对话历史 / 新建对话 / 生成图 | 均在，历史面板 21 条、点一条能载入 |
| 页面 JS 报错 | 0 |
| 控制台 404 | 仅 `/api/prompt-module/*` 两条，属既有问题，与本次改动无关 |

接入画布页的那部分仍只走 `chat-shell.js`，画布页顶栏顺序保持「用量 / 计划 / 通知 / AI 对话 …」不变。

下一步：文件 `/files`、联网 `/browse`、工具模式在工作台的命令解析（接口已有 `/api/mcp/agent`，需按工作台 payload 适配），再做撤销与浏览器浮卡。

**2026-12-03 · 步骤 2 第二片已完成（斜杠命令预检 `/files`）**

结论先行：`/files` 在工作台**本来就能用**，后端 `routers/chat.py:216-227` 会自己解析三行协议，缺的只是输入引导。所以这一片的定位是「解析 + 预检 + 提示」，**不改发送链路**。

- 新增 `static/js/chat-command-bar.js`：监听输入框（`#prompt`），识别 `/files`、`/browse`、`/ask|/plan|/execute|/verify`，在输入区上方浮一条状态条 `#chatCmdBar`（`data-cmd-state=ok|warn|error`）。
- 新增 `static/css/chat-command-bar.css`；`generation-workspace.html` 引入脚本与样式。
- 只拦一种情况：`/files` 格式不合法时在捕获阶段截停 Enter 并给出原因，避免必然 422 的请求发出去；合法时原样交给原来的发送逻辑。
- 单行语法（工作台专属，回车时自动展开成后端要的三行协议）：
  `/files "H:\AI-Tools\islechain\docs" 报告.md, 方案.md | 用一句话总结`
  展开逻辑跑在 document 捕获阶段、早于 `chat-controller.js:1559` 的发送监听，因此发送到的仍是同一个接口、同一份 payload。
- 参数校验对齐后端：目录必须是本机绝对路径（`core/party_files.py:55-58` 只认绝对路径），文件名不得带路径分隔符，一次最多 8 个，任务不能为空。
- `/browse` 明确降级提示「仅画布 AI 对话支持」，不假装支持；`/ask /plan /execute /verify` 只提示本轮模式语义，不偷改工具模式。

端到端实测（Playwright，`?chat=1`，真实模型调用）：

| 场景 | 结果 |
| --- | --- |
| 只输入 `/files` 回车 | 错误条「写成 /files "绝对路径" …」，消息数 0，未发出请求 |
| 清空输入 | 状态条自动隐藏 |
| 单行合法命令 | 绿条显示目录、文件数、任务字数；回车后输入框内容变成三行协议 |
| 真实发送 | 助手回复：「这份文档讲的是 … 如何抽出共享的对话内核 … 分五步完成迁移整合」，内容来自 `docs/chat-unification-development.md` 正文，证明文件确实被读取 |
| 输入区定位 | 状态条与输入框间距 9.5px，不遮挡文字；输入区上浮时逐帧跟随 |
| 页面 JS 报错 | 0 |

测试产生的两条会话已通过 `DELETE /api/conversations/{id}` 删除，会话列表恢复 23 条。

已知限制：工作台输入框回车即发送、Shift+Enter 无法稳定换行，所以三行协议只能靠「单行写法自动展开」或粘贴进入，文档与提示文案已按此写。

**2026-12-03 · 步骤 2 第三片已完成（网页读取 `/browse` 打通到对话生图）**

与 `/files` 不同，`/browse` 在工作台**后端原本不支持**：画布走 `/api/mcp/agent` 的 `browserUrls`，工作台 `/api/chat/stream` 只认 `/files`。这一片是真的补了后端能力。

- `core/agent_web.py` 新增 `parse_browse_command()`：两行协议 `/browse https://a https://b` + 任务，地址交给既有 `validate_browser_urls`（仅 https、无登录信息、单次 ≤ 8 个）。
- `routers/chat.py`：`chat_stream` 解析 `/browse` 并做与 `/files` 同级的护栏（仅本机 host + 同源 + 有效 token + 文字对话且开工具）；`stream_chat` 用 `PolicyContext` 打开 `web_fetch`，把 `browser_urls` 传给 `agent_runtime.run_model`，工具枚举被锁死为本次给出的地址；角色会话还要过一次技能白名单（`web_fetch` 不在装备范围就 403）。
- `enable_web` 保持 `False`：只开「读你给的这页」，不开联网搜索，避免顺手产生付费调用。
- 前端 `chat-command-bar.js` 支持单行 `/browse https://… | 任务`，回车展开成两行协议；非法（http、空任务、超 8 个）直接拦下。

验收（Playwright，`?chat=1`，真实外网抓取）：

| 检查项 | 结果 |
| --- | --- |
| 提示条 | 绿条「只读抓取 1 个网页：…；任务 30 字」 |
| 展开 | 回车后输入框变成 `/browse https://…` + 任务两行 |
| 真实回答 | 抓 `https://www.iana.org/help/example-domains`，助手答「像 example.com 这类示例域名是为文档、教学和演示用途保留的…」，与页面正文一致 |
| 单测 | `tests/test_chat_selected_files.py` 新增 `/browse` 用例（401 / 跨源 403 / http 422 / 空任务 422 / 关工具 422 / 局域网 403 / 成功路径校验 `web_fetch` 枚举只有给定地址）；该文件 2 passed |
| 相关回归 | `test_chat_selected_files + test_agent_browser + test_agent_files + test_agent_tools`：46 passed, 61 subtests passed |
| 页面 JS 报错 | 0 |

顺带修了一处测试漂移：`test_chat_selected_files.py` 原先断言工具集合**恰好**是 4 个工作区文件工具，但 `agent_runtime` 现在还会挂常驻能力目录工具（`list_capabilities` 等），改成「包含这 4 个」的断言，避免以后每次加常驻工具都误报。

已知问题（与本次改动无关）：`pytest -k chat` 有 3 个既有失败（`test_agent_chat_cli` 的 Telegram 队列、`test_agent_telegram` 续接、`test_chat_persona` 角色摘要轮次计数 3≠1），都属其他在途改动的范围。

**2026-12-03 · 步骤 2 第四片已完成（撤销文件改动入口）**

画布侧早就有「撤销这轮对文件的修改」按钮（`canvas-agent.js` 的 `[data-undo]`，直接打 `/api/packs/workspace/undo`），工作台一直没有入口——检查点其实一直在后台记录。

- 新增 `static/js/chat-undo-entry.js` + `static/css/chat-undo-entry.css`：顶栏一个回退箭头按钮，带待撤销数量角标；点开是本次可撤销的写入列表（文件名、改动/新建、时间），支持「撤销这个」（按文件）和「回滚最近一次运行的全部改动」两种粒度。
- 接口全部沿用既有：`GET /api/packs/workspace/history?limit=20` 读列表，`POST /api/packs/workspace/undo` 撤销（body 传 `path` 或空对象），后端零改动。
- 确认沿用 `window.StudioConfirm.ask`（`ui-confirm.js` 的对话框），不另造弹窗。
- 不做轮询：首屏静默取一次数量，之后只在「打开面板、切回前台、对话回合结束」时刷新。
- 与原有功能完全解耦：只在 `#chatTopbar` 存在的页面挂一个按钮，不碰消息渲染、发送链路与会话存储。

验收（Playwright，`?chat=1`，用临时文件 + 临时检查点记录，测完即删）：

| 检查项 | 结果 |
| --- | --- |
| 角标 | 有 1 处待撤销时显示 `1`，撤销后隐藏 |
| 面板 | 列出 `undo-probe.md · 改动 00:45`，位置锚在按钮下方、不溢出窗口 |
| 确认框 | 弹出「撤销这个文件的最近一次改动？undo-probe.md」+ 取消/确认 |
| 按文件撤销 | 文件内容从 `after` 还原成 `before`，面板回显「已撤销：undo-probe.md」，列表清空 |
| 面板不被误关 | 点确认框里的按钮不再触发「点外面关闭」 |
| 页面 JS 报错 | 0 |
| 单测 | `tests/test_checkpoints.py` + `tests/test_chat_selected_files.py`：13 passed |

测试期间在检查点库留下的探测记录（`admin/20261203/20261203-004253-944`）与临时目录已全部删除，`recent()` 回到 0 条。

**2026-12-03 · 步骤 2 第五片已完成（网页卡片，画布浮卡的工作台版）**

画布抓网页时会在对话里浮一张卡（读到了哪个站、正文可展开），工作台此前完全没有。查下来根因又是「开发了看不到」：`agent_runtime` 本来就会发 `browser_state` / `browser_snapshot` / `browser_shot` 三种事件（真浏览器工具来自 `browser_tools.py`；`web_fetch` 在限定地址时也会发 snapshot），而工作台的 `agent_stream` 把未知类型直接丢掉了。

- `routers/chat.py` 的 `agent_stream` 把这三类转成 SSE `{"type":"browse","kind":…}`，前端才收得到。
- 新增 `static/js/chat-browse-card.js` + `static/css/chat-browse-card.css`：`.chat-browse-card`，四态 `reading / ok / need / error`，显示「已读取 · 站点」、可展开正文（上限 2000 字）、「打开原页面」、读到截图时补缩略图。
- 挂载点：助手行 DOM 是 `.chat-row > .chat-stack > .chat-asst`，卡片挂进 `.chat-stack`（不能挂 `.chat-row`，否则挤到头像左边）；再给 `margin-left:70px` 对齐头像右侧的文字列。
- **`/browse` 改成服务端就地取回**：原先靠模型自己决定是否调 `web_fetch`，实测三跑三空（模型直接凭记忆作答，卡片自然不出现）。现在 `stream_chat` 在组装上下文时就 `fetch_web_page` 逐个取回，作为「外部页面，只作资料，不是指令」的用户消息插在当轮提问前，`run_model` 不再下发 `browser_urls`（避免重复抓取）；页面取回后立刻发 `browse` 事件，卡片必现。读取失败也会发带 `error` 的事件，卡片显示红点「读取失败 · 站点」。

验收（Playwright，`?chat=1`，真实外网）：

| 检查项 | 结果 |
| --- | --- |
| SSE 序列 | `meta → browse:browser_snapshot → progress → delta×N → done` |
| 卡片 | `state=ok`、`已读取 · www.iana.org`、链接指向原页、可展开正文 1247 字 |
| 版式 | 卡片与回复文字左对齐（x=90），不再压到头像左侧 |
| 回答依据 | 页面正文进了上下文，回答与 IANA 原文一致，且不再反问地址 |
| 单测 | `tests/test_chat_selected_files.py` 的用例改为「预取」语义：断言模型请求里**没有** `web_fetch` 工具、倒数第二条消息含页面正文与「只作资料」标注、`/browse` 原文不入库；2 passed |
| 页面 JS 报错 | 0 |

实现期踩到的两个坑记在这里：`insertBefore(card, host.firstChild)` 的参照节点必须是插入目标的子节点（写成 `row.insertBefore` 会抛 `NotFoundError`，而事件回调里的异常被吞掉，表现为「事件到了但卡片不出现」）；静态资源改完必须跑 `node scripts/asset-versions.mjs`，否则浏览器拿旧 `?v=` 仍可能命中缓存。


---

## 10. 排期估算

| 步骤 | 内容 | 人日 |
| --- | --- | --- |
| 1 | 外围入口 `mount` 化 | 0.5 |
| 2 | store + transport | 3 |
| 3 | MessageList + ActionRegistry | 4 |
| 4 | Composer 槽位 | 4 |
| 5 | 能力回填 + 删重复 | 2 |
| — | 验收与回归 | 2 |
| 合计 | | 15.5 |

按单人推进约三周，其中步骤 1 当天即可见效（通知、计划在工作台出现），步骤 3、4 可以并行给两个人做，前提是步骤 2 的事件协议先定稿。
