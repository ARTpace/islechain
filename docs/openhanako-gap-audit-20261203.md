# 相对 openhanako 的缺口复核（2026-12-03）

对象：`H:\AI-Tools\islechain`（下称"本仓"）对照 `H:\AI-Tools\openhanako`（桌面端前端 `desktop/src/react`，417 个 `.tsx`）。

目的：把"还差什么"从印象变成可复核的事实。**每条缺口都给出了证明它不存在的检索命令**，以及 openhanako 的对应实现位置；照着命令跑一遍即可自行确认。

---

## 1. 结论

确认缺失 8 项，另有 2 项要打折扣（见 §1.1 更正）。**首批 + 第二批 + 第三批第 10 项已落地**（§5 标 ✅）；下表「确认状态」保留当时的判定，不代表现在仍缺：

| # | 缺口 | 性质 | 确认状态 |
| --- | --- | --- | --- |
| 1 | 系统级 computer-use（跨应用鼠标键盘、窗口截图） | 能力级，需新建后端 | 已做（§66） |
| 2 | 手机端 / 配对 / 远程通道 | 能力级，需新建后端 | 已做（§68） |
| 3 | 多通道会话（群里 @ 机器人） | 能力级，需新建后端 | 已做 Telegram 版（§67） |
| 4 | 对话页右侧工作区（待办卡、状态卡、活动卡） | 纯前端 | 确认缺失（`todo_write` 工具已有） |
| 5 | 输入框增强（@文件、斜杠命令、附件条、上下文环、思考等级、选中文本引用） | 纯前端 | 确认缺失（@ 的写法在 `litevideo.html` 有可复用实现） |
| 6 | 文件桌面（文件树 + 编辑器 + 拖放） | 前端为主 | 确认缺失 |
| 7 | 插件组件回写动作 | 前端为主，需轻事件总线 | 确认缺失 |
| 8 | 结构化追问表单（多字段，非是/否） | 前后端 | 确认缺失 |
| 9 | 引导向导 / 悬浮快捷输入 | 纯前端 | 确认缺失 |
| 10 | 记忆整理（dream）界面 | 已有，**不算缺口** | `core/persona_memory_dream.py` + 3 个接口 + 「整理 / 撤销整理」按钮都在 `static/app/skill-library.html`（`path + '/dream'`、`/dream/restore`，第 2147–2175 行） |

### 1.1 更正（同日复核）

第一版结论有两处写错，起因是关键词选得太窄：

- **记忆整理不是缺口**。先前只搜了 `/memory/dream` 与「记忆整理/整理记忆」，而实现里 URL 是 `path + '/dream'` 拼出来的、按钮文案只有一个「整理」字，于是漏判。实际入口与撤销都在 `skill-library.html` 的角色详情「记忆」tab。
- **待办不是"前端零渲染"**。画布 AI（`static/js/canvas-agent.js:294`）收到 `todo` 事件后会在消息体里列一份粗版待办；缺的是**对话生图页**的待办卡与可读性。因此第 4 项收窄为「对话页右侧工作区」。

---

## 2. 核查方法

```powershell
$root='H:\AI-Tools\islechain'
# 统一排除第三方与构建产物，避免 vendor / node_modules 噪声
Get-ChildItem $root\core,$root\routers,$root\static -Recurse -File -Include *.py,*.js,*.html |
  Where-Object { $_.FullName -notmatch '\\(node_modules|\.cache|vendor|dist|build)\\' } |
  Select-String -Pattern '<关键词>' -List
```

---

## 3. 逐项证据

### 3.1 系统级 computer-use —— 确认缺失

```powershell
Get-ChildItem $root\core,$root\routers,$root\requirements.txt -Recurse -File -Include *.py,*.txt |
  Select-String -Pattern 'pyautogui|uiautomation|pynput|pygetwindow|from mss'
# 结果：无命中
Get-ChildItem $root\core -Filter *.py | Where-Object Name -match 'browser|screen|computer|device|input'
# 结果：browser_tools.py、game_browser_sessions.py
```

本仓只有浏览器域内操作（`core/browser_tools.py`：导航、点击、截图都在 Playwright 会话里），没有桌面窗口枚举、屏幕坐标点击、全局快捷键。`requirements.txt` 里也没有任何 GUI 自动化依赖。

openhanako 参照：`desktop/src/react/components/ComputerUseOverlay.tsx`、`desktop/native/HanaComputerUseHelper`、`ComputerUseSection.tsx`。

落地要点：新增 `core/computer_use.py`（Windows 用 `uiautomation` + `pygetui`/`pygetwindow`，截图用 `mss` 或 PIL `ImageGrab`），工具按访问档位过滤（仅"完全访问"暴露），审批走现有三档；前端复用 `canvas-agent.js` 的浮卡样式做鼠标回放提示。

---

### 3.2 手机端 / 配对 / 远程通道 —— 确认缺失

```powershell
Get-ChildItem $root\core,$root\routers,$root\static -Recurse -File -Include *.py,*.js,*.html |
  Select-String -Pattern 'pair_token|pairing|device_registry|设备配对|BridgePanel|WechatQrcode'
# 唯一命中：core\agent_context.py:1  """Bound old tool results while retaining provider tool-call pairing."""
# ↑ 是"工具调用配对"，与设备配对无关（误报）
```

没有配对令牌、设备注册表、扫码入口，也没有面向手机的独立页面（`static/app` 下无 mobile 页）。

openhanako 参照：`MobileApp.tsx`、`components/BridgePanel.tsx`、`core/device-registry.ts`、`core/bridge-session-manager.ts`、`WechatQrcodeOverlay.tsx`。

落地要点：`core/bridge.py`（一次性配对码 → 长期 device token）→ `routers/bridge.py`（`/api/bridge/pair`、`/api/bridge/sessions`）→ 移动端窄屏壳页；WebSocket 已有（`main.py` 的 WS 通道）可直接复用推送。

---

### 3.3 多通道会话 —— 确认缺失

```powershell
Get-ChildItem $root\core,$root\routers,$root\static -Recurse -File -Include *.py,*.js,*.html |
  Select-String -Pattern 'channel_manager|ChannelManager|通道管理|channel_id'
# 结果：无命中
Get-ChildItem $root\tools -Filter *telegram*
# 结果：agent_telegram.py（仅"发消息"工具，无会话路由）
```

openhanako 参照：`core/channel-manager.ts`、`components/channels/{ChannelList,ChannelHeader,ChannelTabBar,ChannelCreateOverlay}`。

落地要点：通道 = 一个外部会话 ↔ 一个内部会话的映射表（`owner/通道/外部会话 id/内部 session id`）+ 入站 webhook/轮询 + 出站推送；先做 Telegram 一条打通，再谈微信。

---

### 3.4 对话页右侧工作区（待办卡/状态卡/活动卡） —— 确认缺失

```powershell
Get-ChildItem $root\static -Recurse -File -Include *.js,*.html |
  Select-String -Pattern 'todo_write|待办' -List
# 结果只有 static\js\canvas-agent.js:560 —— 是压缩提示词里的"待办"二字（误报）
Get-ChildItem $root\core -Recurse -File -Include *.py |
  Select-String -Pattern 'todo_write' -List
# 结果：core\agent_context.py（工具定义）、core\agent_runtime.py（策略放行）
```

工具侧已完整：模型能调 `todo_write` 写待办。画布 AI 收到 `todo` 事件后会在消息体里列一份粗版清单（`canvas-agent.js:294`），**对话生图页则完全没有渲染**，也没有"会话状态卡（token/费用）"和"活动流"。

openhanako 参照：`components/right-workspace/{RightWorkspacePanel,SessionTodoCard,SessionStatusCard,AgentActivityCard,SessionRegistryFilesPanel}.tsx`。

落地要点：~~`todo_write` 落一份 `session_todos`~~ → 已按更省的方式落地（§61）：前端直接吃 SSE `todo` 事件、按会话 id 存 localStorage，不动后端；状态卡与活动卡也已落地（§62），仍缺的只有「文件监听」这一条。

---

### 3.5 输入框增强 —— 确认缺失（有个别可复用实现）

```powershell
Get-ChildItem $root\static\app,$root\static\modules -Recurse -File -Include *.js,*.html |
  Select-String -Pattern 'attachedFiles|附件条|contextRing|上下文环|thinkingLevel|思考等级|selectionQuote|选中引用' -List
# 结果：无命中
Get-ChildItem $root\static\app -Recurse -File -Include *.js,*.html |
  Select-String -Pattern 'slashCommand|斜杠' -List
# 命中 4 个文件，逐条看均为"反斜杠/路径分隔符"的注释（误报）
```

补充：`@` 提及的**实现手法已经存在**，只是没用在对话页——`static/app/litevideo.html` 有 `bindRefMentionMenu(inputEl, mentionEl, {...})`（第 2737 行，绑定在两个编辑框上）。对话页输入框目前只有：技能选择、参数、工具模式下拉。

openhanako 参照：`components/input/{FileMentionMenu,SlashCommandMenu,AttachedFilesBar,ContextRing,ThinkingLevelButton,QuotedSelectionCard}.tsx`、`SelectionQuoteActionSurface.tsx`。

落地要点：把 `bindRefMentionMenu` 抽成 `modules/composer-mentions.js` 供两页共用；斜杠命令表存后端（`/api/chat/commands`），前端只做过滤器；上下文环复用用量接口的 `contextTokens/window` 字段。

---

### 3.6 文件桌面（文件树 + 编辑器 + 拖放） —— 确认缺失

```powershell
Get-ChildItem $root\static -Recurse -File -Include *.js,*.html |
  Select-String -Pattern 'DeskTree|deskTree|文件树|desk-editor' -List
# 结果：无命中
Get-ChildItem $root\static\app -Filter '*preview*','*history*' -File
# 结果：workspace-preview.html（只读预览）、file-history.html（检查点历史）
```

openhanako 参照：`components/desk/{DeskTree,DeskEditor,DeskToolbar,DeskDropZone,DeskCwdSkills}.tsx`。

落地要点：后端已有 `workspace_files`（读写/检查点），只缺树接口（`GET /api/workspace/tree?path=`）与前台页；编辑器可直接用现有 `content-preview` 的 CodeMirror/highlight 资产。

---

### 3.7 插件组件回写动作 —— 确认缺失

```powershell
Select-String $root\static\modules\plugin-widget.js -Pattern 'onChange|postMessage|dispatchEvent|dataset.action'
# 结果：无命中（只渲染卡片 + 「详情」跳转）
Select-String $root\static\js\canvas-plugin-ui.js -Pattern 'postMessage' | Select-Object -First 3
# 结果：沙箱内会向父页发 art-node-form-change / art-node-form-run，但无人接收
```

也就是说：组件能显示、能填，但"填完干什么"没有出口。openhanako 参照：`components/plugin/WidgetButtons.tsx` + `plugin-iframe-ticket-service`。

落地要点：`plugin-widget.js` 接收 `art-node-form-*` → 转成受控动作（插入提示词 / 触发一次生成 / 打开面板），动作白名单写在 `node_catalog` 的 `contributions.widgets[].actions`，避免插件任意调宿主。

---

### 3.8 结构化追问表单 —— 确认缺失

```powershell
Get-ChildItem $root\core,$root\routers,$root\static -Recurse -File -Include *.py,*.js,*.html |
  Select-String -Pattern 'elicitation|ElicitationForm|追问表单' -List
# 结果：无命中
```

现有 `ask_user`/审批只能"是/否 + 一句话"，模型没法一次问清 3 个字段（如"尺寸/风格/是否透明底"）。

openhanako 参照：`components/input/ElicitationForm.tsx`、`SessionConfirmationPrompt.tsx`。

落地要点：新增工具 `ask_form`（JSON Schema 子集：string/enum/boolean/number）→ SSE 事件 `form_request` → 前端出表单卡 → `POST /api/chat/form/{id}`；与审批共用"本会话问一次"记忆。

---

### 3.9 引导向导 / 悬浮快捷输入 —— 确认缺失

```powershell
Get-ChildItem $root\static\app,$root\static\modules -Recurse -File -Include *.js,*.html |
  Select-String -Pattern 'onboarding|引导向导|quickChat|quick-chat|floatingInput|悬浮输入' -List
# 唯一命中：static\modules\chat-preset-guide.js:1  /* Preset onboarding: ... */（注释，误报）
```

openhanako 参照：`onboarding/{OnboardingApp,onboarding-ui,steps/*}`、`QuickChatApp.tsx`、`components/floating-input/FloatingInput.tsx`。

落地要点：引导向导价值一般（现有设置页已能跑通），悬浮快捷输入更适合桌面端；Web 形态建议只做"全局快捷键唤起输入框"（`Alt+Space` 同款），优先级最低。

---

### 3.10 记忆整理（dream） —— 已有，先前判错（已更正）

```powershell
Get-ChildItem $root\core -Filter *dream*            # core\persona_memory_dream.py
Select-String $root\routers\ability_packs.py -Pattern '@router.*dream'
# GET/POST /api/packs/personas/{name}/memory/dream、/dream/restore
Select-String $root\static\app\skill-library.html -Pattern 'dream'
# 2147–2175：整理（POST path + '/dream'）、撤销整理（POST path + '/dream/restore'）
```

结论：整条链路是通的，按钮文案「整理 / 撤销整理」就在角色详情的「记忆」tab。**之前判成"前端缺"是关键词选得太窄**：URL 是 `path + '/dream'` 拼的，按钮文案里没有"记忆"两个字。这条已从缺口清单移除。

---

## 4. 误报排除记录

复核时这些命中都不算已有功能，避免下次重复误判：

| 关键词 | 命中 | 为什么不算 |
| --- | --- | --- |
| `pairing` | `core/agent_context.py:1` | "tool-call pairing"，指工具调用与结果的配对 |
| `待办` | `static/js/canvas-agent.js:560` | 压缩提示词正文，不是组件 |
| `斜杠` | 4 个 JS 文件 | 全是"反斜杠/路径分隔符"的注释 |
| `onboarding` | `chat-preset-guide.js:1` | 文件头注释 |
| `compiled` | `vendor/*` | 第三方压缩产物 |
| `@提及` | `litevideo.html` | 是视频页的 `bindRefMentionMenu`，对话页没用 |

---

## 5. 建议排期

**第一批（2026-12-03 已完成，见 `capability-invocation-development.md` §61）**

1. 对话页待办卡（接 SSE `todo` 事件 + 按会话落 localStorage）✅
2. 输入框 `@` 文件（新 `GET /api/packs/workspace/list` + `/files` 三行模板）✅
3. 斜杠命令最小集（`/files` `/clear` `/new`）✅
4. ~~记忆整理入口~~ 本来就有，撤销该项

**第二批（2026-12-03 全部完成）**

5. ~~对话页右侧工作区其余两块（状态卡、活动卡）~~ ✅（§62）
6. ~~结构化追问表单 `ask_form`~~ ✅（§63，工具名 `ask_user`）
7. ~~插件组件回写动作（动作白名单 + 事件总线）~~ ✅（§64，`contributions.widgets[].actions`）
8. ~~文件桌面（树接口 + 只读编辑器起步）~~ ✅（§65，工作区文件抽屉）
9. ~~右栏「文件监听」小尾巴~~ ✅（§65，mtime 轮询 + 重载提示）
10. 仍缺：文件桌面里的就地编辑与拖放上传（改文件继续走 Agent 的 `fs_write` / `fs_edit`）

**第三批（能力级，单独立项）**

10. ~~系统级 computer-use~~ ✅（§66，对话页桌面控制开关 + 7 个 desktop_* 工具，Windows 本机、完全访问档）
11. ~~手机端 / 配对 / 远程通道~~ ✅（§68，配对码 + 设备令牌 + `app/mobile.html` 简版对话）
12. ~~多通道会话（先 Telegram）~~ ✅（§67，`/api/channels` + 通道会话页 + 后台轮询 + 自动回复）

---

## 6. 复查命令一键版

```powershell
$root='H:\AI-Tools\islechain'
$pats=@{
 '系统级computer-use'='pyautogui|uiautomation|pynput|pygetwindow|from mss|SendInput|EnumWindows|desktop_control'
 '手机端配对'='pair_token|device_registry|设备配对|BridgePanel|WechatQrcode|devices.pair|issue_code'
 '多通道'='channel_manager|ChannelManager|通道管理|channel_id'
 '待办前端'='todo_write'
 '输入增强'='attachedFiles|contextRing|thinkingLevel|selectionQuote'
 '文件桌面'='DeskTree|deskTree|文件树|desk-editor'
 '组件回写'='art-node-form-change'
 '追问表单'='elicitation|ask_user'
 '引导/快捷'='onboarding|quickChat|悬浮输入'
 '记忆整理'='dream'
}
foreach($k in $pats.Keys){
  $h=Get-ChildItem $root\core,$root\routers,$root\static -Recurse -File -Include *.py,*.js,*.html |
     Where-Object { $_.FullName -notmatch '\\(node_modules|\.cache|vendor|dist|build)\\' } |
     Select-String -Pattern $pats[$k] -List
  '{0,-18} {1}' -f $k, $(if($h){($h.Path | ForEach-Object { $_.Replace($root+'\','') }) -join ', '}else{'无'})
}
```

> 说明：`待办前端`、`组件回写` 两项的约定命中点分别是"只有后端"与"只有沙箱发出、无人接收"，判定标准写在第 3.4 / 3.7 节。

---

## 7. 同日补充：角色存储与记忆已对齐（2026-12-03 晚）

这批没在首批清单里，是照着 openhanako「一个角色一个目录 + 文件即真相」补的，`capability-invocation-development.md` §63 / §66 / §69 / §70 有实现细节：

- ✅ 一角色一目录：`personas/<可读名>/`（顾临 → `gu-lin`），内含 `card.json`、`avatar.png`、`memory/`、`revisions/`、`dream.json`；96 个角色全部迁完，哈希目录清零。
- ✅ 角色包导出：`GET /personas/{name}/package` 打 zip。
- ✅ 语义整理（dream）：合并/遗忘/复核/快照撤销，改成真删；面板只留一个「整理」入口。
- ✅ 小组经验写回：跑完登记，整理或巡检时按成员各写 ≤2 条工作经验（§70）。

仍差的部分（对照 openhanako，2026-12-03 晚更新）：

| 差异 | 现状 | openhanako |
| --- | --- | --- |
| 文件桌面就地编辑 / 拖放上传 | ✅ 已补（`/workspace/save`、`/workspace/upload`，`desk-files.js` 编辑模式 + 拖放） | `DeskEditor` / `DeskDropZone` |
| 首次引导向导 | ✅ 已补（`onboarding.js`，三步卡片，只弹一次，可强制重看） | `onboarding/*` |
| 悬浮快捷输入 | 页面内 `Alt+Space` 聚焦输入框（`quick-input.js`） | `FloatingInput` 系统级热键 |
| 微信通道 | 只有 Telegram（`routers/channels.py`） | 微信二维码登录 |
| 手机端 | `app/mobile.html`：配对、会话列表、SSE 对话、角色选择（新会话可选）；仍缺附件上传与产物浏览 | `MobileApp.tsx` + Bridge 配对全流程 |
| 对话/产物归属 | ✅ 角色包已带 `conversations/`（最多 50 条）；产物仍按会话存 | 角色目录内自带会话 |
| 自动整理门槛 | ✅ 10 → 5 条 | 无门槛/按需 |
| 整理耗时反馈 | ✅ 按钮按秒计时 + 阶段提示 + 完成报用时（非真 SSE 进度） | 有进度 |

