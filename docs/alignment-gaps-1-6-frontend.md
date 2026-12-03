# 对齐 openhanako 1–6：前端落点与样式方案

> 配套文档：`docs/alignment-gaps-1-6.md`（后端方案）。本篇只讲「按钮放哪、长什么样、怎么交互」，每个位置都给出 islechain 现有的 DOM 锚点，并对照 openhanako 已有实现。

## 共通规范

- 全部沿用现有变量：`--ui-soft`、`--ui-accent`、`.ui-btn`、`.ui-input`、`.canvas-agent-model-pill`，不引入新色板。
- 图标按钮统一 26–28px、圆角 8px、`hover` 才显形（消息类操作）；常驻按钮始终可见。
- 危险动作用 `.ui-btn-ghost + danger 文字色`，二次确认走 `UIKit.confirm`。
- 空态一律一句灰字，不给插图。
- 每个入口都要有键盘可达路径（`title` + `aria-label`），canvas-agent 现有按钮已遵守。

---

## 1. 长会话压缩

### 放哪

**输入框工具行**，替换现有那根 48px 的「常驻用量条」。

islechain 现在的锚点：`canvas-agent.js` → `buildDialog()` 里的
`<span title="常驻用量" style="display:inline-block;width:48px;height:4px…"><i data-agent="pin-meter">`。

改成可点击的环形按钮 `[data-agent="context-ring"]`，位置不变（「技能」按钮和「模型」之间）。

### 长什么样

- 未达阈值：环形 20px，粗细 3px，灰底 + 强调色弧线，按占用比例填充；hover 显示 tooltip「上下文 32% · 约 4.8 万 token」。
- 超过 60%：弧线转橙；超过 85% 转红，并在环右侧出现一个 6px 圆点。
- 压缩中：环形改成旋转弧 + 禁用点击。
- 点击展开小菜单（向上弹，宽 220）：
  - `压缩上下文`（带快捷键 `Ctrl+Shift+K`）
  - `查看摘要`（有摘要时才出现，打开只读弹层）
  - 分隔线
  - `自动压缩` 开关（当前会话级）
- 压缩完成后在消息流里插一条分隔条：`— 已压缩 32 轮对话 · 保留最近 8 轮 —`，灰字居中，10px。

### openhanako 怎么做

`ContextRing.tsx` 就是这套：环形 + `AnchoredPortal` 弹出菜单，菜单里是「压缩 / 刷新能力」，压缩通过 WebSocket 发 `{type:'compact', sessionId}`；另外 `slash-commands.ts` 的 `executeCompact` 提供 `/compact` 命令，压缩中在输入区上方显示忙碌态，失败用 `addToast(..., 'error')` 而不是弹窗。

### 落地文件

- `static/js/canvas-agent.js`：`buildDialog()` 换掉 pin-meter；渲染函数里加分隔条；菜单点击走 `POST /api/chat/conversations/{id}/compact`。
- `static/css/canvas-agent.css`：`.ca-context-ring`（用 `conic-gradient` 画环）、`.ca-context-menu`、`.ca-compact-divider`。
- 会话级开关存进 `chat`（`CanvasAgentState`），随会话持久化。

---

## 2. 文件检查点与撤销

### 放哪（两个入口，一个面板）

**(a) 消息级入口**：assistant 消息底部动作行 `.canvas-agent-actions`，在 `data-copy / data-xp / data-habit / data-retry` 之后加 `data-undo`，仅当这轮 trace 里出现过 `fs_write/fs_edit` 才渲染。

**(b) 文件级入口**：`workspace-preview.html` 顶部工具条加「历史」按钮 → 打开「文件改动」大弹窗。同时在 `skill-library.html` 的全局设置里新增一个 tab。

**(c) 面板**：居中大弹窗（`width: min(1080px, 92vw); height: min(680px, 86vh)`），三栏栅格 `220px | 260px | 1fr`。

### 长什么样

- 左栏：文件列表，按目录分组折叠，顶部一个搜索框；被删掉的文件归到「已删除」分组，文件名带删除线。
- 中栏：版本时间线，每条一行 `时间 · 工具 · run_id 短码`，当前选中项左边 2px 强调色竖条。
- 右栏：diff，绿色 `+` 行是「还原后会写回的内容」，红色 `-` 行是「将被替换的当前内容」，顶部一行说明 `当前 → 23:41 的快照`。
- 底部右侧：`还原到这一版`（主按钮）+ `取消`。
- 消息里的 `data-undo` 是图标按钮（`rotate-ccw`），点击直接二次确认「撤销这次对 X 个文件的修改？」，不打开大弹窗。

### openhanako 怎么做

`FileHistoryModal.tsx` 注释写得很清楚：**所有入口（preview 悬浮按钮、文件树右键）都只是 `openFileHistoryModal` 的调用方，表面唯一**。它也是三栏，diff 语义就是「当前内容 → 选中快照」，当前内容读不到时降级为和上一版比，再不行显示快照全文，明确「不做假 diff」。

### 落地文件

- `static/app/workspace-preview.html`：工具条「历史」按钮。
- 新建 `static/app/file-history.html`（独立页比塞弹窗更好维护，预览页直接跳转带 `?path=`）。
- `static/js/canvas-agent.js`：`assistantBlock()` 里按 trace 判断是否渲染 `data-undo`。
- `static/css/canvas-agent.css` / 新页自带样式。

---

## 3. 会话分支

### 放哪

同一条消息动作行，`data-copy` 左边加一个分支图标（`git-branch`）。用户消息和 assistant 消息都给，因为分支点通常是「这句话之前」。

会话列表（`canvas-list.html` 的卡片）右上角显示分支来源：`↳ 来自 画布 A · 第 12 轮`，hover 可跳父会话。

### 长什么样

- 只有 hover 当前消息才出现整行动作（openhanako 是 `MessageFooterActions` 的 `visible` 控制），避免常驻噪音。
- 点击后不弹窗，直接：新会话创建 → 右侧面板切到新会话 → 顶部一条 2 秒的浅色提示条「已从第 12 轮分支」+「回到原会话」链接。
- 分支会话在面包屑里显示层级：`画布 A › 分支 1 › 分支 2`，最多 5 层后该按钮置灰并 tooltip「分支层级已达上限」。

### openhanako 怎么做

`SessionNodeActions.tsx` 把「重试 / 分支」做成消息 footer 的两个 action，`forkSessionTurn()` 拿到新会话后 `activateForkedSession()` 直接切过去；如果是在用户消息上分支，还能顺手重发这一句。

### 落地文件

- `static/js/canvas-agent.js`：动作行加 `data-branch`；事件委托里调 `POST /api/chat/conversations/{id}/branch`。
- `static/app/canvas-list.html`：分支徽标 + 面包屑。
- `static/css/canvas-agent.css`：`.canvas-agent-actions` 的 hover 显隐已经是现成模式，直接复用。

---

## 4. 定时任务

### 现状提醒

islechain **已经有**角色详情里的「任务」tab（`skill-library.html` → `renderRoleSchedules`），支持 cron 创建、暂停/启用、删除、私有书桌投递。缺的是：全局入口、状态可见性、执行结果推送。

### 放哪

**(a) 全局入口**：`canvas.html` 顶栏 `#quickToolbar .toolbar-fixed`，在「日志」上方加 `计划任务` 按钮，带数量角标。

**(b) 面板**：右侧浮动面板（宽 400，从右滑入），顶部按角色分 tab（`全部 / 角色 A / 角色 B`），下面是任务卡片列表；卡片支持行内展开编辑（cron、任务内容、启用开关）。

**(c) 角色详情**：保留现有「任务」tab，只是把 `renderRoleSchedules` 抽成通用 `renderSchedules(container, endpoint)`，两处共用。

### 长什么样

- 顶栏按钮：图标 `alarm-clock` + 文字「计划」，右侧角标显示「启用中的任务数」，数字胶囊 16px 高。
- 卡片：一行标题（任务正文首行，超出省略号）+ 第二行灰字 `每天 09:00 · 下次 12-03 09:00 · 成功`；右上角状态点（绿=正常、黄=待执行、红=失败）。
- 展开后是表单：`Cron 表达式`、`任务内容`、`角色`、`启用` 开关，底部「保存 / 立即执行一次 / 删除」。
- 失败 3 次自动停用的卡片，标题前加红色三角，灰字说明「连续失败 3 次，已自动暂停」。

### openhanako 怎么做

`AutomationPanel.tsx` + `AutomationCard.tsx` + `ScheduleEditor.tsx`：面板按 agent 分组（`AgentTabScroller` 做 tab 横向滚动），卡片折叠/展开，编辑在卡内完成不跳页。入口是侧栏的一条 `sidebar-activity-bar`（图标 + 文字 + `automation-count-badge` 数量），不是设置页深处。这一点值得照抄：**定时任务是高频查看对象，不该埋在设置里**。

### 落地文件

- `static/canvas.html`：`#quickToolbar .toolbar-fixed` 加按钮。
- 新建 `static/js/schedule-panel.js` + `static/css/schedule-panel.css`（和 `mcp-settings.js` 同级同风格）。
- `static/app/skill-library.html`：抽 `renderSchedules`。
- 角标数据来自 `GET /api/schedules?enabled=1`，页面加载时拉一次，执行后轮询刷新。

---

## 5. 浏览器与电脑操作

### 放哪

**(a) 运行时浮卡**：对话面板 `.canvas-agent-messages` 顶部，绝对定位 `top:8px; right:8px`，浮在消息流上方，不占布局。

**(b) 需要接管时的横条**：输入框正上方，通栏，高 40px。

**(c) 截图**：直接作为消息内容渲染（`message.shots[]`），点击走 `workspace-preview` 同款原图查看。

### 长什么样

- 浮卡：`[地球图标] 正在使用浏览器 / example.com [缩略图 64×40] [×]`，高 44px，圆角 10，半透明毛玻璃背景。`×` 只收起卡片，不中断浏览器（openhanako 明确注释了这条语义，别改）。
- 接管横条：浅黄底 + 锁图标 + 文案「这一步需要你登录，完成后我会继续」，右侧「我来操作」按钮（打开受控窗口）和「跳过」。
- 截图：宽度撑满消息体（最大 480），圆角 8，底部一行灰字 `截图 · 12:41 · example.com`。

### openhanako 怎么做

- `BrowserCard.tsx`：聊天区顶部浮动卡，展示 hostname + base64 缩略图，点击打开独立 viewer 窗口，`×` 只做 `setBrowserCardCollapsed`。
- `ComputerUseOverlay.tsx`：全屏接管遮罩，明确哪些操作需要用户自己点。
- 设置里 `BrowserTab.tsx` / `ComputerUseSection.tsx` 负责开关和权限说明，运行时 UI 不重复设置项。

### 落地文件

- `static/js/canvas-agent.js`：消息渲染加 `browserPreviews` 同级的 `shotBlock`；面板里加浮卡与接管横条。
- `static/css/canvas-agent.css`：`.ca-browser-card`、`.ca-takeover-bar`、`.ca-shot`。
- 只在完全访问档位显示浮卡（`GET /api/packs/workspace` 返回的 `access` 判断），受限档位静默不显示。

---

## 6. 通知与产物暂存

### 放哪

**(a) 铃铛**：`canvas.html` 顶栏右上角，紧挨「日志」右侧；铃铛右下角红点 + 数字。

**(b) 通知抽屉**：从右侧滑出，宽 360，覆盖在画布之上，`Esc` 关闭。

**(c) 产物**：消息里的文件卡片（延续现在的链接样式），加一行操作 `打开 / 定位 / 复制路径`。

### 长什么样

- 铃铛：`bell` 图标 18px，有未读时右上角 8px 红点（超过 9 显示 `9+`）。
- 抽屉列表：每条 `图标 + 标题（粗）+ 正文（两行截断）+ 相对时间`，未读左侧 3px 强调色竖条；顶部「全部已读」右对齐。
- 空态：一行灰字「暂无通知」。
- 产物卡片：`[文件类型图标] 名称 · 大小` + 右侧 `打开`（主按钮）`定位`（ghost），复制路径放 hover 的图标按钮。

### openhanako 怎么做

- `ToastContainer.tsx`：轻提示（3–6 秒自动消失），用于「已压缩」「已分支」这类即时反馈。
- `notices/SidebarNoticeSlot.tsx`：重要但不是即时的通知做成侧栏底部卡槽里的卡片，可 dismiss，带 dismiss-key 记忆。
- `chat/FileOutputActions.tsx`：产物文件在消息里就是一组 action 按钮，不新开页面。

### 落地文件

- `static/canvas.html`：顶栏加 `#notifyBtn`。
- 新建 `static/js/notify-center.js`（拉列表、轮询、抽屉渲染）+ `static/css/notify-center.css`。
- `static/js/canvas-agent.js`：产物卡片加 `data-open / data-reveal / data-copy-path`。
- 即时反馈复用现有 `UIKit`/toast，不新造。

---

## 入口总览

| # | 主入口位置 | 组件 | 形态 |
|---|-----------|------|------|
| 1 | 对话输入行（原用量条位置） | 环形按钮 + 上弹菜单 | 常驻，20px 环 |
| 2 | 消息动作行 + 预览页「历史」 | 图标按钮 + 三栏大弹窗 | hover 显形 / 全屏弹窗 |
| 3 | 消息动作行 | 分支图标 | hover 显形，切会话 |
| 4 | 画布顶栏 `toolbar-fixed` | 带角标按钮 + 右侧浮动面板 | 常驻 |
| 5 | 对话区顶部浮卡 + 输入框上方横条 | 浮卡 / 提示条 | 运行时出现 |
| 6 | 画布顶栏右上角 | 铃铛 + 右侧抽屉 | 常驻 |

一句话原则（跟 openhanako 一致）：**高频、和当前动作强相关的放对话现场（输入行、消息行、顶部浮卡）；需要浏览和管理的放面板/抽屉（计划、通知、文件历史）；设置页只放开关，不放日常操作。**

## 建议实现顺序

1 → 6 → 2 → 4 → 3 → 5。理由：环形按钮和铃铛是最小改动、立刻能被看见；文件历史和计划面板是纯新增页面，互不冲突；浏览器最重，最后做。
