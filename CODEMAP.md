# CODEMAP — 功能到文件的索引

> 改代码前先在这里定位，不要全仓 grep。新增或移动文件时**必须同步更新本文件**。

## 依赖方向（公共底座只允许向下依赖）

```
main.py / routers/                                    API 层
        ↓
style_packs / character_packs / artist_packs / content_packs    业务包
        ↓
core/ 的通用底座部分                                   公共底座
        ↓
标准库 / 第三方库
```

通用底座应有真实的多处复用需求，不含工具专属业务概念，不能反向 import 上层业务包。单业务逻辑留在所属分域，多业务通用能力才进入合适的公共模块。
现有 `core/` 也包含按功能分域的业务实现，具体位置以本索引及 [目录约定](docs/repository-layout.md) 为准；不要把“公共底座依赖方向”误解为已经完成全目录分层，或据此擅自搬迁现有入口。

## 根目录文件

UI 强制设计规范：`docs/ui-design-rules.md`；后续功能必须复用基准设计，项目 `AGENTS.md` 已登记读取要求。

画布自治内核（Canvas Autoloop）整合设计：`docs/canvas-autoloop-integration.md`（v0.1 草案，参考 agent-autoloop 的四机制、用 Python 落地；含契约先行 P0、分层目录 `core/autoloop/`、分阶段 P0–P4、测试镜像与开放问题，**未开始实施**）。

角色、技能、成长与小队：`docs/persona-skill-evolution-plan.md`。运行期 `core/persona_runtime.py`、视觉身份 `core/persona_visual.py`、小人形象 `core/persona_look.py`、成长 `core/persona_growth.py`、小队 `core/persona_party.py`、角色卡 `core/persona_card_png.py`，接口 `routers/persona_system.py`、`routers/persona_visual.py` 与 `routers/ability_packs.py`，页面 `static/app/skill-library.html`（入口：主界面侧边栏「素材库」展开菜单末尾的「人设库」项，走 `#frame-skill-library` iframe + `openPersonaLibrary()`，侧边栏保持可见，**不要改成整页 `<a href>` 跳转**；另有对话页「角色技能」抽屉右上角「管理技能库」图标；`persona-island.html` 为旧路径跳转；角色卡的「试聊」标签页已移除，试聊统一在对话页，后端 `/personas/{name}/trial` 接口保留；角色详情页顶部不再有角色切换条，切角色回名册；导入导出收进名称行一个图标按钮，点开浮层才是「导出角色卡 / 导出含记忆 / 导入角色卡」（`toggleCardTransfer` / `importCardFile`），档案卡不再放导出按钮）。前端共用模块 `static/modules/persona-visual-editor.js`（编辑）、`static/modules/persona-visual-plan.js`（注入）、`static/modules/persona-look.js`（像素小人渲染）、`static/modules/persona-look-editor.js`（小人形象编辑）、`static/modules/chat-persona-picker.js`（对话页选角色）、`static/modules/prompt-drawer-personas.js`（角色技能抽屉的角色条，纯字符串、可测）。测试 `tests/test_persona_runtime.py`、`tests/test_persona_visual.py`、`tests/test_persona_visual_plan.cjs`、`tests/test_persona_look.py`、`tests/test_persona_look.cjs`、`tests/test_chat_persona.py`、`tests/test_chat_persona_picker.cjs`、`tests/test_persona_partial_edit.py`、`tests/test_persona_resolve.py`、`tests/test_prompt_drawer_personas.cjs`、`tests/test_persona_memory.py`。便笺与记忆的自动生长：`desk_context()` 把便笺正文和文件清单注入 `trial_context()` 与画布上下文，画布角色可用 `read_desk` / `write_desk` 读写自己的书桌（只追加、带时间戳、正文上限 16000 字）；`POST /personas/{name}/memory/summarize` 手动从最近会话提炼记忆，定时任务的历史结果也算材料；自动记默认开启（角色 `memory_auto: false` 才跳过），由 `core/agent_schedule.py` 每天补一次（每角色每日最多一次，没有对话和任务结果的直接略过），条目带 `source` / `created_at`，内容相同或互相包含的直接跳过。两条写入口约定：`_clean_persona_payload(partial=True)` 只覆盖调用方真正提交的字段（`name/description/prompt/hidden` 带非 None 默认值，部分提交曾把角色岗位规则正文冲成空串），新建仍走全量默认；`resolve_persona()` 对裸名字按 `game→material→studio→custom→chat` 依次试（`chat:` 源已下线，但老卡片/老小队成员仍存裸名字）。

> **角色视觉身份（visual）——角色库跨工具的唯一「长相声明」**：数据形状在 `core/persona_visual.py`（`image_prompt` / `negative` / `loras` / `strength`，参考图与出图模型沿用既有 `ref_images` / `preferred_image_model`，不另立字段），**只加不改**，旧角色与 v1 角色卡自动兼容（缺字段即默认 `soft`）。三档强度：`off` 只聊文字、`soft` 只把外观写进对话上下文由模型自行组织、`strict` 额外强制拼前缀、合并负面词与 LoRA。编译出口 `GET /api/packs/personas/{name}/visual`（`?with_refs=true` 才转 base64 参考图，`routers/persona_visual.py`），任何工具只读这一份，不各自拼装。参考图存 `library/refs/<uuid>.png`（上传缩到 768，`POST/DELETE /personas/{name}/refs`，静态出口 `/api/packs/persona-refs/{filename}`）。注入点：对话生图 `generation-workspace.html` 的 `drawWithConsole`（`personaVisualPlan` → 前缀/负面/LoRA/参考图，任务条显示「已应用」）、画布 AI `static/js/canvas-agent.js` 的 `withPersonaVisual`（只对生成类节点的 job.prompt 拼前缀）、角色上下文 `core/persona_runtime.py` 的 `build_context`（`context_lines` 段落）。角色卡：`export.png` 带 `card_version=3` 与 `visual`，参考图以 `data:image/png;base64,` 内嵌进 `visual_refs`（384px，导入还原到 `refs/`）；`import-card` 同时接受 v1。**携带字段清单收敛在 `routers/persona_system.py` 的 `CARD_FIELDS`**（导出与导入共用一份，含 `identity` / `public_face` / `yuan` / `handoff_rules` / `server_ids` / `allowed_cli` / `trusted_tools` / 模型偏好；装备与模型指向本机资源，跨机器缺失只显示未安装，不阻断导入）。全量功能样本角色卡：`docs/samples/persona-yanqiu.png`（对应角色「砚秋」，写盘结构与接口同源）。`core/persona_runtime.py` 的 `strip_handoff` 只清长度 ≤512 的类路径串，避免把以 `/` 开头的 base64 图当成本机路径抹掉。**边界**：视频生成、画布节点自身直出（不经 AI 面板分派）尚未注入 visual；角色首选出图模型不自动切换（沿用用户在画布/对话里选的模型）。

> **小人形象（look）——角色库的头像语言**：数据形状在 `core/persona_look.py`（`hair/skin/shirt/pants/accent/eye/hat/prop/island`，只加不改），缺字段按**角色 id 的 sha1** 从 `PALETTE`（12 套）补默认——早前前端 `LOOKS[index % 6]` 按下标取色，插一个角色全员换脸，已废弃。颜色只收 `#rgb/#rrggbb/#rrggbbaa`（会拼进 SVG 属性，非法值一律回退）。渲染在 `static/modules/persona-look.js`：`svg()` 浮岛整身（名册、详情、配色按钮）、`avatar()` 只取头部（对话选择器 22px 圆里塞整座岛会糊）。编辑在 `static/modules/persona-look-editor.js`，挂在技能库「小人形象」区（与「出图形象」= `visual` 分开：一个改头像，一个改生成参数）。选项目录 `GET /api/packs/persona-look/palette` 由后端给，前端不复制。头像来源 `avatar_style`：`pixel`（默认）画小人，`portrait` 用 AI 立绘缩略图；`/api/packs/personas` 摘要同时下发 `look` 与 `avatar_style`。写盘只在 `has_look()` 为真且与打开时的值不同时保存（`diff()` 相同返回 `{}`），否则以后调色板更新老角色会被钉死。角色卡 `CARD_FIELDS` 带 `look` / `avatar_style`，导入后头像不退回随机配色。**边界**：`look` 只管头像与名册观感，不参与出图（出图读 `visual`）；改头像不会改生成的长相。

> **提示词设定已并入角色技能库**：旧的账号预设选择器、分组管理、角色风格绑定与 `prompt_skill` / `prompt_style` 字段、`/api/prompt-module/presets|selected-preset|effective-style|groups` 路由、`/api/smart-prompt/presets|selected-preset` 路由均已删除。历史 `slot: prompt` 技能文件仍留在技能目录，但被 `persona_runtime` / 技能库 / 装备面板过滤，不进聊天上下文；AI 提示词生成继续走 `prompt/core.py` 的生成规则预设。

> **卡片即装备槽（拖到卡片即装即用）**：角色详情页「技能」页签里，常驻技能默认 2 张卡片槽、按需技能默认 4 张（`SKILL_SLOTS` / `skillSlotCount`，已装数量超过基础槽数时自动扩槽，并永远保留至少一个空槽）。**没有「添加技能」小按钮**：空槽是虚线占位卡片，点它打开技能选择器，往它（或任何一张已装技能卡片）拖入技能文件夹 / ZIP / 裸 `SKILL.md` 就安装并装到那一槽；拖到已装卡片是替换该槽，拖到卡片间隙则由 `attachSkillDrop` 兜底落到第一个空槽。拖动时只点亮目标卡片，`installSkillIntoSlot` 统一处理「先摘掉另一组同名技能 → 落槽 → 保存 → 刷新」，避免同一技能重复装备。三种来源归一到同一个接口 `POST /api/packs/skills/drop`：文件夹由前端递归读出「相对路径 + File」列表（`static/modules/skill-drop.js`，`webkitGetAsEntry`），ZIP 由后端解（`core/skill_drop.py` 的 `decode_zip`，按扩展名或 `PK` 魔数判定，不信扩展名），裸 `SKILL.md` 直接当单文件装。核心逻辑在 `core/skill_drop.py`：`unpack` → `strip_root`（剥掉最外层目录让 `SKILL.md` 落到技能根，压缩包里多包一层也能装）→ `validate`（路径不得越界/撞 Windows 保留名、不得重名（大小写不敏感）、总量 ≤64 MB、根目录须有非空 UTF-8 的 `SKILL.md` 且 ≤256 KB）→ `install`（先在临时目录装好再改名，中途失败不留半个技能目录）。技能名优先取 `SKILL.md` 的 frontmatter `name`，其次取来源文件夹名或压缩包名。同名技能返回 409 不覆盖。噪音目录（`__MACOSX` / `.git` / `node_modules` / `__pycache__`）在前后端两侧都过滤。测试 `tests/test_skill_drop.py`（核心逻辑 12 例）、`tests/test_skill_drop_endpoint.py`（真实接口端到端）、`tests/skill-drop.test.cjs`（前端目录读取 5 例）、`tests/test_skill_drop_slot.cjs`（卡片槽位：固定槽数 / 空槽点击 / 单卡拖入 / 落槽与替换 / 空白兜底）。

> **角色详情其余页签沿用同一套卡片语言**：`static/app/skill-library.html` 的「装备 / 档案 / 记忆」页签与技能区统一——卡片恒等 72px、文字单行省略且完整内容挂 `title`、解释性长文案一律挂 `title` 不常驻、破坏性操作一律两段式、开关统一 `role=switch` + `aria-checked` 的 `.skill-toggle`。装备页 `EQUIPMENT_SLOTS = 4` + `equipmentSlotCount()` 默认 4 张卡片槽（`makeEmptySlot` 与技能区共用），已装卡片 `makeEquipmentCard` 复用 `.compact-skill.skill-slot`，移除时从 `p.raw.server_ids` / `allowed_cli` 摘掉 id 再 `savePersona`，补上「能加能删」闭环；档案页 `renderSetup` 三项事实改成 `.dossier-facts` 每项独占一行（标签与值同一行）；「角色指令」不折叠、过长用 `.dossier-scroll` 滚动；「工作规范 / 交付与验收」合并成一个 `.dossier-rule-area` 参数框——显示时拼接 `standards`+`acceptance`，保存时按单字段上限 4000 切回两字段，不改后端契约；详情页顶栏整行收起，`#backBtn` / `#primaryAction` 移进 hero 图标组并统一图标化（`syncDetailActions()` 管状态、`renderChrome()` 管归位），同时删掉 `renderPromptTab` 与整套未入 DOM 的影子 UI；记忆页 `renderMemory` / `renderCharacterNotes` 把自动记改成开关、列表加「暂无记忆」空态、合并与删除不再弹系统 `confirm`。仍是桌面端应用，平板式应用只作设计参照。**踩坑**：`renderDetail()` 会先把 `#primaryAction` 移进尚未插入文档的 hero，此时 `getElementById` 返回 null，故 `syncDetailActions(p, node)` 支持显式传节点并对 null 静默跳过（2026-11-29 修「点卡片报 Cannot set properties of null (setting 'className')」）。**测试** `tests/test_detail_tabs.cjs`。**2026-12-02 文本框预览/放大**：人设库详情「怎么做事」与角色详情「角色指令 / 角色规则」都支持 Markdown 预览（`renderSetup` 内 `mountMdField` 包装 textarea、人设库 rail 走 `railState.promptPreview`），复用 `js/canvas-agent-markdown.js` 的 `CanvasAgentMarkdown.render`；编辑/预览两态锁 200px 等高（`css/persona-library-rails.css` 末尾规则）；文本框右下角 `.md-expand`（`ICONS.expand`）打开 `<dialog id="bigTextDialog">` 居中大界面，顶层 `openBigText()` 管理编辑/预览、字数与保存回写，Esc/遮罩关闭与焦点归还按公共弹窗语义。背景：`StudioTextDialog.ask` 仅单行 input，不支持多行与 Markdown 预览，故保留页面专属弹窗而非复制其函数。

> **对话页直接选角色（`persona_id` 走 ChatRequest）**：`main.py` 的 `ChatRequest.persona_id` 只在**新建会话**时生效，`routers/chat.py` 的 `resolve_persona_id()` 统一裁决——会话已绑角色则以其为准，请求带别的角色直接 409「该会话已绑定其他角色，请新建对话」，避免中途换人设和上文历史打架。`/api/chat/stream` 与 `/api/chat` 两条路都在 `persona_id` 存在时用 `read_persona` + `trial_context` 装配人设，并按角色已装备的 MCP 范围启用只读工具；文本路径统一走 `core/persona_visual.py` 的 `compose_system(人设, image_protocol)`，所以角色会话里出图协议不再被吞。前端 `static/app/generation-workspace.html` 顶栏 `#chatPersonaControl` 挂 `chat-persona-picker.js`：`pendingPersona`（首句未发出前的预选）与 `conversationPersona`（会话记录）由 `personaForRequest()` 合并成 `activePersonaId()`，请求体与 `image_protocol` 全部读它；`meta` 事件回填 `persona_id` 后预选转正。已有内容的会话换角色会先 `confirm` 再 `startNewChat()`，旧对话留在对话历史里。**模型归属**：对话页模型以页面上选的为准，角色的 `preferred_chat_model` 只在用户没选模型时兜底且渠道必须可用（`routers/chat.py` 的 `usable_channel` / `preferred_model_update`，试聊页 `routers/ability_packs.py: stream_persona_trial` 同一套降级），不可用则静默回退，不把对话变成「未配置 Key」报错。**旧后端可见**：`loadPersonaVisual` 在 `/visual` 返回 404/405 时把 `#chatPersonaHint` 显示成「角色形象 · 服务需重启」——「选了角色回答没变」先看这个信号，那是服务没重启，不是人设写错。**顶栏不放形象开关**：出图形象由角色自己定义（技能库「出图形象」），对话页只做数据读取与异常提示，避免「同一角色两种样子」的错觉。

UI 试点实施记录：`docs/tool-ui-pilot-progress.md`；本地静态确认稿位于 `artifacts/ui-prototypes/image-tools/`，尚未接入生产页面。

应用 UI 复用后续开发计划：`docs/tool-ui-reuse-development.md`（待实施，首批为抠图与高清修复；不代表组件已交付）。

项目结构、公共组件复用与分阶段重构计划见 [项目优化开发方案](docs/project-optimization-plan.md)（分批实施，验收状态见文档）。

本轮自动检查及登录后界面验收结果见 [优化回归测试记录](docs/optimization-test-report.md)，包含未通过项和未验证范围。

公共聊天组件：`static/css/zimage.css`、`chat-layout.css` 保持样式顺序；`chat-media.js` 按图片自然尺寸适配；`chat-transcript.js` 提供容器隔离的消息、思考过程、时间与流式正文展示。`chat-actions.js` 的 `create` 返回直接消息操作、复制与 dispose，页面通过重发/输入/提示词/删除回调装配业务。

会话与传输：`chat-conversations.js` 管理历史分页缓存、createLoader 的读取取消/乱序隔离，以及 createPersistence 的图片保存、消息删除、pending 写入与旧账号写入保护。`chat-session.js` 提供 request（登录/422 不降级）、readEvents（SSE 解码与 reader 释放）和 createWaitMonitor（等待计时/空闲超时）；正常结束、失败降级与 finally 均停止旧等待监控。`chat-image-generation.js` 管理控制指令与逐批提交/保存顺序。模型/参数、引擎和消息节点绑定留在页面。验证入口：`test_chat_{presentation,stream,actions,request,conversations,persistence,session,wait,generation}.cjs`。

缓存页面生命周期：`page-lifecycle.js` 提供 register、setActive、setFrameActive、canDispose、canReleaseFrame 与 poll(callback, delay, {onError})。poll 在隐藏时暂停、不重叠异步调用、异常后继续且销毁时释放，不能单凭该钩子允许淘汰。画布与未知草稿页面保守缓存。11 个工具页接入健康/队列展示轮询，zimage 自动生成按钮展示刷新也接入；实际任务、录音和保存不暂停。`chat-outline.js` 提供重复挂载保护与 dispose。验证：`test_page_lifecycle.cjs`、`test_page_poll.cjs`、`test_chat_outline.cjs`。

平台配置：`providers/config.py` 管理 ProviderStore、规范化与公开字段；`catalog.py` 为推荐目录；`schemas.py` 为请求契约；`upstream.py` 为上游模型发现与唯一分类实现，均不导入 main。配置路由直接依赖对应模块；main 保留兼容导出，认证/用户上下文仍由入口装配。`tools/api_compat.py` 提供请求地址与密钥清理兼容；`core/json_store.py` 提供原子 JSON 写入。验证：`test_provider_config.py`、`test_provider_upstream.py`、`test_json_store.py`。

资源版本：`scripts/asset-versions.mjs` 自动发现 HTML 直接引用的本地 JS/CSS，显式处理主题叶资源→js/theme.js→theme.js，再更新 HTML 与 `static/asset-versions.json`；忽略 `.pre-*.html` 历史快照，`--check` 不写文件。CI/桌面源码装配检查版本；不打包或重排原生脚本。其他运行时拼接路径仍归各入口管理。验证：`tests/asset-versions.test.mjs`。完整验收缺口及两项既有测试替身失败详见优化方案。

| 文件 | 职责 |
|---|---|
| `main.py` | FastAPI 主入口：应用装配、认证中间件、生成/对话/画布/资产等核心路由（近万行，拆分中） |
| `CODEMAP.md` | 本文件，功能索引 |
| `CONTEXT.md` | 领域术语与文件存储约定 |
| `CLAUDE.md` | AI 协作规则 |
| `README.md` | 项目说明与快速开始 |
| `启动.bat` | Windows 双击启动（唯一保留在根目录的脚本） |
| `api_providers.json` | API 提供商配置（含自定义中转，属个人数据，打包时排除） |
| `requirements.txt` / `requirements.lock` | 依赖清单 |
| `ruff.toml` | 代码风格配置 |
| `esbuild.config.js` | 前端打包配置 |
| `pack-exclude.txt` | 打包排除规则 |

脚本类文件在 `scripts/launcher/`：`start.bat`、`安装依赖.bat`、`python-env.bat`、`start_all.bat`、`bootstrap-python.ps1`。

## 公共底座 `core/`

| 模块 | 职责 |
|---|---|
| `user_paths.py` | 数据根（`ISLECHAIN_HOME` > `ART_CANVAS_HOME` > 系统用户数据目录）、角色域统一布局 `ABILITY_LAYOUT` / `ability_path()` / `ability_subpath()`、旧 `accounts/` 数据一次性迁移、原子安全复制与迁移冲突重试（重试来源限当前工程/用户根）；项目内路径的唯一来源 |
| `agent_contracts.py` | Agent 共享枚举、工具描述、策略上下文、审批与运行记录契约 |
| `agent_policy.py` | 账号、角色、技能、工作区和单次授权交集，风险分级与默认拒绝 |
| `agent_tools.py` | ToolGateway：工具 schema、范围、审批、超时、取消与审计脱敏；handler 异常只保留固定安全摘要 |
| `agent_store.py` | owner 隔离的持久运行、manifest、步骤/工具调用、事件游标与恢复校验；历史失败/拒绝仅在 `side_effect=none` 时允许恢复 |
| `agent_event_bus.py` | 进程内画布、小队运行和定时任务元数据订阅，按账号分发运行更新，缓冲区溢出后通知订阅方刷新 |
| `agent_schedule.py` | 角色一次性、间隔及 Cron 调度，按账号隔离的书桌投递。执行租约和内容指纹持久化，重启后可识别已领取的投递。人设库「任务」标签由 `skill-library.html` 的 `renderRoleSchedules` 接入 |
| `schedules.py` | 计划任务（画布工具 `schedule_*` 与顶栏「计划」面板共用）：一任务一 JSON、五段 cron 校验并实算 `next_run`、默认 `UTC+480`；面板接口只做列表/立即执行/启停/删除，新建统一走对话工具 |
| `context_window.py` | 上下文预算与压缩：`estimate_text_tokens`（中文 1 字 1 token、其余 4 字符 1 token）、`estimate_message_tokens`（图片 850）、`model_window`（gemini 1M / claude 200k / qwen 131072 / 默认 128k）、`budgets`（扣 `OUTPUT_RESERVE=8000`，`COMPACT_AT=0.85`）、`plan_history(..., pair_aligned)` 按预算从新往旧切 `recent`/`older`（当轮必留、角色会话成对保留）、`needs_compaction`、`digest_messages`、`build_summary_material`、`context_stats`；`routers/chat.py` 用它替代 `messages[-30:]`，`routers/canvas_tasks.py` 的 `GET /api/conversations/{cid}/context` 与 `POST .../context/compact` 供上下文环读数和手动压缩 |
| `checkpoints.py` | 文件检查点与撤销：写入前快照 `checkpoints/<owner>/<date>/<run>/`，15 分钟同段归并，单文件 2 MB、保留 7 天、总量 500 MB，`history` / `detail` / `undo` 供文件历史页与 `fs_undo` 共用；显式传 `root` 的沙箱写入不拍快照 |
| `notifications.py` | 站内通知：`notifications.json`，单账号最多 200 条、每 60 秒限 3 条（按 owner），供 `notify` 工具与顶栏铃铛共用 |
| `staged_outputs.py` | 产物暂存：工作目录文件复制到 `outputs/<YYYYMMDD>/`，重名自动 `-2`，单文件 20 MB；`stage_file` 工具与产物列表/预览接口共用 |
| `browser_tools.py` | Playwright 受控浏览器：`browser_open/snapshot/click/type/screenshot` 五工具，单会话串行、闲置 15 分钟关闭、默认有头；快照给元素打 `data-isle-idx` 供 `@序号` 点击，截图落 `browser/<run>/shot-NN.png`（≤40 张）；仅「完全访问」档位注册与放行 |
| `agent_usage.py` | 按账号保存模型与生成用量，供 Agent 用量接口及生成数据页汇总 |
| `agent_web.py` | 画布「联网」和 `/browse` 共用 `web_fetch`，指定地址时返回带标题和链接的快照，并逐跳校验重定向。Brave Search 沿用付费审批 |
| `agent_plugin_tools.py` | 画布按请求选用已安装的声明式文本插件版本，通过工具网关校验并执行 |
| `agent_context.py` | 已完成工具轮次的模型摘要、本地裁剪及任务步骤清单契约，画布和小队共用 |
| `canvas_agent_prompt.py` | 画布系统提示从 `core/agent_prompts/` 装配。当前任务、节点类型和服务名决定 ComfyUI、插件与 DCC 模块，安全规则置底。 |
| `agent_runs.py` | RunManager：幂等提交、状态机、预算、显式取消和运行报告；工具派发/结果持久化，按副作用映射失败/拒绝状态，敏感键先按完整原名判断再截断，camelCase 内联凭据与审批参数按上下文有界脱敏，取消接口保留已成功记录并返回报告 |
| `agent_runtime.py` `agent_model_response.py` | 共享工具循环及模型响应读取，供画布、聊天、小队和代码候选调用。MCP、画布查询、提案、Unity 地表、DCC 投递与回收、ComfyUI 测试与取消、安装任务重试与取消、节点插件安装走 `ToolGateway`。ComfyUI 版本安装、重启及可信 worker 测试沿用专用审批 |
| `canvas_agent.py` `canvas_proposal.py` | 画布请求装配、工作流草案与连线校验，供画布和 Blender 请求使用 |
| `agent_approvals.py` | 审批创建、owner/run 绑定、参数与版本绑定、过期和单次消费 |
| `user_backups.py` | 用户数据 ZIP 备份、清单与 SHA-256 校验、恢复预览、原子发布且只补缺失的安全合并恢复 |
| `data_lifecycle.py` | 普通运行日志与派生媒体预览的保留计划、只读预览、计划指纹确认清理；活动注册表异常时拒绝删除，媒体引用保护，审计落 `logs/lifecycle/` |
| `media_paths.py` | 媒体落盘路径推导，层级为 `owner/type/feature/date`；类型自动登记 |
| `media_migration.py` | 旧版媒体目录结构迁移 |
| `preset_manager.py` | 提示词预设库读写，基线 + 用户覆盖层双层 |
| `feature_access.py` | 功能开关与访客模式降级判定 |
| `smart_prompt.py` | 提示词增强（LLM 改写），API 平台配置 |
| `wildcard_engine.py` | 通配符（wildcards）展开与导入 |
| `random_source.py` | 随机数据源：角色/画师/预设，统一走内容包 |
| `generation_data.py` | 生成记录与统计 |
| `genre_registry.py` | TTS 音色/体裁注册表 |
| `smart_tts.py` | 语音合成（LLM 直调） |
| `image_cutout.py` | 图像抠图 |
| `sprite_forge.py` | 动作精灵的确定性处理链：ffmpeg 定帧抽帧、纯色底抠像（numpy+PIL，不依赖 scipy）、统一比例基线对齐与质检（脚底/水平/尺度漂移）、图集与 animation.json / Godot `.tres` / GIF 导出。二维组织＝**动作 × 朝向**（`ACTION_CATALOG` × `VIEW_CATALOG`：front/side/back，每向需要自己的定稿立绘，视频模型不会自己转身），提示词按朝向补「全程不转身」，导出动画名 `<动作>-<朝向>`。只吃本地素材，不调模型；页面 `static/app/sprite-forge.html`，接口 `routers/sprite_forge.py` |
| `lan_sharing.py` | 局域网共享与访问控制 |

> **角色域数据统一布局（2026-11-29）**：角色全局共用，**不再按账号隔离**。角色数据只认 `<数据根>/ability-library/`：本体 `personas.json`；附属数据 `personas/<sha256(角色id)>/{memory/facts.md, desk.json, files/}`；以及 `skills/`、`refs/`、`thumbnails/`、`growth/`、`schedules/`、`party-runs/`、`agent-template-packs/`、`parties.json`、`auto-memory.json`、`smart-prompt/{config.json, presets/}`。路径只经 `core/user_paths.py` 的 `ABILITY_LAYOUT` 键解析（`main.ability_path(key)` 薄包装，运行时读 `USER_DATA_DIR`，覆盖它即可隔离测试），业务模块不自己拼字符串。启动时 `migrate_legacy_persona_data()` 一次性把旧 `accounts/*/persona-memories`、`agent-schedules`、`smart-prompt-config.json` 等**复制**进新布局（admin 优先、不覆盖已有、旧目录原样保留、`.persona-layout-migrated` 防重复）。**非角色域**（会话、素材库、提示词字典、抠图、tts_voices）仍按账号存放，登录鉴权体系不变。`core/agent_schedule.py` 直接扫描全局 `schedules/` 和角色事实目录，兼容旧 JSON 的迁移入口；自动总结的状态也只留一份 `auto-memory.json`，账号目录仅作为会话来源遍历。**测试** `tests/test_user_paths.py`（子进程隔离 `ART_CANVAS_HOME`）。

## 业务包

| 包 | 职责 | 关键文件 |
|---|---|---|
| `content_packs/` | 内容包通用层：清单校验、zip 安全导入导出、扫描、官方目录。**不持路径常量**，路径由调用方传入 | `manifest.py` `packer.py` `scanner.py` `catalog.py` |
| `style_packs/` | 风格包：分类文件读写、用户覆盖层（overlay）、官方包安装 | `store.py` `paths.py` `catalog.py` |
| `character_packs/` | 角色包：索引层 + 详情分片双轨（首屏只读索引） | `store.py` `schema.py` `paths.py` |
| `artist_packs/` | 画师包：单索引层 + 缩略图代理落盘缓存 | `store.py` `schema.py` `thumbs.py` |

## API 路由 `routers/`

| 域 | 文件 |
|---|---|
| 认证与用户 | `auth.py` `user_assets.py` `user_data.py`（本机管理员备份、恢复与迁移冲突入口）`data_lifecycle.py`（本机管理员清理计划与显式确认执行）；局域网访客由 `_host_only` 拦截。用户表路径由 `main.users_file_path()` 在**调用时**解析，`main.USERS_FILE` 只是导入期默认值。测试要隔离账号必须把 `main.USER_DATA_DIR` 或 `main.USERS_FILE` 显式指到临时目录：2026-11-29 曾因只改 `USER_DATA_DIR`、`USERS_FILE` 仍是真实路径，`main.save_users({'tester': …})` 把真实 `users.json` 覆盖成测试夹具，全部账号登录报「用户不存在」）。忘记密码走**本机自助重置**：`POST /api/auth/recover`（登录页「忘记密码」弹窗，只要用户名 + 新密码）要求 `client.host` 是回环地址（`auth._is_local_request`，去 `::ffff:` 前缀）且 `Origin` 的协议、主机、有效端口与本机请求完全一致（`auth._same_origin`，挡 CSRF）；局域网访客另有 `_host_only` 拦 `/api/auth/recover`。账号不存在时会顺手重建（`admin` 自动是管理员），重置会清空该账号旧 token。`core/recovery.py` 的 `recovery-code.txt` 只是可选后路：请求里填了 `code` 才校验，不填不影响本机重置（早期版本强制恢复码，2026-11-29 因本机判定过严 + 旧进程 404 被前端误判成「非本机」而卡死，已放宽）。测试 `tests/test_auth_recover.py`） |
| 在线生成 | `online_gen.py` `ms_generate.py` `modelscope.py` `runninghub.py` `ideogram4.py` `jimeng.py` |
| ComfyUI | `comfyui.py` `canvas_comfy.py` `workflows.py` `workflows_legacy.py` `interrogate.py` |
| 无限画布 | `canvases.py` `canvas_tasks.py` `canvas_workflows.py` `smart_canvas.py` |
| 对话 | `chat.py` |
| Agent 运行时 | `agent_runs.py`（运行列表、详情、事件、显式取消、报告与恢复检查；`GET /api/agent/runs/events/stream` 为本机登录账号推送实时元数据；取消响应带 `canvas_matches`）、`mcp_tools.py`（画布运行提交与 NDJSON SSE；校验原始画布指纹与 snapshot 一致，运行目标仅存规范化 SHA-256） |
| 资产与媒体 | `assets.py` `asset_library.py` `media_ops.py` `gallery.py` `output_ops.py` `output_zip.py` `shared_folders.py` `proxy_download.py` |
| 内容包 | `characters.py` `artists.py` `content_pack_routes.py`（路由工厂，三种包共用 5 个同构端点） |
| 提示词 | `presets.py` `prompt_libraries.py` `prompt_dict.py` `wildcards.py` `smart_prompt.py` `random_sources.py` `translate.py`（`smart_prompt.py` 的 `/api/smart-prompt/config` 经 `_config_file()` → `main.smart_prompt_config_path()`，与 `core/smart_prompt.py` 共读同一份按账号隔离的配置；2026-11-29 从 main 拆出时漏定义该函数导致 500，已补齐并加回归测试 `tests/test_smart_prompt_config.py`，同时校验两个设置页的 vendor 脚本路径；本地 vendor 化的 Play CDN 已静默官方「请勿用于生产」警告，两页缓存版本同步为 `20261129001`） |
| 训练与 LoRA | `training.py` `lora_manager.py` `lora_scan.py` |
| 其它 | `config.py` `history.py` `tts.py` `poster.py` `angle.py` `generation_dashboard.py` `cli_tools.py` `restart.py` `static_files.py` `animadex.py` `sprite_forge.py`（`GET /api/sprite-forge/actions|prompt`、`POST /api/sprite-forge/process|pack`；动作视频由页面调既有的 `/api/canvas-video` 生成，这里只做本地加工与导出） |

## 前端 `static/`

### 页面

| 页面 | 文件 |
|---|---|
| 主控制台 | `index.html` |
| 登录 | `login.html`（结构）+ `css/login.css`（样式）+ `js/login.js`（交互）+ `js/login-bg.js`（极光背景，预设注册表，颜色跟随主题调色板） |
| 在线生图 | `online.html` |
| 智能对话 | `gpt-chat.html` |
| 无限画布 | `canvas.html`、`canvas-list.html`、`smart-canvas.html` |
| 资产库 | `asset-manager.html` |

独立 ComfyUI 应用在 `static/app/`：`generation-workspace.html`（生图）、`klein.html`（编辑）、`angle.html`（3D 视角）、`cgstyle.html`、`2dstyle.html`、`rmbg.html`（抠图）、`yichuwuti.html`（移除物体）、`gaoqingxiufu.html`（高清修复）、`kuotu.html`（扩图）、`promptgen.html`（反推）、`textmatting.html`（文字抠图）、`watermark-removal.html`、`poster.html`、`tts.html`、`litevideo.html`、`training.html`、`generation-dashboard.html`、`chat-gen.html`、`studio-chat.html`、`sprite-forge.html`（动作精灵：定稿立绘 → 多动作图生视频 → 抽帧抠像对齐 → 图集与引擎导出，`#frame-sprite-forge` + `switchUI(this,'sprite-forge','comfy')`）。

> **共享 UI 原语与组件原型（2026-11-29 起）**：`static/css/ui-kit.css` 提供 7 个原语（工具条 / 卡片 / 表单行 / 上传区 / 进度 / Toast / 模态 / 空态，只引用 `--ui-*` token），`static/modules/ui-kit.js` 暴露 `window.UIKit`（`toolbar` / `card` / `toast` / `confirm` / `progress` / `dropzone` / `empty`），原型展示页 `static/app/ui-kit-preview.html`（组件索引 + 变体 + 可点交互 + 代码复制；主界面入口是「应用」菜单末尾的「组件库 UI Kit」，外壳里对应 `#frame-ui-kit` 与 `switchUI(this,'ui-kit','comfy')`）。新页面必须按 `studio-ui.css` → `ui-kit.css` → `ui-kit.js` 顺序引用，页面自有 `<style>` ≤ 200 行且不得重定义共享选择器。原型页按功能分六大类共 29 组：`01 表单与输入 / 02 容器与布局 / 03 反馈与状态 / 04 数据与内容 / 05 工具页组合 / 06 画布节点`（编号 `1.1` = 第 1 类第 1 组）：同一功能的所有现存写法并列在同一组，组头标注「现存几种写法 · 合计多少处」，点「现状位置」展开 `文件:行号` 清单（数据来自 `docs/ui-kit-inventory.json` 全量扫描），路径可点击复制，供后续逐条统一。ui-kit.css 目前覆盖 7 个结构原语 + 15 个控件/变体（`.ui-select/.ui-check/.ui-radio/.ui-stepper/.ui-range/.ui-search/.ui-banner/.ui-log/.ui-grid-wall/.ui-tile/.ui-file-item/.ui-steps/.ui-compare/.ui-ctxmenu/.ui-spinner` + `.ui-badge--ok/warn/error/muted`、`.ui-status-dot--ok/warn/error`、`.ui-btn-danger/.ui-btn-sm/is-loading`），JS 侧新增 `UIKit.range/stepper/compare/ctxmenu/log/node`。画布节点壳 `.ui-node`（head / title / actions / port / body / resize，媒体变体 `--media`、分组变体 `--group`）用 `UIKit.node({title,icon,status,actions,ports,resize,variant})` 生成，节点体内继续复用上面的控件；`static/js/canvas.js:6537`、`static/js/smart-canvas.js:7183/7926/7994` 的 3 套壳是待替换对象，`static/js/canvas-color-tags.js` 已改为走 `UIKit.nodeShell(el)`（`shell.actions` / `addOverlay` / `titleText()`，未加载 UIKit 时有最小回退），不再直接读 `.node-head > div`；`UIKit.nodeShell()` 同时兼容新壳 `.ui-node-head/-title/-actions` 与老壳 `.node-head/.node-title/尾部 flex 容器`。原型页现为六大类 34 个区块 / 33 组对比 / 61 张整合卡 + 每组一行词典规范，新增 1.8 图标按钮、1.9 设置行、1.10 下拉菜单、4.7 对话气泡；每张变体卡上方是「真实外观」（同源 iframe + 该页面自己的样式表 + lucide 图标补画），结构图折叠在下方。
每组另有「并排看 N 种写法」：用脚本从各页面真实 DOM 抽出结构图（`docs/ui-kit-variants.json`，方框＝元素、标签＝类名、斜纹＝图片、蓝底＝按钮），配“节点数 / 嵌套深度 / 含按钮·图片·输入·进度”与一句「建议基准 + 理由」，点卡片即复制源码位置（一写法一行、右列整幅结构图，横排/竖排按真实排版还原）；结构图生成脚本思路见 `docs/ui-reuse-migration-plan.md` §13.1。方案 `docs/ui-reuse-migration-plan.md`，规范 `docs/ui-design-rules.md`。

> **MiniMax H3 Image 接入**：`workflows/text2image/minimax-h3-image.json`（文生图）+ `workflows/image-edit/minimax-h3-image-edit.json`（图像编辑），均为 API 格式精简版（LCM 祖先采样 / BasicScheduler simple 6 步 / 无 CFG，T8 提示词扩写默认旁路）。节点契约：`3`=UNETLoader、`4`=CLIPLoader、`5`=VAELoader、`23`=PrimitiveStringMultiline(`value`)、`144`=MiniMaxH3ImageConditioning(`width`/`height`/`images.image_N`)、`158`=RandomNoise(`noise_seed`)、`132`=SaveImage；编辑工作流另有 `14`=LoadImage，尺寸 0 表示按参考图推导。权重名以 ComfyUI `models/diffusion_models` 与 `models/text_encoders` 实际文件为准。前端注入在 `static/modules/image-generation-workflow.js`（含从其它模型切来时恢复默认 UNET），生图页显示名在 `static/app/generation-workspace.html`，编辑页入口在 `static/app/klein.html`，可见性开关在 `static/modules/model-visibility.js`。

> **本地分辨率档位（含 4K）**：`static/modules/generation-controls.js` 的 `RES_OPTIONS` / `setResMax()` / `getSize()`（1K=1024 … 4K=4096，align8）；`static/app/generation-workspace.html` 的 `LOCAL_RES_CAPABILITY` 表按工作流能力放档（MiniMax H3 → 4K，其余本地模型仍 2K），`updateParamsUI()` 负责生成下拉并把残留高分辨率档 clamp 回模型上限。MiniMax 节点 `144` 的 **32 对齐**由 `image-generation-workflow.js` 注入；`main.py` 的 `144` 分支对 `MiniMaxH3ImageConditioning` 不再用 `req.width/height` 覆盖，避免破坏对齐和图像编辑流的 `0`（按参考图推导）。新增支持 4K 的工作流只需往 `LOCAL_RES_CAPABILITY` 加一条。

> **参数面板「速度模式」档位选择**：多档模型（同 title 的多份工作流：`qwen-image-2.1` 基础/`-fast`/`-turbo`、`moss-image-sft` 基础/`-fast`/`-4step`、`boogu` 基础/`-turbo`）的档位此前只能在模型菜单行内切，参数面板里没有入口。现由 `static/app/generation-workspace.html` 的 `localTierOptions()`（复用 `ModelPicker.localRows()` + `findRow()`，**不再自己判文件名**，因此自动继承可用性过滤与档位排序）产出选项，`localTierHtml()` 用 `renderQualityDropdown` 渲染一个隐藏的 `#tierMenu`（`dataKey=tier-key`，`onChange=setLocalTier`），`updateParamsUI()` 每次重建控制栏时按需插入；`setLocalTier(name)` = `switchWorkflow(name)` + 同步 `#modelMenu` 选中态 + `renderUnifiedModelMenu()`，`switchWorkflow()` 末尾的 `updateParamsUI()` 反向刷新下拉，故面板与模型菜单**双向同步**。`#tierMenu` 已加入 `GenerationControls.setMenuIds()`。`static/modules/generation-options-panel.js` 按菜单 id 含 `tier` 识别为「速度模式」section（顺序：比例 → 分辨率 → 速度模式 → 质量参数 → 数量），并把它排除在顶部胶囊「比例 · 分辨率 · 数量」摘要之外（避免「高」被误读成画质）。另修两处面板边界：选项会重建控制栏时原点击目标脱 DOM 被误判成「点外面」，改为下一轮事件循环复位 `choosing` 并忽略 `event.target.isConnected === false`。
>
> **「速度模式」全站统一（v=20261115004）**：档位判定与选项生成收拢到 `static/modules/model-picker.js` 一份实现——`tierOfWorkflow()`（后缀，`-turbo/-fast/-Nstep`，任意 `-Nstep` 都算极速，不再只认 4/6 步）、`tierOfItem()`（**config.json 声明 `"tier"` 优先**，后端 `routers/workflows.py` 的 `/api/workflows/builtin` 把 `tier` 透出，特殊命名或中文档位名不必改代码）、`localRows().tiers`（每档 `{name,tier}`）、`tierOptions(source, current)`（`source` 传工作流数组或已筛过的行都行；按 高→低→极速 排序、同名档位去重、当前档优先占位；单档模型返回 `[]`，宿主据此整组隐藏）。各宿主只渲染、不判断：文生图 `generation-workspace.html` 的 `localTierOptions()` 直接转发 `tierOptions`；画布生图节点 `static/js/canvas-generation-node.js` 把原来的「模型质量」改为「速度模式」（`renderParameters` 在分辨率之后、`renderAdvanced` 也在顶部各放一份，切档后 `redraw()` 立即刷新分辨率上限），ideogram4 的真·画质参数改名「质量参数」以区分档位；纹理重绘 `texture-repaint.html` 与 rodin3D 图片工具 `rodin3d-image-tools.js` 在模型名后带 `· 档位`（后者对同名档位去重，避免下拉里出现三条一模一样的「本地 · Qwen-Image 2.1」）；图片编辑 `klein.html` 原来写死一个只在 Qwen 2.1 出现的「质量」下拉（High/Fast/Turbo），现改为通用「速度模式」——数据源是 `WORKFLOW_FILES` 的 `<模型>_fast / _turbo / _Nstep` 命名约定（并补上 `moss_4step`），多选模型时控件作用于第一个有多档的选中模型，档位存 `localStorage.edit_model_tiers`（旧 `qwen21_edit_quality` 自动迁移），`getWorkflowForModel()` 按档位取工作流、档位文件没加载成功时退回母模型。单测 `tests/model-picker.test.mjs` 覆盖后缀/配置/归并/去重四类规则；端到端 `scratch/2026-11-15_model-availability/verify_klein_tier.py` 12/12。

> **对话生图：对话模型不可用 → 自动降级为直接出图（v=20261115005）**：`static/app/generation-workspace.html` 的 `sendChat()` 原先在对话渠道不可用时直接把后端的 `未配置 COMFLY_API_KEY…` 摊在气泡里。现在两条路径都收敛到「右键直接出图」：① **前置判断** `chatUnavailableReason()` 读 `window.ModelAvailability` 快照（`isProviderAvailable` / `isModelAvailable('chat',...)`，并在 `chatProviders` 被筛空时报「当前没有可用的对话模型」；快照没到一律放行，绝不误杀）；② **运行时兜底**，`chatUnavailableError()` 打标记 —— 连不上对话服务（fetch 抛错，主动中断除外）、`/api/chat/stream` 非 2xx、SSE `type=error` 都算「不可用」。命中的错误进 `catch` 后不再画报错，而是 `fallBackToDirectImage()`：气泡换成「对话模型不可用（原因），已跳过对话，直接用当前生图模型生成」，再把用户原文当 prompt 交给 `drawWithConsole(spec, refs, existingTask)`（与右键同一路径，参考图/参数快照/任务条全部复用）。两条例外照旧报错：`422`（请求体真不合法）与 `401/403` 且文案含登录/未授权（登录过期不能伪装成模型不可用）。后端给的原因会经 `friendlyChatReason()` 收拾（去掉「请在 API/.env 中填写」这类开发者指引、截断 40 字）。端到端 `scratch/2026-11-15_model-availability/verify_chat_fallback.py` 7/7（真实无可用渠道 → 降级）、`verify_chat_fallback_runtime.py` 10/10（路由拦截：400 降级 / 401 登录过期不降级）。
>
> **内置 LoRA**：两份 MiniMax H3 工作流默认挂 `70`=`LoraLoaderModelOnly`（`KOOK-Minimax-H3-image-尘星.safetensors`、`strength_model=0.8`），链路 `UNETLoader(3) → 70 → BasicGuider(63)`；把 strength 设 0 即关闭、改 `lora_name` 即可换。节点 ID 用 `70`（小于 `LORA_NODE_BASE=9000`）以免被前端动态节点清理逻辑误删。**注意**：`static/modules/lora-manager.js` 的 `injectNodes()` 目前只认 `KSampler/SamplerCustom*` 的 `model` 输入，因此 LoRA 面板里勾选的其它 LoRA 对 MiniMax 链路仍不生效（按主人选择「只内置，不动前端」保留此行为）。

> **图像编辑输出尺寸模式（参考官方双模式工作流升级）**：`workflows/image-edit/minimax-h3-image-edit.json` 预置 `300`=`ResizeImageMaskNode`（`scale total pixels` 4MP）→ `301`（`scale to multiple` 32），两节点**默认不接线**（`144.images.image_0` 仍指向 `14`），ComfyUI 不会执行，故默认行为与升级前完全一致。`static/app/generation-workspace.html` 的 `h3EditSizeMode`（localStorage `h3_edit_size_mode`，默认 `follow`）控制：选 `custom` 时 `static/modules/image-generation-workflow.js` 的 `buildLocalReferenceWorkflow()` 把 `144.images.image_0` 改接 `301`、并把 `144.width/height` 写成 align32 后的界面档位尺寸，让 1K/2K/3K/4K 在图像编辑时真正生效（此前 `width/height=0` 会让档位失效）。开关是 SVG 按钮 `#h3EditSizeBtn`，仅 MiniMax H3 本地工作流显示；`klein.html` 编辑页不传该参数，保持原行为。参考工作流里的 PE 扩写、模式开关、KSampler 链路未引入：前者需额外 9B 模型且与 4K 显存冲突，后两者已被现有实现覆盖。

> **低噪点采样链路（对照优化版工作流）**：两份 MiniMax H3 工作流的 `65` / `66` 已从 `KSamplerSelect(euler)` + `ManualSigmas(硬编码官方序列)` 换成 `65`=`SamplerLCM`(`s_noise=1.1`、`s_noise_end=0.9`、`noise_clip_std=0`) + `66`=`BasicScheduler`(`model`=`["70",0]`、`simple`、`steps=6`、`denoise=1`)；`107`=`SamplerCustomAdvanced` 与 `63`=`BasicGuider` 接线不变，因此 `23`/`144`/`158`/`132` 注入契约完全不受影响。原因：H3 是 6 步蒸馏 flow 模型（`sampling_settings={}` → shift=1），确定性 euler 会在暗部/平坦区留下高频残留，LCM  ancestral 采样每步按训练噪声比例注入再去噪。同 seed A/B 实测高频残差 RMS 由 7.97 降到 5.09（平坦区 1.85→1.25），换调度仅贡献约 1.5%、换采样器贡献约 33%。`BasicScheduler` 会被 `static/modules/chat-parameters.js` 的 `samplingFields()` 扫到 `steps`/`denoise`，故 AI 对话现在可调整这两个参数。优化版的 PE 扩写与 20MP 未引入：本机缺对应 9B 权重 / 12G 显存叠加 4K 会 OOM。

> **提示词框图片输入（拖入 / 光标位置粘贴）**：`static/modules/ref-image-manager.js` 的 `addFiles(files, {insertRange})` 是统一入口；`_handleFiles()` 把 Range 存为 `_pendingInsertRange`，`_renderChips()` 消费它，用 `Range.insertNode` 把 `.ref-chip` 插到光标/选区处（Range 失效则退回末尾），chip 后补空格并把光标移到其后，多张图按序插在同一锚点。`_currentRange()` 取当前选区、`_rangeFromPoint()` 用 `document.caretRangeFromPoint` 换算 drop 落点。宿主传 `enablePromptDrop:true` 后模块在 `.prompt-wrapper` 接管 drag 事件：本地 `dataTransfer.files` 直接入列，网页/聊天记录里的 `<img>` 或 `text/uri-list` 由 `_ingestDroppedUrls()` fetch 成 File；`acceptable()` 只认 `Files`/`text/uri-list`，纯文本拖拽仍走浏览器默认。`static/app/generation-workspace.html` 的 `#prompt` paste 分支（chat-layout）与模块内 document paste 分支都传光标 Range；旧版 `.prompt-wrapper` 手写拖放块（只认 files、固定追加末尾）已删除。`static/online.html` 未开 `enablePromptDrop`，仅共享插入锚点能力。

> **应用内部图片拖入输入栏（对话图 / 生成展示区图）**：`static/modules/internal-image-drag.js`（页面级，加载即幂等 `install()`）在 document 捕获阶段监听 `pointerdown`/`mousedown`/`dragstart`，用声明式选择器 `.chat-image-card img`、`.chat-imgs img`、`.masonry-item img`、`img[data-original-src]`、`[data-image-url]` 命中展示区图片，补上统一 MIME `application/x-islechain-image`（payload `{url,name}`）与 `text/uri-list`；不 `preventDefault`、不 `stopPropagation`，画布/卡片排序等已有拖拽语义不受影响。`originalUrl()` 把 `/api/media-preview?url=...` 缩略图还原成**原图 URL**，避免生成时上传低清图。接收侧 `ref-image-manager.js` 的 `acceptable()` 增加 `isInternal(dt)` 判断（兼容画布已有 `application/x-canvas-output-image` 等 MIME，跨 iframe 同源拖放可用），`_ingestDroppedUrls()` 按「内部 MIME → lastSource → text/html img → text/uri-list（放宽，不再要求扩展名）→ text/plain（严格，防误收纯文本）」优先级取 URL，`_defaultUrlToFile()` 同源 fetch 转 File 并按 URL 保留文件名；转换策略可通过 `new RefImageManager(..., {urlToFile})` 替换。插入位置完全复用 `addFiles(files,{insertRange})` 锚点机制。新增展示区只需 `InternalImageDrag.install({selectors:[...]})` 或给元素加 `data-image-url`，不用改渲染代码。目前只有 `static/app/generation-workspace.html` 引入该模块。
>
> **拖放链路加固（真机拖不动复查，v=20261114008）**：接收端从「`.prompt-wrapper` 冒泡监听」改为 **document 捕获阶段统一监听** `dragenter`/`dragover`/`drop`，`inZone()` 用 DOM 归属 + 输入栏矩形（外扩 24px）判定，覆盖按钮行/边缘落点且不怕子元素 `stopPropagation`；`applyEffect()` 按源 `effectAllowed` 自适应 `dropEffect`（`move` 源不再因固定 `copy` 被浏览器判为非法而丢掉 drop）；`acceptable()` 放行 `text/html`，但 `handleDrop()` 校验其中确有 `<img>` 才接管，普通文字拖拽不被吞。源侧 `internal-image-drag.js`：`match()` 命中展示容器后下探取 `<img>`（覆盖操作按钮遮罩）、`armImage()` 显式设 `draggable=true` + `-webkit-user-drag:element`（含 MutationObserver 批量预设）、`dragstart` 把 `effectAllowed` 设为 `copyMove` 并记录 `lastSource(){url,name,el,ts}`。URL→File 三级兜底：fetch 原图 → 返回非图片/跨域/404 时用 `lastSource.el` 的**已加载位图**（canvas→toBlob） → 完全无 URL 时也用位图；彻底失败弹 toast，不再静默无反应。`internal-image-drag.js` 与 `ref-image-manager.js` 只经 MIME/`lastSource()` 解耦。

> **提示词库会话级视图状态（收起重开记住位置/分类，重启清搜索）**：生成页的提示词库是 `generation-prompt-library.js` 创建的单个 iframe（`/static/asset-manager.html?picker=prompt`），iframe 只建一次、收起时不销毁，所以状态本可留在内存；原来的 bug 是 `prompt-library-picker.js` 每次收到 `prompt-library:view`（父页每次打开都会 `sendView()`）都把 `activePromptCategory` 重置成 `all`、`activePromptLibraryId` 重置成 `system` 并 `render()`，导致列表重建、滚动归零。现在按「首次 / 真正切 tab / 同一 tab 重开」三分支：前两者给默认值，重开时**不重置、不重绘**，只把面板尺寸变化造成的滚动偏移补回。
> 新增 `static/modules/prompt-library-view-state.js`：以父窗口 `generation-prompt-library.js` 生成的 **session 令牌**为 `sessionStorage` 键（`islechain.plib.view.<token>`），存词库/分类/子分类/内容类型/来源/收藏/排序/增量条数/选中项/滚动位置；父页重载（重启工具/刷新）令牌即换，旧快照自动失效并清理。`promptQuery`（搜索词）**不进快照**，所以 iframe 一旦重建（含重启）搜索框必为空；会话内 iframe 不重建时搜索词仍由内存保留。状态读写只认 `static/js/asset-manager.js` 末尾的 `window.PromptLibraryStateBridge`（`snapshot`/`restore`/`setScroll`）薄桥，内部变量改名不影响外部；`onReady()` 挂在 `loadAll()` 末尾，等服务端分页数据回来再做完整恢复，`applyScroll()` 用 rAF + 多次重试应对瀑布流异步重排。收起瞬间 `prompt-picker.js` 调 `GenerationPromptLibrary.suspend()` 强制存一次，避免节流窗口漏掉最后一次滚动。宿主未传令牌（如画布内嵌库，`canvas-generation-node.js` 直接发 view 消息）时自动退化成「不启用快照」，行为与旧版一致。滚动容器可通过 `install({scrollSelector})` 替换。

### 主题与外观 `static/js/`

| 功能 | 文件 |
|---|---|
| 默认主题（**全站唯一配置点**，`window.STUDIO_DEFAULT_THEME`，改这一行即可换默认深/浅） | `theme-default.js` |
| 完整主题引擎：`StudioTheme`（明暗）/ `StudioLook`（5 套调色板、强调色、扫描线）/ `StudioScale` | `theme.js` |
| 登录页极光背景 | `login-bg.js` |

> 新增或改造页面时，`<script src="/static/js/theme-default.js">` 必须排在**任何读取主题的脚本之前**，
> 读取默认值统一写成 `localStorage.getItem('studio_theme') || (window.STUDIO_DEFAULT_THEME || 'dark')`。
> 老页面若在内联脚本里直接写死 `'light'`，换默认主题时会被漏掉 —— 这正是本次收敛掉的问题。

### 关键模块 `static/modules/`

| 功能 | 文件 |
|---|---|
| 画布引擎与节点 | `canvas-engine.js` `canvas-all.js` `image-node.js` `output-node.js` `llm-node.js` `loop-node.js` `ps-node.js` `generator-node.js` `msgen-node.js` `video-node.js` `audio-node.js` `upload-video-node.js` |
| ComfyUI 各应用逻辑 | `comfyui-registry.js` `comfyui-klein.js` `comfyui-2dstyle.js` `comfyui-cgstyle.js` `comfyui-rmbg.js` `comfyui-kuotu.js` `comfyui-yichuwuti.js` `comfyui-gaoqingxiufu.js` `comfyui-promptgen.js` `comfyui-qwen-edit.js` `comfyui-watermark-removal.js` `comfyui-sdmatte.js` `comfyui-style-transfer.js` `comfyui-jiandanbeijing.js` `comfyui-utils.js` |
| 内容包管理 | `content-pack-manager.js`（角色包+画师包，配置驱动）、`style-pack-manager.js`（风格包） |
| 资产库 | `asset-library.js` `gallery-assets.js` |
| 提示词 | `preset-panel.js` `preset-types.js` `prompt-tags.js` `prompt-history.js` `random-prompt.js` `smart-prompt.js` `prompt-translate-ui.js`、`prompt-picker.js`（提示词库浮层：风格/角色/画师/预设四 tab 合一，API 为 `window.PromptPicker`，样式暂在 `app/generation-workspace.html`）、`generation-prompt-library.js`（父窗口 iframe 桥 + 会话令牌）、`prompt-library-picker.js`（iframe 内视图消息与导入按钮）、`prompt-library-view-state.js`（会话级视图快照）、`prompt-content-library.js` `prompt-gallery-ui.js` |
| 生成控制 | `generation-controls.js` `generation-options-panel.js` `generation-menu-position.js` `model-features.js` `model-visibility.js`、`model-picker.js`（模型选择菜单：档位归并 + 跨宿主渲染，样式 `css/model-picker.css`）、`model-availability.js`（前端可用性快照：会话缓存 + 订阅重绘 + 同步过滤 API + 强制显示）、`model-availability-filter.js`（ModelPicker 的「可替换过滤策略」，未加载检测模块时全部放行）、`model-availability-settings.js`（设置页「模型可用性」面板：列出被隐藏项 + 原因 + 强制显示开关 + 重新检测） |
| 工具页共享运行时 | `comfy-tool-runtime.js`（服务器地址解析 / apiFetch / ComfyUI WebSocket / 任务提交与结果轮询，API 为 `window.ComfyTool.create()`）、`comfy-progress.js`（进度条与状态灯绘制，API 为 `window.ComfyProgress`）。已接入 `app/2dstyle.html` `app/cgstyle.html`；**新工具页不要再抄模板**，见下方约定 |
| 对话 | `chat-assistant.js` `chat-composer.js` `chat-parameters.js` `chat-tasks.js` |
| 画布 AI 对话 | `js/canvas-agent.js`（侧栏面板、持久运行句柄、流式事件、完整受限审批参数、显式停止与新旧流隔离、已接受运行断流/EOF 的 `disconnected` 分类、停止发现成功后按画布指纹与消息时序安全回填报告/提案、方案采用）、`js/canvas-agent-state.js`（安全会话字段持久化，刷新后不保留可执行提案、原始快照/指纹或秘密）、`js/canvas-agent-markdown.js`（先转义再渲染的 Markdown）、`css/canvas-agent.css`（Gemini 式对话界面） |
> **AI 对话模块以「对话生图」为前端基准（2026-12-03）**：剩余能力统一在 `static/app/generation-workspace.html?chat=1` 这套壳里开发（`app/workspace/chat-controller.js` + `modules/chat-transcript.js` + `modules/chat-*.js`），画布 `js/canvas-agent.js` 向它靠拢。共用件：`modules/chat-navigator.js`（会话内查找 + 时间线刻度，按 `rows/roleOf/textOf/rail/sticky` 适配两种壳）、`css/chat-find.css`（查找条、`mark.ca-hit`、轨道、闪光）、`js/usage-entry.js`（用量账本入口，`ChatShell` 与 `#chatTopbar` 双兜底）；对话生图页的接入脚本是 `js/chat-find-entry.js`；子代理预览是 `modules/chat-subagent-preview.js` + `css/chat-subagent-preview.css`，靠 `GET /api/party/run/{id}/step/{sid}` 取单步全文。插件市场是独立页 `app/plugin-market.html` + `js/plugin-market.js`（数据走 `GET/POST /api/mcp/node-catalog`，启停/安装的 POST 必须带 `X-Art-MCP: 1`；`GET` 返回的 `permissions`/`permissionDetails`/`confirmed` 是权限表（`permissionDetails` 把「会联网」落到具体域名与凭据名），启用敏感执行器未确认时 `POST {action:'enabled'}` 回 `409 detail.requiresConfirmation`，前端出确认条再带 `confirm:true` 重发；插件可用 `contributions.widgets[].slot`（`chat.composer` / `canvas.panel`）声明组件，`modules/plugin-widget.js` 扫 `[data-plugin-slot]` 容器把已启用插件的卡片挂上去（对话页 `#pluginWidgetSlot` 是 `chat.composer`，画布 AI 面板 footer 是 `canvas.panel`），卡片头「详情」在有 `ChatPluginPanel` 的页面就地开面板选中该插件、否则开 `plugin-market.html?type=<key>`（市场页 `state.selected` 认这个参数）；组件还可声明 `actions`（`NodeWidgetAction`：`prompt` 追加进 `#prompt`、`send` 填入并点 `#mainGenBtn`、`copy`、`event` 抛 `art-widget-action`，每组件 ≤4 个），插槽容器按内容签名 `data-pw-sig` 跳过重复重绘（否则 boot 轮询会冲掉按钮反馈和沙箱 iframe）；`node_catalog.definition()` 会把空的 `actions` / `text` 从序列化结果里删掉，保住老插件的定义哈希；UI 预览复用 `js/canvas-plugin-ui.js` 的沙箱 iframe），入口 `js/plugin-entry.js` 与用量入口同款双兜底挂载（宿主晚出现会重试 20 秒）：对话页有 `window.ChatPluginPanel`（`modules/chat-plugin-panel.js` + `css/chat-plugin-panel.css`，760px 右抽屉，搜索/列表/详情/启停/沙箱预览，装插件仍跳市场页）就地开面板，画布页没有它就 `window.open` 市场页。对话页还挂了两件纯前端增强：`modules/chat-todos.js`（+`css/chat-todos.css`，宿主 `#chatTodosHost`，吃 SSE `todo` 事件、按会话存 `localStorage['xy_chat_todos:<cid>']`，卡头「待办 · N/M」+ 进度条 + 清除已完成）与 `modules/composer-assist.js`（+`css/composer-assist.css`，挂 `#prompt`，`@` 走 `GET /api/packs/workspace/list?path=&depth=`，`/` 出 `/files` `/clear` `/new`；面板必须挂 `document.body` 并 `position:fixed`，放回 `header` 会被 `overflow-y:auto` 裁掉）；该接口是登录态 + 同源校验（无 Origin/Referer 直接 403），越界 `../` 回 422。工作区文件是 `modules/desk-files.js`（+`css/desk-files.css`，顶栏 `#deskFilesBtn` 开右侧 840px 抽屉 `#deskDrawer`）：树读 `/workspace/list`（文件带 `mtime` 毫秒值），正文读 `GET /api/packs/workspace/text?path=&offset=&limit=`（带行号、默认 400 行、越界和二进制 422），抽屉开着时每 4 秒轮询目录比对 `mtime` 做「文件监听」；抽屉头部别用 `<header>`，`body.chat-layout header{order:3!important}` 会把它挪到最底部。状态/活动两卡是 `modules/chat-run-cards.js`（+`css/chat-run-cards.css`，宿主 `#chatRunCardsHost`）：`begin()`/`tool()`/`progress()`/`settle()` 由 `chat-controller.js` 调用，会话累计 token 与费用读 `GET /api/agent/runs/usage?session=<cid>`，活动与上一轮耗时按会话存 `localStorage['xy_chat_activity:<cid>']` / `['xy_chat_run:<cid>']`；`switchTo()` 在 `phase==='run'` 且 id 变化时只迁移状态不清表（会话 id 是流里 `meta` 才回填的）。结构化追问是 `core/agent_ask.py`（`ASK_SPEC` + `open_ask/resolve/wait_ask`，进程内挂起）+ `modules/chat-ask-form.js`（+`css/chat-ask-form.css`，插进 `#chatThread`，提交冻结）：只有 `run_model(ask=...)` 传了回调才注册 `ask_user` 工具（`RiskLevel.READONLY`、`timeout_ms=660s`），`routers/chat.py` 的 `agent_stream()` 推 SSE `ask_form` 并 `await wait_ask()`，回填走 `POST /api/chat/ask/{form_id}`（404 / 422 / 409），`work()` 的 `finally` 里 `close_session()` 清挂起。`ask_user` 目前只在对话生图页可用，画布 AI 没有回填 UI。桌面控制（系统级 computer-use）是 `core/desktop_control.py` + `modules/desk-control.js`（+`css/desk-control.css`）+ `GET /api/packs/desktop/file`：纯 ctypes（`SendInput` 打 Unicode、`mouse_event` 点击、`EnumWindows` 列窗口、`ImageGrab(all_screens=True)` 截全屏），闸门是 `access_level()=='full'`，每轮 80 次动作 / 30 张截图上限（`reset_run` 每轮清零）；`run_model(desktop=<run id>)` 才挂 7 个 `desktop_*` 工具并把 key 塞进 `preapproved`，`routers/chat.py` 只在 `payload.desktop` 且 `persona_id` 为空时武装；前端开关 `#deskControlBtn` 收在输入区 `+` 菜单（`#composerMorePanel`）里、警示条 `#deskControlBar` 压在 `#generationComposer` 上方，状态存 `localStorage['xy_desk_control']`，开着才在请求体带 `desktop: true`；截图/动作事件走 `browse` 通道（`chat-browse-card.js` 认 `desktop_shot` / `desktop_state`）。多通道会话是 `core/` 之外的独立一层：`core/channels.py`（台账 `channels/channels.json`、token 只回尾号、`getUpdates` 记 offset、按 `chat_id` 落 transcript、`auto_reply` 走无工具一轮、`run_poll_loop` 常驻）+ `routers/channels.py`（`/api/channels` 增删改、`/probe`、`/poll`、`/chats`、`/send`）+ 页面 `app/channels.html` / `js/channels.js` / `css/channels.css`（三栏：通道/会话/正文）+ 对话页顶栏入口 `js/channels-entry.js`；lifespan 里起轮询、退出时 cancel。手机配对 / 手机端是 `core/devices.py`（内存配对码 6 位 5 分钟一次性、错码限流、设备令牌只存 `sha256(salt+token)`、20 台上限、吊销即失效）+ `routers/devices.py`（`/api/devices/pair-code` 电脑出码、`/pair` 手机换令牌且**不做同源校验**、列表与吊销）+ 电脑页 `app/pair.html` + 手机页 `app/mobile.html`（统一用 `js/mobile.js`、`css/mobile.css`，配对后把 `dev_…` 同时写 `localStorage` 与 cookie `xy_auth_token`，于是既有接口和同源校验全部复用；手机端 `use_tools:false`）；鉴权接入只有 `main.find_user_by_token()` 里一个 `dev_` 分支。输入区 dock / 顶栏收纳：`#composerDock`（`css/chat-dock.css`）把插件槽、状态卡、待办卡与输入框收成一层，卡片区 `max-height:30vh` 自滚、输入框 `flex:0 0 auto` 永不被顶出屏幕，卡片统一满宽；状态卡/活动卡/待办默认折叠成一行。顶栏由 `js/chat-topbar-more.js` + `css/chat-topbar-more.css` 收成「生成图 + 更多」，通知/计划任务/用量/通道/配对/上下文/撤销/插件市场 进 `#chatTopbarMorePanel`（仍挂在 `#chatTopbar` 内，`#chatTopbar #xxxBtn` 选择器不变）。注意：不带 `?chat=1` 时该页面是纯图库页，不会创建 `#chatThread`。输入区低频能力再收一层：`js/chat-composer-more.js` + `css/chat-composer-more.css` 在 `.prompt-row` 首位插 `#composerMoreBtn`（`+`），把 `promptPickerBtn` / `refImageBtn` / `deskControlBtn` 搬进挂在 `document.body` 的 `#composerMorePanel`（行结构 `.ccm-row[data-ccm-for=<原id>]` = 原按钮 + `.ccm-label`/`.ccm-hint`/`.ccm-state`，点行转发到原按钮；原按钮文字用 `.ccm-text-hidden` 视觉隐藏、事件与 aria 不变；`window.ComposerMore.refresh/close`）。`js/chat-command-palette.js` + `css/chat-command-palette.css` 是 `Ctrl/Cmd+K` 命令面板（`#chatPalette` / `#chatPaletteInput` / `#chatPaletteList`，19 条命令全部 `click(原id)` 或往 `#prompt` 插文本，`score()` 支持子串 + 跳字，`window.ChatPalette.commands()`）。附件（图片 / PDF / Word / Excel / PPT / 文本）：后端 `core/attachments.py` 做格式归一（Pillow 转 JPEG/PNG 长边 1568、HEIC 走 pillow-heif；pypdf / python-docx / openpyxl / python-pptx / 编码回退抽正文），`POST /api/chat/attachments`（multipart，≤10 个、单个 ≤25MB）回 `items[{kind:image|document|error}]`，单个失败不影响同批。`ChatRequest.documents: List[ChatDocument]` 随用户消息存进会话，`main.upstream_message_from_record` 摊成 text part（单篇 12000 字 / 整轮 24000 字上限）。前端 `js/chat-attachments.js` + `css/chat-attachments.css`：`#chatAttachInput` 接管 `#refImageBtn`（文案「添加文件」），图片回包转 File 交给 `RefImageManager.addFiles()`，文档在输入框上方渲染 `.chat-doc` chip（`#chatDocBar`）、发送时 `payload.documents`、发完清空，用户气泡用 `renderInto()` 补 `.chat-docs`。状态卡与活动卡已合并成**一张卡**：`chat-run-cards.js` 的 `mount()` 只渲一个 `[data-crc-status]`，折叠头 = `状态` + `[data-crc-phase]` + `[data-crc-act-count]`（N 步）+ `[data-crc-summary]` + chevron，body 里三行状态后接 `[data-crc-activity]`（`.crc-act-head` + `[data-crc-act-list]`），整卡一个 `[data-crc-status-toggle]`，`data-crc-act-toggle` 已删。本轮改动卡片是 `js/chat-file-edits.js` + `css/chat-file-edits.css`（`ChatFileEdits.attach(row, {run_id, items})` 插进 `.chat-stack`、`.chat-asst-foot` 之前）：数据来自对话流 SSE `file_edits`（`routers/chat.py` 的 `agent_stream()` 结束前按 `checkpoints.turn(owner, run_id)` 取这一轮，并写进 `assistant_message['file_edits']` 供历史回放），撤销/变更走 `POST /api/packs/workspace/undo` 与 `GET /api/packs/workspace/turn?run_id=`；轮次归属靠 `core/checkpoints.py` 的 `bind_turn/unbind_turn`（ContextVar）+ `new_turn_id()`，`snapshot()` 未显式传 `run_id` 时回落到它，`current_run()` 遇到新 id 直接建段；行级 diff 由 `diff_text()` 产出 `hunks[{kind,text}]`。上下文环是 `js/chat-context-chip.js` + `css/chat-context-chip.css`（点 `#chatContextBtn` 开菜单）：`refresh()` 打 `GET /api/conversations/{cid}/context?system_chars=` 拿 `{tokens, window, percent, turns, messages, summary, compact_at}` 画弧（`RING` 旋转 -90°、`ARC=56.5`）并写菜单字段，`compact()` 打 `POST .../context/compact`，`ok/warm/hot` 三档配色在 85% 转红，`is-busy` 转圈；`window.ChatContext = {refresh, compact, stats, percent}`。`chat-controller.js` 请求前写 `window.chatContextSystemChars = systemPrompt.length`、SSE 结束派发 `xy:chat-done` 供环重算。历史附件不再每轮重发全文：`main.upstream_message_from_record(item, full_docs=False, keep_media=False)` 默认把历史附件压成「名字 + 前 200 字」、历史图片压成一句占位，`routers/chat.py` 只对当轮那条传 `True`。面板还多两件：输入区细状态 `.chat-ctx-mini`（`#composerDock` 里、`#generationComposer` 之前，点开同一张卡）与摘要块账本——`history_summary.blocks[]` 每块存 `{start,end,tokens,chars,topic,snapshot,digest}`，最近一块可 `POST /api/conversations/{cid}/context/decompress` 展开（`drop_last_block` 退回上一块快照；老的单摘要会话标 `legacy` 不可展开）；`GET .../context` 同时回 `sent`（已发）/`session`（会话累计）/`breakdown`/`nudge`。⌘K 面板另有「压缩上下文」「上下文占用」两条命令。
| 节点包与插件台账 | `js/canvas-comfy-builds.js` 在「工作流与节点包」弹窗的 `#nodePackageRecords` 显示候选测试、安装记录和已启用节点贡献的纯文本卡片。卡片和声明式文本路由随 `.artnode` 版本校验。由 `routers/mcp_tools.py` 的 `POST /api/mcp/node-plugin/{type_id}/{version}/{route_name}` 调用已启用版本的文本执行器。对应 `GET /api/mcp/node-plugin/{type_id}/{version}/events` 使用 `definition_hash` 订阅当前账号该版本的插件事件。 |
| 贴图重绘应用 | `static/app/texture-repaint.html`：侧栏应用之一。投影与 UV 烘焙用 `static/js/texture-repaint-engine.js`（源在 `ai-3d-texture-repaint-studio/src/embed/artCanvas.ts`，改完需重新 esbuild）。重建命令（在源码仓库目录执行）：`npx esbuild src/embed/artCanvas.ts --bundle --format=iife --global-name=TextureRepaint --platform=browser --target=es2020 --outfile="H:/AI-Tools/islechain/static/js/texture-repaint-engine.js"`，产物为 IIFE 全局 `TextureRepaint.default`。3D 预览复用 `GET /api/model3d/viewer`（同一份 `templates/model3d/viewer.html`）。生图走 `ComfyTool`；内置 SD1.5 图生图/局部重绘模板由 engine 的 `inpaintWorkflow` / `img2imgWorkflow` 提供 |
| 3D 模型导入与预览 | `js/game-model-import.js`（打包产物，源在 `tools/model3d/importer.mjs`）：GLB/glTF/FBX/OBJ/STL/PLY → 自包含 GLB，含 FBX 文件头与版本预检、中文诊断；`modules/external-asset-drop.js` 的 `openModel3dViewer`（资产库 3D 预览，非 glb 先转再预览） |
| 3D 节点：模型 vs 资产 | **拖入模型直接建 `gameModelAsset`（模型资产）**，不再有「本地模型 → 纳入资产」的中间态：`__assetDropCreateModelNode` 直接转调 `GameModel3D.dropModels`，画布没有游戏项目时会自动建一个、已有则复用。`gameModelAsset` 存 `modelAssetId`，可连线到 `gameDevelop` / `gameModel3d` / `gameAnimate3d`，进运行时资源。**`model3d` 只保留两个用途**：① PBR 材质球预览节点（无 `url`，由材质节点「生成材质球预览」创建，见下一行）；② 老画布里的本地模型节点（有 `url`），仍可点「纳入资产」（`promoteModel3dToAsset` → `GameModel3D.adoptLocal`）**原地升级**成 `gameModelAsset`，节点 id、位置、连线全部保留 |
| AI 建模产物落地 | `blenderGen`（AI 建模）跑完后分两种：**改造模式**（连了模型资产当基准）→ `js/canvas.js` 的 `blenderOverwriteAsset` 直接覆盖原资产（`revision+1`），**不建任何节点**；**新建模式** → 后端 `routers/dcc_bridge.py` 的 `collect_into_canvas` 先把产物建成画布上的 `model3d` 节点，前端 `blenderModelAsset` **复用这个节点**、调 `GameModel3D.adoptLocal` 原地升级成 `gameModelAsset`，再补一条 `blenderGen → 资产` 的连线。不要再调 `dropModels` 新建节点，否则画布上会同时出现「3D 模型」和「模型资产」 |
| AI 建模减面（目标面数 + 作业手册） | 节点 `static/nodes/blender-gen/index.js` 的两个控件「目标面数」「作业手册」→ `POST /api/dcc/build-model` 的 `targetTris` / `skillId` → `core/blender_modeller.py` 的 `_target_block` 把面数写成硬约束（改造模式下等同减面：要求按 `ratio = 目标 / 当前` 用 DECIMATE 修改器 apply，并打印 before/after），`_skill_text` 取 `packs/blender-skills/<skillId>/SKILL.md`。产物落地后 `core/glb_stats.py` 直接读 GLB 的 accessor 统计**真实三角面数**并写回 `job.tris`，节点状态行显示「面数 / 目标 / 偏差」，不再只信 AI 的自述。**人设**（`core/game_role_presets.py` 的 `optimizer` 减面拓扑师）管取舍方向，**手册**（`packs/blender-skills/optimizer/SKILL.md` 的减面配方）管手法，两者可自由组合；手册清单由 `GET /api/game-projects/blender-skills`（`core/blender_skills.py` 扫目录）给出，新增手册只要建 `packs/blender-skills/<id>/SKILL.md` |
| 色卡低模建模 | 人设 `palette-lowpoly` + 同名 `packs/blender-skills/palette-lowpoly/SKILL.md`（4×12 色卡贴图、单材质、UV 收点）；`core/blender_modeller.py` 命中该 preset 时改用 `PALETTE_BRIEF`、跳过 `SHAPE_BRIEF`，`_record_uv` 豁免 UV 展开覆盖率判定（写 `uvMode=palette`） |
| PBR 材质球预览 | `js/canvas-material-preview.js`：从连入 **`gameModelAsset`（模型资产）或旧版 `model3d`** 的节点自动取贴图——`materialPbr` 用 `materialJob.result.maps` 的通道，普通图片节点按文件名识别（basecolor/normal/roughness/metallic/ao）；`sources()` 同时给出 `maps`、`repeat`、`geometry`。**材质直连模型资产即可预览，不再需要中间节点**：`canvas-materials.js` 的 `canConnect` 放行 `materialPbr → gameModelAsset`，`ballPreview`（「生成材质球预览」按钮）已连到 3D 节点时只把该节点的 `materialPreview` 切到 `sphere`，不新建节点。**预设与平铺全部长在原来的 3D 预览器里面**（`templates/model3d/viewer.html`），父页不另做面板、也不换渲染路径：`game-model3d.js` 的 `nodeBody` 只负责挑 iframe 的地址——有模型/任务时 `preview/<assetId>` 或 `jobs/<jobId>/preview`，**只有材质没有模型时走新增的 `GET /model3d/material-preview`**（同一份 viewer、空模型版），然后把贴图按 Blob 经 `postMessage` 送进去（沙箱 iframe 拿不到登录态，取图由父页负责）。预览器内部用 `MeshStandardMaterial` + `SphereGeometry/BoxGeometry/PlaneGeometry` 自造球/方/平板（`buildMaterialPreset`），与模型互斥显隐；**左下角浮层 `.viewer-material`** 提供「模型/球/方/平板」分段键 + 平铺滑条（`input[type=range]`，0.5–4 半档），不挡右上角通道/帮助/全屏三键，左键旋转、通道预览、双击重置视角全部复用原有 `GameOrbitControls` 与通道渲染。**换预设或拖平铺都不重建 iframe**：`viewState()` 的 `key` 只含「看哪份内容」（`previewKey` 或 `material:<贴图哈希>`），预设与平铺走 `postMessage` 的 `geometry`/`repeat`；预览器改完再把选择用 `material-control` 报回节点（父页只存不重绘，避免多推一次把视角重置）。**推送时机**：预览器在模型/空场景就绪后统一发 `model-ready`，父页收到时先清掉该 iframe 的推送签名再发一次——否则新 iframe 首帧那次 `postMessage` 会落在子页监听挂上之前被丢掉。`apply-material` 只替换 `map/normalMap/roughnessMap/metalnessMap/aoMap` 贴图槽并设 `texture.repeat`，不动几何与 UV；上一轮贴图在新贴图落地后按「还有没有网格引用」决定 `dispose`，拖滑条不会堆显存。另外 `preview_response` 的内联注入改用 `re.sub` 的 callable 形式：`three-runtime.js` 是压缩产物，里面有 `$&`（minified 变量名 `$` 紧跟 `&&`），字符串式 `str.replace` 会把它当成「整段匹配」展开，直接把脚本改坏 |
| 其它 | `auth-token.js` `settings.js` `minimap-nav.js` `image-viewer.js` `image-editor.js` `lora-manager.js` `ref-image-manager.js` `internal-image-drag.js` `training.js` `logs-panel.js` |

> **模型可用性检测（设置了但用不了就不进菜单，v=20261115001）**：用户痛点——很多模型「配置了但本地缺权重 / 云端没 Key / 地址不通 / 上游已下架」，却仍躺在对话模型与生图模型菜单里。后端 `core/model_availability*.py` + `routers/model_availability.py` 做统一分级检测并暴露 `GET /api/models/availability`（快照，TTL 60s、后台异步、失败不误杀）、`POST /api/models/availability/refresh`、`POST /api/models/availability/override`（强制显示，持久化到 `USER_DATA_DIR` 的 override 文件，set_override 会就地刷新内存快照的 overrides 清单，设置页/菜单立即生效）。分层：`contract.py`（常量/阈值/小工具，KEYLESS_PROTOCOLS 含 gemini-cli/gpt-cli/agnes-cli/webai2api/codex 这类免 Key 网关，绝不按 Key 一刀切；`cli_auth_timeout` 是 CLI 登录态检查超时旋钮）、`cloud.py`（云端平台：配置硬门槛 → 按协议真实探测 base_url 可达性 / `/models` 列表 / Key；CLI/免 Key 网关不强制 Key，探测 200 即放行）、`local.py`（本地工作流：按节点 class_type 并发查 ComfyUI `object_info/<type>` 小接口——全量 `/object_info` 有 28MB/22s，禁止每次拉——比对权重枚举，缺权重/缺节点即不可用；请求失败的类型按 UNKNOWN 放行）、`cli.py`（**CLI 工具检测，数据驱动读 `CLI/cli_registry.json` 的 protocol→二进制候选 + auth_args，不写死**：`probe_for` 对 CLI 协议改走 `probe_cli`，优先查二进制是否在 PATH，命中再跑 `auth_args` 登录态；jimeng 复用 `main.jimeng_cli_executable()` 的 WSL 适配、登录态为交互式 QR 故只查二进制；codex/gemini-cli 等 `detector=local` 跑 `login status`/`auth status` 判登录态，未登录也判不可用；任何查不清/子进程出错/超时一律 UNKNOWN 放行）。门面 `model_availability.py` 负责缓存编排 + override 合并。前端 `model-availability.js` 只认 `entries[key]={available,reason,stage}`，**缺失的 key 一律视为可用（绝不误杀）**，快照放 sessionStorage（本次工具会话内首屏不闪，重启即重新检测）；key 契约：`provider:<id>` / `chat|image|video:<id>/<model>` / `workflow:<相对路径含.json>`（与 BUILTIN_WF_META.name 完全一致）。`model-picker.js` 经 `model-availability-filter.js` 在 `localRows`/`cloudGroups`/`draw`/`rows`/多档切换 全链路过滤，且 `bindRedraw` 在快照到达/override 变更后就地重绘；直接过滤的菜单（zimage 的 `localWorkflowItems`/`menuProviders`/`modelsForProvider`/`loadChatModels`、online 的 `loadProviders`/`buildModelMenu`、画布 AI 对话 `canvas-agent.js` 的 `buildModels`）也各自调 `isWorkflowAvailable`/`isProviderAvailable`/`isModelAvailable`/`filterModels`。设置页 `static/setting/api-settings.html` 的「模型可用性」区块用 `model-availability-settings.js` 渲染被隐藏项及原因，并提供勾选强制显示。脚本加载顺序须为 `model-availability.js → model-availability-filter.js → model-picker.js`（filter 在 IIFE 执行时即被 picker 读取）。


> **工具页（2dstyle / cgstyle / kuotu / rmbg / yichuwuti / gaoqingxiufu / promptgen / textmatting / watermark-removal）约定**
>
> 这几页原本是同一份模板复制出来的，`apiFetch` / `buildWsUrl` / `generateUUID` / `loadConfig` /
> `checkServerConnection` / 进度条四件套 / 提交并等待结果各写一遍（`buildWsUrl` 曾 10 份字面相同）。
> 现在统一走 `comfy-tool-runtime.js` + `comfy-progress.js`：
>
> ```js
> const tool = ComfyTool.create({ keepAlive: true });   // keepAlive：常驻 WS 收进度
> const CLIENT_ID = tool.clientId;
> await tool.loadConfig();                               // 本地模式会回后端取真实地址
> tool.submit(workflow, { onProgress: updateRealProgress })  // → { imageUrl, promptId }
> ```
>
> 三条硬约定：
> 1. **完成判定必须靠 history 轮询**（`submit` 已内置），不要只等 WebSocket 的 `executing: null`——
>    WS 消息丢一次就永久挂起。
> 2. **提交后必须检查 `node_errors`**：模型文件被删时 ComfyUI 可能返回 200 且只跑部分节点，
>    不检查就会一直轮询到超时（`submit` 已内置）。
> 3. 进度条 DOM 契约固定为 `progressInline / progressFill / progressPercent / progressStatus`，
>    状态灯为 `statusText / dotColor`；换页面不要换 id。

## 桌面端 `desktop/`（Tauri 2 + WebView2）

| 文件 | 职责 |
|---|---|
| `desktop/src-tauri/src/main.rs` | 应用装配、sidecar 后端托管、主窗口导航、单实例与全局热键 |
| `desktop/src-tauri/src/desktop_mode.rs` | 桌面叠加（透明穿透）模式、窗口几何、WebView2 铺满客户区 |
| `desktop/src-tauri/src/overlay.rs` | 探针窗口、Win32 区域裁剪/透明、矩形中转 |
| `desktop/src-tauri/src/webview_prefs.rs` | WebView2 窗口级偏好：关闭浏览器原生右键菜单（设 `ISLECHAIN_NATIVE_CONTEXT_MENU=1` 可临时恢复）。新窗口需在创建处补调 `disable_native_context_menu` |
| `desktop/src-tauri/tauri.conf.json` | 主窗口与 NSIS 打包配置 |
| `desktop/scripts/dev.mjs` | 开发模式启动器（后端 + `tauri dev`） |

## 工具脚本 `tools/`

| 用途 | 文件 |
|---|---|
| 风格包 | `style_pack_split.py`（拆种子包+平台包）、`style_pack_migrate.py`、`merge-pia-into-style-presets.py` |
| 角色包 | `character_pack_split.py`（拆种子/热门/长尾）、`update_character_data.py`（从 animadex 抓全量） |
| 画师包 | `artist_pack_fetch.py`（抓 anima release）、`artist_pack_split.py`（拆种子/活跃/新锐） |
| 资源导入 | `import_resources.py`（把离线 zip 导回项目根） |
| 素材导入 | `fooocus_importer.py`、`import_yuanbao_styles.py` |
| 运行期支撑 | `performance_timing.py`、`api_compat.py`、`webai_gateway.py`、`training_bridge.py`（被 main 顶层依赖，不可移走） |
| 运维 | `install_cutout_models.py`、`codex_image.py`、`fey_no_bg_worker.py` |
| 3D 模型导入 | `model3d/importer.mjs`（打包成 `static/js/game-model-import.js`，用 `npm run build:importer`；改完必须重新打包）、`model3d/fbx-ascii.mjs`（ASCII 文本 FBX 解析：顶点/三角化/法线/材质/变换）、`model3d/test-ascii.mjs`（回归断言：`node test-ascii.mjs <file.fbx>`） |

## 测试 `tests/`

目录结构镜像源码：`core/media_paths.py` ↔ `tests/test_media_paths.py`。
运行：`PYTHONPATH=. python -m unittest discover -s tests -p "test_*.py"`，或单独 `python tests/test_xxx.py`。

## 新增代码时的落点判断

1. 只服务一个页面/业务 → 放该业务的路由与模块，不要进 `core/`。
2. 被多个业务共用、且不含业务概念 → `core/`。
3. 内容型数据（预设、角色、画师、缩略图）→ 走包体系，不进 git。
4. 一次性探查脚本 → `scratch/<日期>_<主题>/`，用完即弃，禁止被 `src` 引用。
5. 新增文件后，同步更新本文件的对应表格。

公共反馈接入回归：`tests/test_tool_feedback.cjs`（五个图片工具按钮生命周期、视频提示／确认适配、通配符提示替换）；当前接入范围见 `docs/shared-module-catalog.md`，未迁移候选见逐页复用审计。

LoRA 激活卡片视图：`static/modules/lora-active-bar.js`（文生图／视频共享，数据与保存由页面回调管理）；回归 `tests/test_lora_active_bar.cjs`，加载顺序 `tests/test_lora_load_order.cjs`。UI Kit 卡片分组记录该业务配方，样式仍来自已有 LoRA 样式，不套普通结果卡。

LoRA 隔离交互样例：`static/app/lora-active-bar-preview.html`（真实组件、模拟数据、无持久化／模型请求，供人工复核交互）。

菜单公共行为：`static/modules/ui-kit.js` → `UIKit.menuSurface`，供 menu／ctxmenu 和 TTS／视频／技能库旧 DOM 接入；回归 `tests/test_menu_surface.cjs`，浏览器隔离样例 `static/app/menu-surface-preview.html`。不包含业务删除／导入／生成流程。

图库扫描生命周期回归：`tests/test_gallery_scan_lifecycle.cjs`，核对 `static/modules/gallery/auto-scan.js` 的共享调度、只读启动自检、请求防重入、过期响应隔离、旧独立页兼容与 bundle 同步。

任务反馈与参数批次：`tests/test_shared_task_feedback.cjs` 覆盖 `ComfyProgress` 多种显隐、未知／失败／完成、`UIKit.range` 动态范围与释放，以及七页适配。`static/app/task-feedback-preview.html` 为真实公共组件的隔离交互样例（只操作内存），不连接生成接口。

生成工作区入口：`static/app/generation-workspace.html`；`static/app/zimage.html` 仅保留旧链接兼容跳转，完整保留查询参数与锚点。内部模块 ID、API 类型和存储键不随文件改名。

> **改组件前先读规范（2026-11-29 起，硬约定）**：每组组件的「要求」来自 `https://studiofirework.com/vocabulary/`（75 条可交互词条），落地映射在 `docs/ui-kit-spec.json`（`groups[组名] = { terms:[{id,name,quote,url}], fit }`）。原型页每组标题下常驻一行 `.kit-spec`（词条 → 原文 → 我方：已对齐/部分/未做），「0 · 使用约定」里有 33 组总索引表（效果模式也强制显示）；`static/css/ui-kit.css` 头部约定第 5 条指向同一份规范。当前 33 组状态：已对齐 21 / 部分 10 / 未做 1（`.ui-select` 仍是原生，combobox 未做）/ 词典无专属词条 1（步进，按 §19 尺寸标尺）；同心圆角 / 文件名中间截断 / 表格空态与骨架见 `ui-kit.css §23` + `UIKit.middleName/tableState`；悬停/按下、图标过渡、两段式确认见 `ui-kit.css §24` + `UIKit.swapIcon/iconToggle/twoStep`。约束：①新组件先查词条再实现，禁止凭空自创尺寸与状态；②与词条冲突时必须在 `fit` 里写偏离理由；③词条原文读不到就不许编引文，只放链接。尺寸标尺见 `ui-kit.css §19`（桌面 42 / 平板 46 / 手机 48，点击区 32→44），多端行为见 `§20`（`pointer: coarse` + `.ui-sheet` 底部抽屉 / `.ui-action-bar`）。

> **组件库增补（2026-11-29 晚，§25 / §26）**：`ui-kit.css` 追加两块，页面原型同步演示：
> - `§25 .ui-media-card`（内容卡 / 游戏卡）：`-media / -flag / -mark / -actions / -body / -title / -meta / -state`，四态（悬浮抬 2px + 缩略图 1.045 + 浮层操作、按下 .992、选中 `inset 0 0 0 2px` 内环、锁定 0.45 / 加载扫光）。**选中不写 border**，避免 1px→2px 撑大卡片导致整排错位。配套 `UIKit.cardGroup(root,{multi})` / `UIKit.selectCard(card,on)`，卡片用 `aria-selected` 表达状态。
> - `§25.1 .ui-btn--ico`：文字按钮的 16px 图标槽（`gap:7px`，图标不参与宽度），配合 `.ui-btn-text` 做省略；按下动效按主/次/图标三档分。
> - `§26 .ui-toggle-row` + `.ui-seg--pair`：两个固定选项不再用下拉——布尔立刻生效走开关，两个有名字的模式走 2 段分段；存量 `game-workbench.html:114`、`setting/api-settings.html:1058`、`app/skill-library.html:1688` 待替换。
> - 词典规范同步：`KIT_SPEC.card` 6 条词（card-bottom-alignment / hover-reveal / status-dot / nested-cards / radius / padding）、`KIT_SPEC.select` 3 条（switch-vs-checkbox / tabs-vs-segmented / combobox），`docs/ui-kit-spec.json` 与页面保持一致；`KIT_AFTER.card` 增加「④ 内容卡三态」。

对话生图小队派工 → `routers/party_chat.py` 持久队列 → `core/party_engine.py` 步骤执行和审批检查点。普通角色工具走 `core/canvas_agent.py`，本地文件扫描与安全移动走 `core/party_files.py`。同一条队列支持对话、定时和 Telegram。命令及 AutoLoop 源码口径见 `docs/canvas-autoloop-integration.md`。

本机小队 `处理目录` 派工沿用上述路径。`party_files.authorize_inputs()` 冻结目录及指定文件身份，`read_report_inputs()` 读取 UTF-8 文本或调用 `document_extract`，`party_engine._report_step()` 使用对话模型生成报告后，按审批内容调用 `write_report()` 新建 Markdown。端到端检查使用模拟模型和临时目录，见 `tests/test_party_file_report.py`。

授权文件内容提取由 `core/document_extract.py` 负责。PDF 使用 `pypdf` 读文本层，DOCX、XLSX、PPTX 读取有大小限制的 OOXML，返回格式、文本和截断标记。文件路径授权由调用方负责。

画布 MCP 助手通过请求 `fileSelection` 显式授权文件。`core/agent_files.py` 复用 `core/party_files.py` 的文件指纹和读取规则，为画布工具网关提供只读列出、读取、文件名筛选和正文搜索。`core/canvas_agent_tools.py` 经同一网关注册画布快照和组件目录查询。

`core/agent_tasks.py` 通过 `run_task` 提供画布选定文件校验。工具网关审批后核对文件指纹，`validate_json` 校验 JSON 语法，`validate_csv` 检查逗号分隔格式及各行列数。

Windows x64 可运行 `desktop/build-installer.cmd --agent-json-sandbox` 装配可选的固定 JSON 校验器。已有打包 Python 时也可单独执行 `node desktop/scripts/build-agent-json-sandbox.mjs`。`desktop/native/AgentJsonSandbox/main.cpp` 使用无网络能力的 AppContainer 和进程 Job。服务首次使用时验证正反样例，随后将已选 JSON 写入本次临时目录供容器校验。

画布角色委派经 `routers/mcp_tools.py` 的 `delegate` 调用 `core/delegated_sessions.py` 保存子会话。角色工具传入原 `session_id` 或 `latest_session: true` 可续聊，续聊按账号、画布、委派方和成员匹配，并重新计算当前工具权限。

角色事实统一由 `core/persona_facts.py` 读写角色目录下的 `memory/facts.md`，兼容导入并备份旧 `memory.json`。`core/persona_memory_timeline.py` 按日期组装视图，`core/persona_memory_index.py` 管理中文 FTS5 投影。人设库与 Agent 经 `routers/ability_packs.py` 共享自动总结、主动召回和记忆搜索。

从项目根运行 `node scripts/verify-windows-agent-sandbox.mjs` 可在临时目录编译固定版本的 openhanako Windows x64 helper 并验证写隔离。AppContainer 开发探针另用受控样例验证凭据拒读、样例目录拒写、回环和本机私有 IPv4 TCP 连接阻断，以及正常退出与超时后的子进程回收。

加 `--python` 可用临时 AppContainer 运行打包的 Python 3.13 和固定校验器。用例验证授权输入、拒读同级样本、样本目录拒写、本机回环测试连接，以及正常退出和超时后的进程树回收。运行目录内的 AppContainer 权限随临时文件和配置清理。

游戏工作台本机开发：`static/game-workbench.html` → `static/js/game-native-runtime.js` → `routers/game_native_runtime.py` / `core/game_native_runtime.py`。现有会话可创建 Web 副本或从本地 Git 仓库 HEAD 创建独立分支和 worktree。各副本保留 CLI 会话、运行记录，支持并行 Agent 和按副本停止。Git 副本可从指定分支或提交创建，归档保留工作目录和会话，恢复后可继续执行。现有审阅区按文件展示差异，点击改动行可回传到原 Agent 会话，提交前校验差异版本。分支提交和合并由 Git 处理。工作台的小队并行开发支持普通本地工程和 Git 工程。普通工程从已保存源码为各成员创建独立文件副本，小队运行调用 `routers/persona_system.py` 的现有小队运行接口，沿用队长模型、角色技能、流式事件和运行历史。

Telegram 派工沿用 `tools/agent_telegram.py`。传入保存的小队 ID、私聊 ID、独立的 `--state` 文件，以及 `--project` 和 `--session`。从现有环境变量读取凭据，通过小队运行接口派工和回传成员状态。普通本地副本也支持。

同一 Telegram 桥接可使用 `--chat` 对接 `/api/chat/stream`。普通文字模式绑定指定私聊和 OpenAI 兼容模型，同一状态文件继续同一对话。各模式支持 `/帮助`，小队支持 `/状态` 和按任务编号查询当前私聊的任务。模拟接口验证见 `tests/test_agent_telegram.py`。

设置卡片组合：`static/modules/settings-cards.js`，MCP／CLI 使用；保留 `static/setting/settings-kit.css` 既有皮肤，回归 `tests/test_settings_cards.cjs`。接口边界见公共模块索引。

设置异步竞态回归：`tests/test_settings_request_races.cjs`，覆盖 API 检测／拉模型结果归属、ComfyUI 工作流乱序读取与运行锁，使用合成数据。

进行中请求复用：`static/modules/request-control.js` 的 `RequestControl.gate` 供六页共用，SettingsCards 保留转发入口；`tests/test_library_request_races.cjs` 覆盖角色详情导航失效、资产提示词 A→B→A 乱序及过期失败隔离。接口边界见 `docs/shared-module-catalog.md`。

统计／训练异步状态：`static/generation-dashboard.js` 复用 RequestControl.gate 导出锁及 UIKit.busy，`static/modules/training.js` 复用 PageLifecycle.poll；回归 `tests/test_dashboard_request_state.cjs`、`tests/test_training_poll_state.cjs` 覆盖旧请求收尾、错误状态一致性与重连任务隔离。RequestControl 消费者现为七页，完整边界见公共模块索引。

资源局部同步：`scripts/asset-versions.mjs` 的 paths 模式合并保留其他登记；回归 `tests/asset-versions.test.mjs`。

通配符请求状态：`static/setting/wildcard-settings.html` 复用 RequestControl.gate 与 UIKit.busy，编辑版本隔离详情和草稿；`tests/test_wildcard_request_state.cjs` 覆盖读取、保存、随机组合及校验竞态。

对话生图样板：实际入口 `static/app/generation-workspace.html?chat=1`；`ChatMedia.mountImage` 收拢图片挂载生命周期，`tests/test_chat_media_mount.cjs` 验证；职责与推广边界见 `docs/page-module-standard.md`。

工作台源码拆分：`static/app/workspace/{foundation,model-controls,references,local-generation,cloud-generation,gallery-bootstrap}.js` 经 `scripts/build-workspace.mjs` 生成 workspace-runtime.js，chat-controller.js 负责对话编排；`tests/test_workspace_modules.cjs` 检查产物及加载边界，源码检查共用 `tests/helpers/workspace-source.cjs`。

图库加载集成回归：`tests/test_gallery_initial_read.cjs` 验证首页、续页和范围切换；`tests/test_gallery_read_integration.cjs` 执行真实展示层＋列表层，覆盖失败同页重试、防循环重试、媒体去重、渲染和重新初始化。


