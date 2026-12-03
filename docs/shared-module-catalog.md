# 公共模块索引与接入边界

最后核对：2026-12-01。强制开发规则见 [根目录 AGENTS.md](../AGENTS.md)；文档适用范围见 [规范索引](development-rules-index.md)；界面规范见 [UI 设计规则](ui-design-rules.md)。

本索引列出优先查找的入口，不是完整组件清单，也不代表所有页面都已迁移。实施前仍需搜索导出、调用方、加载顺序和测试；不能因名称相似就直接替换。

逐页核查与尚未整合的候选组件见 [2026-12-01 复用核查](ui-component-reuse-audit-2026-12-01.md)。该报告是静态检查，不等于所有页面的交互验收。

后续网站优化按 [剩余复用与质量待办](ui-component-reuse-audit-2026-12-01.md#建议实施顺序) 分批选择；该处唯一维护迁移进度，本索引只记录已核对的 API 与接入边界，不把待提取组合当作现成组件。

## UI 组件库：界面开发先查这里

| 入口 | 用途 |
| --- | --- |
| [UI Kit 组件原型源码](../static/app/ui-kit-preview.html)；运行地址 `/static/app/ui-kit-preview.html` | 查已有组件、变体、交互演示、组合配方和真实源码位置。它是内部开发展示页，不要求挂在产品导航中 |
| [ui-kit.css](../static/css/ui-kit.css)、[ui-kit.js](../static/modules/ui-kit.js) | 基础 UI 的生产样式与行为入口；业务组合继续引用其标注的专用模块 |
| [studio-ui.css](../static/css/studio-ui.css) 与现有主题实现 | 公共视觉及主题基础，保持与组件库使用同一套变量和规则 |
| [check-ui-kit.mjs](../scripts/check-ui-kit.mjs)、[ui-kit-whitelist.json](../scripts/ui-kit-whitelist.json) | 已有组件库门禁及例外说明；检查弹窗、字符、资源版本和共享层基线等已实现项目，不代替功能复用检查 |

使用顺序：**查组件库相关分组 → 定位该项生产源码与实际消费者 → 复用或扩展 → 同步展示和索引**。组件库“改前／现状”示例、演示 mock 及 `ui-kit-preview.pre-*` 备份不作为新开发的实现模板；展示库中尚未落地的建议不能当作已交付 API。

修改组件库共享层时，执行 `node scripts/check-ui-kit.mjs`，并按实际影响验证消费者。只修改规范文字无需运行这项检查。不得通过放宽规则、随意增加白名单或改基线掩盖问题；共享实现确实变化时，核对实际加载版本后再按现有机制同步登记。

资源局部同步使用 `scripts/asset-versions.mjs` 的 `syncAssets({paths:[...]})`：只更新指定资源及其引用，合并保留登记表其他条目；`check:true` 只读。不得用局部资源集合重建完整登记表；全量发现与局部更新是不同语义。回归 `tests/asset-versions.test.mjs` 包含其他登记不被丢失的断言。

组件库负责可视配方与演示，本索引负责模块契约、接入边界和实际使用者，两者互相链接，不再另建一套组件清单或生产实现。新 UI 能力需要补充展示，单工具特有行为则保留在该工具自己的说明中。

## 先查这些入口

页面级整理采用 [对话生图模块化样板](page-module-standard.md)：记录真实入口、职责分层、逐链替换与验收边界，未迁移部分明确列出，不以拆文件代替复用。

工作台专属源码位于 `static/app/workspace/`，不归入通用模块：六个职责文件经 `scripts/build-workspace.mjs` 合成为 workspace-runtime.js，chat-controller.js 独立加载；生成产物不手改。共享词法状态尚未解耦，保持单执行单元与原脚本时序。详细职责／命令／限制见样板文档，回归 `tests/test_workspace_modules.cjs`。

对话生图的小队成员回复各自保存为普通助手消息，附带 `speaker`。实时回复和历史恢复都用 `chat-controller.js` 的 `renderMemberMessage`，复用 `ChatTranscript` 的正文渲染、`ChatActions` 的操作和 `ChatConversations` 的历史。旧的 `party.replies` 记录继续按原消息 ID 处理。

单人发送使用当前入口选中的 `persona_id`，加载历史时恢复会话绑定的角色。单人和小队消息共用 `ChatPartyRun.decorateSpeaker` 显示角色名称及头像。角色的名称、简介、身份与已启用的技能由 `trial_context` 组装后交给模型。

对话生图通过 `ChatConversations.create({includeRoles: true})` 查询当前账号的普通、角色和小队会话。搜索、分页和归档共用这一范围。历史接口默认使用原有普通会话范围，角色侧按角色 ID 查询。

文字助手从主侧栏打开 `generation-workspace.html?chat=1&assistant=1`。沿用 `ChatConversations`、`ChatSession` 和 `ChatPersonaPicker`，独立记住上次打开的会话。模式选项直接写入流式请求的 `tool_mode`，默认查询。文字回复由共享控制器处理，生成执行器保持在对话生图。模拟回归见 `tests/test_workspace_modules.cjs`。

旧版 GPT 对话和独立对话生图地址转到同一个工作区。旧 `chat-gen.html` 地址通过共享消息组件查看该账号在当前浏览器保存的本地历史，发起新对话后使用当前会话存储。普通角色续聊优先使用已验证的后台摘要。获准进入后台摘要的新轮次以已验证摘要或短摘录进入续聊，早期未登记对话仍可由请求内压缩。回归见 `tests/test_generation_workspace_entry.cjs` 和 `tests/test_chat_persona.py`。

本机登录后，文字助手可发送三行选定文件指令。首行 `/files "绝对目录"`，第二行 JSON 文件名列表，第三行起填写任务。`routers/chat.py` 校验同源登录，再复用 `core/party_files.py` 的文件指纹和 `core/agent_files.py` 的只读工具。此轮工具只读、遵循角色的技能工具白名单，模型需要支持工具调用。对话历史保存任务正文，文件目录和选择清单仅用于本轮。模拟回归见 `tests/test_chat_selected_files.py`。

小队派工的 SSE 和历史记录共用同一助手消息 ID。任务排队和重启恢复在 `routers/party_chat.py`，小队步骤和已冻结的工具调用检查点在 `core/party_engine.py`。共享模型循环在 `core/agent_runtime.py`，MCP、画布查询、提案和审批式文件工具经 `ToolGateway`。角色文件整理沿原派工接口调用 `core/party_files.py`，回归见 `tests/test_party_dispatch.py`。

单聊和小队回复的角色头像共用 `static/modules/chat-party-run.js` 的入口，按发言者 ID 通过 `PersonaLibraryEmbed.open({ personaId })` 在当前对话上打开原人设库的「档案」页。关闭面板后回到原对话。

人设库快捷运行与对话小队共用 `POST /api/party/stream`。人设库提交 `quick_run` 并通过 `GET /api/party/teams/{party_id}/quick-runs` 读取已有快捷运行记录，保留旧事件格式、成员选择和续跑。快捷文字运行与对话群聊使用 `party_engine.member_text_reply` 发起成员回复。游戏工作台、Telegram 项目派工与旧客户端继续使用兼容的 `/api/packs/parties/{party_id}/run`。人设库和对话小队通过 `PUT /api/packs/personas/{name}` 更新默认模型，模型校验与其他角色更新共用写入路径。回归见 `tests/test_persona_trial.py`。

Tripo Studio 与「3D 生成」的 Tripo API 通道共用 `tools/tripo-studio/plugin/client-src/local-api.js`。浏览器模块由本机 Tripo 代理提供，请求使用 `/dsh-tripo-studio/`，共用站点握手、项目接口和 CSRF 校验。回归见 `tests/test_tripo_studio.py` 和 `tools/tripo-studio/plugin/tests/local-api.test.mjs`。

限次重复文字派工与自动续写沿用相同的持久队列，间隔、次数和首轮任务直接读取用户消息。角色定时任务和小队到期任务由 `core/agent_schedule.py` 管理唤醒，小队队列提供下一次到期时间。角色模型执行期间仍可唤醒已到期的小队任务。自动续写保留轮数上限、截止时间与重启后未知结果校验。回归见 `tests/test_agent_schedule.py` 和 `tests/test_party_repeat.py`。

「生成数据」通过账号范围的 `/api/agent/runs?include_party=true` 同时展示画布和小队运行。画布继续按游标读取审计事件，小队详情读取当前运行状态和步骤。两者共用列表、详情和事件刷新入口，小队审批和恢复继续使用已有持久队列。回归见 `tests/test_agent_runs_api.py` 和 `tests/test_dashboard_request_state.cjs`。

`core/agent_runtime.py` 通过 `core/canvas_agent_tools.py` 将 ComfyUI 模板、依赖计划、环境、模型目录、安装来源、插件候选和 DCC 作业查询接入 `ToolGateway`。查询继续使用既有执行模式与服务参数定义。DCC 作业查询扫描产物并更新返回视图，落盘更新仍由既有刷新入口处理。回归见 `tests/test_agent_service_queries.py`。

Unity 地表生成、DCC 投递与回收、ComfyUI 测试与取消、安装任务重试与取消、节点插件安装使用同一网关校验和画布审批。派发记录由 `RunRecorder` 落盘，未取得明确结果的操作保留未知状态。ComfyUI 固定版本安装、实例重启及可信 Python worker 测试继续使用原有专用审批。回归见 `tests/test_agent_integration.py` 和 `tests/test_comfy_workflow_builds.py`。

已启用的插件可从画布 AI 的「插件」菜单打开卡片，也可在「工作流与节点包」点击「查看表单」。两个入口共用 `CanvasComfyBuilds.openPluginPreview`，打开时重新核对版本及摘要。声明式表单通过 `CanvasPluginUI.mount` 使用字段默认值，在现有 iframe 沙箱内预览。模拟回归见 `tests/test_canvas_agent_ports.cjs`、`tests/test_canvas_comfy_builds.cjs` 和 `tests/test_canvas_plugin_ui.cjs`。

节点包可声明 `contributions.page`，通过相同的画布 AI 菜单和「工作流与节点包」直接打开。两个入口共用 `CanvasComfyBuilds.pluginPageLink`，独立页面由宿主校验本机登录、启用状态和版本摘要后渲染纯文本。页面使用限制脚本、外部资源和嵌入的内容安全策略。回归见 `tests/test_node_catalog.py` 与 `tests/test_node_plugin_package.py`。

画布侧栏可在输入区直接选择查询、计划、执行或验证，也可输入 `/ask`、`/plan`、`/execute` 或 `/verify` 加任务。模式由 `core/canvas_agent.py` 在服务端约束，`core/agent_context.py` 管理本地历史裁剪和 `todo_write` 的全量替换契约。对话历史的「分支」使用 `POST /api/conversations/{id}/fork`，也可传 `message_id` 复制截至指定消息的记录。新会话沿用角色与已保存产出，后台运行由各自原会话持有。

画布「联网」和 `/browse` 使用 `core/agent_web.py` 的同一个 `web_fetch`。指定 `/browse` 地址时，参数和重定向均限本轮授权名单，回复保留正文预览、标题和链接。「联网」仍可在执行模式按既有审批使用配置好的 Brave Search。回归见 `tests/test_agent_web.py`、`tests/test_agent_browser.py` 和 `tests/test_canvas_agent_state.cjs`。

画布可输入三行文件读取命令。第一行是 `/files "目录"`，第二行是 JSON 文件名列表，第三行写任务。前端将明确选中的文件通过 `fileSelection` 传给本机 Agent，模型接收文件名和调用得到的正文。插件工具通过画布请求的 `pluginTools` 指定现有节点版本，`core/agent_plugin_tools.py` 复用节点目录和纯文本执行器，在每次执行前复核版本和启用状态。

Agent 运行和定时任务的实时元数据由 `core/agent_event_bus.py` 汇集。`AgentStore.append_event()` 和定时任务状态成功落盘后发布更新，已登录的本机账号通过 `/api/agent/runs/events/stream` 订阅。消息只附带资源标识、状态或游标。慢订阅收到 `resync_required` 后按原接口刷新，审计详情继续从账号隔离的运行记录加载。已验证账号过滤、连接权限、落盘后的消息顺序和队列溢出。

角色详情的「任务」标签由 `static/app/skill-library.html` 的 `renderRoleSchedules()` 渲染，沿用现有表单、按钮、确认组件和 `PageLifecycle.poll()`。后台 `core/agent_schedule.py` 监听私有 `jian.md`，先记录内容指纹再发起文本生成，最后将该计划最近 10 条结果写到同目录的 `exec-log.md`。已验证 Windows 文件替换唤醒、账号隔离和失败重启后的内容去重。

小队派工接受三行资料处理指令。第一行 `处理目录 "绝对路径"`，第二行 `发送给模型 ["文件名"]`，第三行及后续为处理要求。`core/party_files.py` 只读取显式指定的同目录普通文件，每次最多八份，支持 UTF-8 文本、PDF、DOCX、XLSX 和 PPTX。对话所选模型拟稿，审批卡显示确切的 Markdown 内容及本地输出路径。批准后只新建固定文件，重复执行识别已写入的同一内容。使用模拟模型验证了本机 API 从派工、审批到写入和重启续跑。

`static/modules/chat-party-run.js` 共用任务卡渲染实时和历史状态。取消使用 `POST /api/party/run/{run_id}/cancel`，取消决定随运行记录保存。对话删除使用同一队列检查未结束任务。文件回执逐项记录路径和结果，重试会沿用已移动的记录。

小队任务卡通过同一状态监听处理实时消息和轮询。观察到同一任务从执行中切换到完成时，调用公共 `UIKit.toast`。第一次看到已完成的历史记录保持静默。回归见 `tests/test_chat_presentation.cjs`。

小队出图在 `core/party_engine.py` 调用 `core/unified_asset_storage.py` 的 `output_artifact_id`，向事件、步骤和运行记录写入同一个 `artifact_id`。该函数为已落盘且位于当前账号输出目录中的文件生成稳定身份。`routers/assets.py` 的单项和批量素材入库沿用该身份及现有归档逻辑，素材条目仍有独立的分组管理 ID。隔离回归见 `tests/test_unified_asset_routes.py`。

`routers/rodin3d.py` 将已登录账号提交的云端 GLB 任务与账号关联，沿用账号输出目录和 `describe_output_artifacts`。任务状态、历史和素材库归档共用产出物身份。缺少归属记录的旧模型沿用原下载入口。回归见 `tests/test_rodin3d_topology.py`。

同一云端 3D 任务的提交与终态查询共用 `core/agent_usage.py` 的任务用量记录。`routers/rodin3d.py` 在当前账号查询到任务号匹配的终态后，仅用上游明确报告的 Token 或费用补齐空字段。适用入口包括生成、拓扑和重做。回归见 `tests/test_rodin3d_topology.py` 与 `tests/test_agent_usage.py`。

小队选定目录的报告任务由 `core/party_files.py` 核对所选资料的权限和文件指纹，再调用 `core/document_extract.py` 提取正文。PDF 走 `pypdf` 的文本层，DOCX 提取段落和表格单元格，XLSX 提取单元格值与已有公式缓存，PPTX 按演示顺序提取幻灯片文本。解析器返回文本、文件格式和截断状态，单文件上限 10 MiB，默认最多返回 16,000 字符。格式与选定目录读取回归见 `tests/test_document_extract.py`。

画布本机助手的 `POST /api/mcp/agent` 用 `fileSelection` 提交目录及本次文件。`core/agent_files.py` 复用 `party_files` 的路径及指纹校验。可列出、读取、按文件名筛选、搜索正文与审批式创建报告、编辑单个文本片段及移动到已有分类。审批展示确切路径和变更，保存前复核文件指纹。显式选择的 `AGENTS.md`／`CLAUDE.md` 仅作为本次交付格式参考。回归见 `tests/test_agent_files.py` 和 `tests/test_mcp_tools.py`。

`core/agent_tasks.py` 通过 `run_task` 为画布执行模式提供 `validate_json` 和 `validate_csv`。工具复用选定文件的指纹和读取规则，经 `ToolGateway` 审批后运行。模型只能填写任务枚举和已选文件名，任务与文件扩展名须匹配。JSON 校验优先使用通过自检的 Windows x64 AppContainer 包，包缺失或自检失败时使用固定 Python 校验器。CSV 使用 Python 标准库处理 UTF-8 逗号分隔文件，逐行检查列数，返回行列数或问题所在行。回归见 `tests/test_agent_tasks.py`。

`core/party_files.py` 在文件授权和实际读取、写入、移动时复用应用私有数据检查。画布、文字助手和小队共用该边界。用户选定的项目资料继续使用现有的链接检查与文件指纹。回归见 `tests/test_agent_files.py`。

画布委派的子会话由 `core/delegated_sessions.py` 保存，消费者为 `routers/mcp_tools.py` 的角色委派。续聊可指定原 `session_id` 或 `latest_session: true`，范围由账号、画布、委派方及成员限定。子会话保留最近六轮脱敏的任务与回答，每轮重新计算工具权限。回归见 `tests/test_delegated_sessions.py` 和 `tests/test_mcp_tools.py`。

人设库「记忆」筛选区的「召回预览」复用当前关键词和工作范围查询 `/api/packs/personas/{name}/memory/debug`。预览展示四类注入文本、Token 估算和未纳入原因。切换角色、筛选或收起预览会使旧响应失效。回归见 `tests/test_library_request_races.cjs`。

角色事实由 `core/persona_facts.py` 统一读写 `memory/facts.md`，人设库、角色卡、自动提炼、全文检索和召回共用。兼容读取旧 JSON，首次整理或更新时迁移并备份。角色时间线由 `core/persona_memory_timeline.py` 使用同一来源，按本机时间 04:00 切换日期。今日、每日、近六日及长期 Markdown 为派生视图。画布、角色试聊和小队沿用原召回入口。回归见 `tests/test_persona_memory_timeline.py` 和 `tests/test_persona_memory.py`。

角色会话的活跃十轮摘要、归档入口与后台定时重试共用 `routers/ability_packs.py` 的队列。启用自动记忆的角色在 `routers/chat.py` 保存完整文字回复时标记轮次，升级前历史和分支复制内容不补算。双段摘要保存在角色目录下的 `memory/summaries/`，按账号、会话和摘要材料去重，格式修复每轮最多一次，同一批材料最多三轮。普通流式续聊只读取当前账号和当前会话中通过消息来源校验的活跃快照。会话删除入口从同一路径清理摘要与回执。角色事实继续经原有 JSON 提取与召回链路。回归见 `tests/test_chat_persona.py`、`tests/test_persona_trial.py` 和 `tests/test_persona_memory.py`。

角色调度器每 30 分钟检查自动总结材料。`auto_summarize_accounts()` 将成功处理的逻辑日和最近 32 次材料哈希持久化到 `auto-memory.json`。跨日相同材料跳过，失败材料在下一次检查可重试。手动总结继续走当前对话的总结请求。

启用自动记忆的角色会话归档后，由 `routers/canvas_tasks.py` 将当前账号的会话标识交给 `queue_archived_role_summary()` 后立即返回。后台归档总结和每日总结共用角色材料水位，使用成功指纹跳过重复调用，失败由既有维护轮次重试。验证见 `tests/test_persona_trial.py`。

时间线首次启动及跨逻辑日先保存上一日的最终稿，再滚动本周、长期与当前日视图。写入前后的文件指纹记录在 `memory/timeline-state.json`，替换后一旦中断可安全重入。手工修改的 Markdown 文件保留并记录告警。顺序和中断回归见 `tests/test_persona_memory_timeline.py`。

角色日记蒸馏通过 `distill_yesterday_role_memory()` 使用现有角色模型和前一逻辑日的归档。生成结果以独立日记保存，模型失败时保留归档及后续重试资格。模拟上游回归覆盖内容去重和手工修订保护。

角色长期蒸馏通过 `distill_longterm_role_memory()` 按日期水位读取滚出六日窗口的归档，使用同一角色模型提炼。可核对的上一份长期摘要用于合并，新的结果另存为带日期的 Markdown。现有 `longterm.md` 继续作为直接读取原摘要的回退视图。模拟回归覆盖第七天进入长期窗口、失败重试及人工修订保留。

`recall_distillations()` 验证日记或长期摘要的内容指纹与当前有效源条目后，向角色召回和调试接口提供替换文本。摘要使用现有时间线预算，调试保留关联源条目 ID。删除、禁用或过期的条目使相关旧摘要退出召回。

人设库「记忆」内置关键词、轨道和工作范围筛选。`renderMemory()` 复用 `RequestControl.gate()` 和原有记忆操作，搜索走 `GET /api/packs/personas/{name}/memory/search?manage=true`。管理查询在临时全文索引中读已通过脱敏检查的条目，包含停用条目，现有 Agent 继续使用持久化的召回索引。搜索结果保留编辑、启停、固定和删除入口。

角色记忆的四段装配由 `routers/ability_packs.py` 的 `assemble_persona_memory()` 管理。固定、画像、工作和时间线分别按 400、450、550 和 400 个估算 token 限制。略去的超预算条目保留整条边界，对应段标明数量。画布、小队和角色试聊沿用原召回入口。登录后可通过记忆 `/debug` 查看实际装配、分段预算和未纳入原因，查询使用临时索引。

`ChatMedia.mountImage(parent, options)` 在既有 createImage 上组合占位替换、加载失败与原图预览；返回 `{card,img,ready}`。options 沿用 src／ratio／previewSrc／bindZoom，新增 onView、progress、onReady；bindZoom 优先于 onView，兼容旧调用。progress 为既有 CardProgress 服务，onReady(slot) 仅在仍连接的占位成功替换后触发；组件不管理业务会话或全局待完成列表。当前生产消费者为对话生图，失败提示保留历史原图入口。回归 `tests/test_chat_media_mount.cjs`、`test_chat_presentation.cjs`。

设置卡片组合：`static/modules/settings-cards.js` → `SettingsCards.tile/bindNavigation/gate/focusCard`，MCP／CLI 两页使用。tile 只负责现有样式外壳、状态与原生开关，meta 由页面提供已转义的可信模板；接口、授权、登录与持久化仍由页面持有。gate 按 key 复用进行中的 Promise，结束／失败释放，不自动重试有副作用操作；只适合同一个资源的同类请求，不能合并不同参数的任务。focusCard 在返回列表后恢复原卡焦点。回归 `tests/test_settings_cards.cjs`，API／ComfyUI 尚未接入该组合。

| 能力 | 现有入口 | 适用范围与边界 |
| --- | --- | --- |
| UI 组件库、公共样式与基础 UI | `static/app/ui-kit-preview.html`、`static/css/studio-ui.css`、`static/css/ui-kit.css`、`static/modules/ui-kit.js` | 先查展示／配方，再引用真实组件及其行为；不能只复制颜色后重新实现 |
| 按钮忙碌态 | `UIKit.busy(button, on, label)` | 已接入 2D／CG 细化、扩图、抠图、文字抠图。保留原按钮节点、图标和文字；结束后页面仍须按输入可用性计算 disabled，上传／清除时同时考虑运行状态。不能用于需要保持可点击的“终止”按钮；回归见 `tests/test_tool_feedback.cjs` |
| 普通提示与确认 | `UIKit.toast`、`UIKit.confirm` | 视频页保留 showToast／showConfirmDialog 适配入口；通配符提示保留替换上一条和自定义时长。success 映射为组件的 ok，message 映射为 body；危险确认保持原安全规则，不套普通确认。回归见 `tests/test_tool_feedback.cjs` |
| 现有菜单行为层 | `UIKit.menuSurface(element, options)`；`UIKit.menu/ctxmenu` 内部复用 | 复用开关、边界定位、键盘、菜单互斥、Esc／外部关闭、焦点及监听释放。open(at, opener)/close()/destroy()，items 选择可操作项，show 对接旧显隐样式，onClose 释放临时 DOM。TTS 参数／音频菜单、视频片段右键菜单、技能添加／排序与画布 Agent 插件选择已接入。插件选择使用 `closeOnSelect: false`，版本和启用状态来自 `CanvasNodeCatalog`。回归 `tests/test_menu_surface.cjs` 与 `tests/test_canvas_agent_ports.cjs`，隔离样例 `/static/app/menu-surface-preview.html` |
| 模型分组与选择渲染 | `static/modules/model-picker.js` → `ModelPicker` | 已有模型分组、档位、分辨率能力、比例和渲染方法；各页面尚未全部统一，不能假定它已包含所有引擎的选择流程 |
| LoRA 激活卡片 | `static/modules/lora-active-bar.js` → `LoraActiveBar.create(root, options)` | 文生图和视频共用渲染、强度浮层、移除与事件生命周期；`render(items)` 读取页面数据，preview/onStrength/onRemove/onToggle/onAdd 适配行为。视频不提供启停回调，保留片段归属、草稿与添加入口；组件不负责存储或触发词。重绘清理隐藏定时器，同容器重建先销毁旧实例，可显式 destroy。沿用原 lac 样式，不代表其所有视觉已符合 UI Kit；回归 `tests/test_lora_active_bar.cjs`、加载顺序 `tests/test_lora_load_order.cjs` |
| 生成参数 | `static/modules/generation-controls.js` → `GenerationControls` | 比例、分辨率、数量、种子和菜单状态；模型实际允许的值由适配器提供，注意页面级状态不能随意用于多个独立实例 |
| 生成参数面板 | `static/modules/generation-options-panel.js`、`generation-menu-position.js` | 基于现有生成控件组合面板及定位；保留源控件的事件与参数含义，不另建平行状态 |
| 生成浮层定位跟踪 | `GenerationMenuPosition.place(menu, anchor, options)` | 只跟踪已打开的菜单；关闭、卸载或锚点隐藏后释放跟踪与无使用者的锚点观察，最后一个菜单关闭后断开全页 MutationObserver；再次打开由 place 恢复。保留 UI 缩放坐标、对齐、翻转和视口约束；回归 `tests/test_generation_menu_position.cjs` |
| 单图上传入口 | `static/modules/upload-zone.js` → `UploadZone.bind`、`bindClear`、`createImageUploader` | 点击／拖放／粘贴、清除及单图上传；上传器支持取消和过期响应隔离。大图压缩、遮罩或其他接口走具名适配，不强塞成普通单图 |
| 多参考图 | `static/modules/ref-image-manager.js` → `RefImageManager` | 图片列表、预览、提示词引用及相关交互；它不是完整音视频参考管理器，视频首尾帧、音轨等差异应单独适配 |
| ComfyUI 运行时 | `static/modules/comfy-tool-runtime.js` → `ComfyTool.create` | 连接、提交、进度事件及历史轮询；不要逐页复制请求和完成判定逻辑 |
| 单图任务流程 | 同上 → `ComfyTool.imageTask` | 上传图驱动、取首张结果的图片工具：任务状态、占位、归档与历史保存；多图批处理、文本结果、视频和语音不能未经适配直接套用 |
| 细化工作流 | 同上 → `ComfyTool.refinementWorkflow` | 当前 2D／CG 细化共享图，保留各自默认种子和提示词；其他模型或节点图不能仅凭用途相近就套用 |
| 结果归档 | `static/modules/comfyui-utils.js` → `ComfyOutput.save` | ComfyUI 图片落盘及失败回退；需要令牌的调用保留相应参数，不在页面内复制归档请求 |
| 图库与结果操作 | `static/modules/gallery/display.js`、`list.js`、`card.js`、`lightbox.js` 及相关源模块 | 初始化、历史分页、卡片、预览、收藏与操作；`GalleryList.init` 负责首次历史加载，不在页面再次初始化同一图库 |
| 实时图库更新 | `GalleryDisplay.init({liveImages:true, ...})`；主界面 `StudioStats.subscribe` | 嵌入工具共享主界面连接，独立页保留本地重连；不要为同一图库另开一条 `/ws/stats` 连接 |
| 图库定时导入扫描 | `static/modules/gallery/auto-scan.js` → `GalleryDisplay.AutoScan` | 有 PageLifecycle 时共用 poll，隐藏／失活暂停周期调度；首扫保留一次性延时及可见性判断。无生命周期的旧独立消费者保留原 interval 兼容。手动扫描不受隐藏限制、防重入，destroy/reinit 后旧响应不再更新图库。启动自检只读，不替换真实 API、不改登录存储或销毁重建生产实例；行为测试见 `tests/test_gallery_scan_lifecycle.cjs`。修改源文件后同步 bundle 与实际引用版本 |
| 进度显示 | `static/modules/comfy-progress.js`、`card-progress.js` | 工具进度区与结果卡进度；按实际事件更新，不伪造进度或引擎不支持的取消能力 |
| 保留原布局的任务反馈 | `ComfyProgress.create(ids, {visibility, display})` | visibility 支持默认 active 类、display、hidden；paint(percent,text,state) 钳制数值，null／非有限值不显示百分比，fail 不冒充完成，附带 ARIA。TTS／视频／三视图／Rodin 共用绘制，阶段计算仍由业务提供；TTS 计数在音频成功返回后递增，三视图仅结果成功后完成，旧隐藏计时器在新任务开始时取消。回归 `tests/test_shared_task_feedback.cjs`；组件能力不等于所有既有阶段百分比都已重新校准 |
| 参数滑块数值反馈 | `UIKit.range(input, {output, format, min, max, onInput})` | output 为元素／ID，sync 同步程序写值后的标签、ARIA 与轨道；默认每次读取当前 min/max，保留 max=0；同输入重绑替换旧监听，destroy 释放。TTS 七个参数滑块、三视图一致性、Rodin 面数已接入；原始输入值和业务参数仍由页面持有。回归 `tests/test_shared_task_feedback.cjs` |
| 单字段输入弹窗 | `static/modules/text-dialog.js` → `StudioTextDialog.ask` | 精确保留输入值、空串、取消、焦点恢复、maxlength；可提供已有类名，禁止复制整段弹窗函数 |
| 页面生命周期 | `static/modules/page-lifecycle.js` → `PageLifecycle` | 激活／隐藏、展示轮询、释放；poll 在文档隐藏时取消待执行计时，恢复后只保留一个调度，慢请求不重叠；生成、保存、录音仍由业务持有，不因暂停展示轮询中止。回归 `test_page_background_work.cjs`、`test_page_lifecycle.cjs` |
| 对话任务与图片卡 | `static/modules/chat-tasks.js`、`chat-media.js` 等 | 对话任务上下文、参考说明和图片卡；先核对已有对话模块，不能再把普通工具和对话工具分别复制成两套完整生成流程 |

`static/modules/gallery/bundle.js` 是生成副本。编辑对应源模块并同步实际加载产物，不能把 bundle 当成另一套源码单独维护。

角色详情的「记忆」页复用角色试聊历史接口，在「最近对话」下拉列表中显示当前账号最近五场未归档的角色单聊。点击标题通过 `conversation_id` 打开原会话，点击「预览文本」通过现有会话详情接口读取文字。

## 已核对的近期接入范围

| 能力 | 实际消费者 | 验证入口 |
| --- | --- | --- |
| `imageTask`、`createImageUploader` | `2dstyle`、`cgstyle`、`kuotu`、`rmbg`、`textmatting` | `tests/test_shared_image_task.cjs`、`test_image_tool_adapters.cjs`、`test_image_upload_races.cjs`、`test_rmbg_upload_clear.cjs`、`test_upload_zone.cjs` |
| `refinementWorkflow` | `2dstyle`、`cgstyle` | `tests/test_image_tool_adapters.cjs`；可传入迁移前快照目录比对实际工作流 |
| `StudioTextDialog.ask` | TTS、人设库、API 设置、ComfyUI 设置、主界面设置模块 | `tests/test_text_dialog.cjs`；设置模块通过已有类名保留其样式 |
| `liveImages` 共用连接 | `2dstyle`、`cgstyle`、`kuotu`、`rmbg`、`gaoqingxiufu`、`watermark-removal` | `tests/test_shared_gallery_setup.cjs`、`test_shell_connection.cjs` |
| 图库配置及首次加载去重 | `2dstyle`、`angle`、`cgstyle`、`gaoqingxiufu`、`kuotu`、`promptgen`、`rmbg`、`textmatting`、`watermark-removal`、`yichuwuti`；各页去重范围不同 | `tests/test_shared_gallery_setup.cjs`；仍需按实际页面核实其他加载路径 |

以上测试覆盖不代表真实模型生成已端到端验收。已有记录中，浏览器可验证页面初始化、输入弹窗与取消；未登录的模型列表及真实生图另行验证。

## 开发时如何使用

### 进行中请求复用

`static/modules/request-control.js` 提供 `RequestControl.gate()`：创建独立作用域的 `run(key, work)`，同 key 的进行中调用共享 Promise，成功或失败后释放。必须先加载该模块，再加载消费者；`SettingsCards.gate()` 保留兼容入口并转发到它。当前用于 MCP、CLI、API、ComfyUI 设置、角色库、资产库及生成统计七页。生成统计的导出和 Agent 用量读取各自合并重复请求。生成任务筛选继续取消上一请求，防止旧结果覆盖新条件。Agent 用量复用现有明细表格和刷新入口，调用 `GET /api/agent/runs/usage` 读取当前账号汇总及最近 10 条记录。模拟回归见 `tests/test_dashboard_request_state.cjs`。

key 必须覆盖资源和请求参数；不同请求不能借用同 key。该模块不缓存结果、不自动重试、不保存密钥，也不代替业务锁与最新请求归属校验。角色详情用打开版本隔离导航后的旧响应；资产提示词用请求版本及筛选 key 双重校验，防 A→B→A 旧结果回填。回归见 `tests/test_library_request_races.cjs`、`tests/test_settings_cards.cjs`。

通配符设置为第八个页面消费者：列表与单类型读取复用 `RequestControl.gate`；随机组合、语法校验采用各自单执行锁，运行中不另起新任务。保存用业务锁覆盖按钮和 Ctrl/Cmd+S，保留 PUT 仅在 404 时转创建的接口语义。以上入口共用 UIKit.busy；编辑切换／清空用版本隔离，保存结果同时核对当前名称及正文，随机组合／校验核对输入快照。回归 `tests/test_wildcard_request_state.cjs`，未执行真实用户数据写入。

API／ComfyUI 设置复用范围补充：API 的协议探测、连接验证、拉取模型与 ComfyUI 的工作流列表使用 `SettingsCards.gate` 去重；两页执行反馈复用 `UIKit.busy`。它们没有采用 MCP／CLI 的卡片组合。服务结果按对象／地址／当前密钥输入校验归属（不记录密钥），工作流读取使用请求版本并清空待替换配置，测试结果校验原工作流归属；模型测试与保存仍是业务接口，不自动重试。回归 `tests/test_settings_request_races.cjs` 使用合成数据，无真实密钥或生成。

### 共享交互接入契约

首次加载归属迁移时，必须用真实接收模块验证请求和渲染，不能只在测试桩的 init 中假定它会加载。`GalleryList.init` 负责主动读取第 0 页并返回该 Promise，在绑定滚动观察前启动，避免首屏不可见时不加载或观察器先读第 1 页。回归 `tests/test_gallery_initial_read.cjs`；展示层不重复请求第一页。

加载锁同时核对后续调度：不能让“继续加载”的条件永远被当前锁挡住；下一轮应在当前请求释放后启动，旧 finally 不得解锁新请求。读取中切换范围／要求重新读首页时须保留最新刷新意图，旧结果不得回填，不可直接以“正在加载”丢弃切换。图库现已采用这些规则；三视图、视角、去水印不再重复请求首次历史或覆盖公共分页事件。真实列表测试覆盖首屏填充和范围切换，不能只测外层调用次数。

读取失败保留失败页并由直接重试入口请求同一页，不跳页；失败后暂停筛选／滚动自动续页，避免自动重试循环。响应格式异常不能当成功空结果。分页按真实媒体身份去重，不能仅凭时间戳丢弃不同图片；渲染本次新增记录，不对累计列表排序后按旧下标切片。重复初始化替换监听／订阅；列表的筛选订阅、分页点击与批量按钮已有释放／单入口处理。回归 `tests/test_gallery_read_integration.cjs` 同时执行真实 display 和 list，覆盖失败、重试、分页、乱序数据及重初始化。

- **状态单一归属**：组件、任务运行时和业务数据各自职责明确，同一选中值／运行状态只有一个真实来源；通过既有回调或订阅同步，不额外建页面副本互相覆盖。多个实例不得共享无意的全局状态。
- **状态封装与显式通信**：每个模块只管理自身职责内的状态，对外提供具名读取／操作／订阅接口；共享业务状态由一个明确的所有者管理，不是每个模块各存一份。调用方不能直接修改模块内部对象，也不能用扫描其他页面 DOM 或读写临时 window 变量代替接口。跨模块依赖通过初始化参数、服务对象或具名导入提供；同层模块不互相调用形成循环，页面入口负责组合与生命周期接线。不为此机械增加全局状态库或事件总线。
- **依赖与初始化可追踪**：模块声明所需服务、初始化入口与清理方式，入口显式准备依赖后初始化；不能依赖另一文件恰好先执行、隐含顶层副作用或跨文件函数提升。外部库可有明确加载顺序，但须在入口可见并有必要检查。遗留共享作用域／拼接构建仅作兼容边界，记录消费者、原因及以显式接口替代的退出条件，不能作为新模块模板。
- **生命周期完整**：初始化可重复调用但不能重复绑定；明确事件、定时器、订阅、观察器和临时资源的释放入口。页面隐藏时暂停非必要展示刷新，恢复时避免重复初始化；正在生成、上传、保存或录音的业务任务不因隐藏被误停。
- **异步结果隔离**：更换／清除输入、切换对象或销毁组件后，旧响应不能覆盖新状态；按现有能力取消请求或校验请求标识。同一任务防重复提交，结束／失败后依据当前输入与模型状态恢复按钮；可终止按钮不能套用禁止点击的 busy 状态。
- **取消与收尾归属**：取消请求不等于旧回调必定停止；成功、失败及 finally 中的解锁／加载状态都校验当前请求归属。资源 ID 会在重连后复用时，同时校验连接／任务版本，不能只比 ID。相关展示的错误状态应一致，避免列表已失败却保留无标识的旧图表和分页。
- **编辑与保存隔离**：清空／新建也属于对象切换，必须使待返回的详情失效。写入响应更新编辑区前核对对象版本及提交时输入，不能覆盖用户后来输入的草稿；按钮 disabled 不代替业务锁，快捷键等其他提交入口必须走同一锁。读取可共享，写入不能因失败盲目重放。
- **请求与更新复用**：同一资源优先复用既有请求、订阅和缓存入口，不为每张卡或每次切页新增轮询／连接。缓存明确键、失效和刷新条件；不缓存错误为成功，不复用其他账号或不兼容参数的结果。重试必须有边界，生成、保存等有副作用操作不得盲目自动重放。
- **渲染与加载按需**：先定位阻塞再优化；优先局部更新，避免为状态变化重建整个按钮、列表或弹层而丢失焦点／选择。大资源和低频面板按需加载，加载中复用进行中的初始化；不以预加载全站或隐藏反馈换取表面流畅。虚拟列表等仅在数据规模和测量支持时采用。
- **接入验收覆盖边界**：按改动风险检查连续点击、切换后返回、失败重试、运行中清除输入、旧响应返回及销毁重开；无关场景不机械全测。安全确认、业务协议、角色翻面／音视频／3D 等专属语义不因复用被删减。

### 业务模块转公共模块的判断与验收

开发、修复和页面整理前，由实施者主动检查是否存在相同能力，不等待用户提醒。模块归属按职责和实际使用判断，不由原目录永久决定；代码长、文件大或未来可能用到，不是公共化理由。

| 判断项 | 适合提取公共能力 | 保留页面业务 |
| --- | --- | --- |
| 真实消费者 | 已找到第二个需要同一行为的页面／工具 | 只有当前页面有明确需求 |
| 差异表达 | 文案、接口、参数、数据及回调可覆盖差异 | 核心流程、安全规则或生命周期明显不同 |
| 依赖边界 | 能明确传入容器、数据和服务，状态有唯一归属 | 深度依赖页面全局变量且尚未解耦 |
| 演进方向 | 同类修复应让所有消费者共同受益 | 各页面规则需要独立演进 |

发现第二个消费者时，先比较真实调用链与行为差异；只提取共同部分，页面专属编排继续保留。深度依赖不是复制第二套的理由，应先判断能否以小范围适配解除依赖；无法合理统一时记录具体差异，不强造通用框架。

迁移不能只移动文件或改名：明确输入、输出、回调、状态与释放接口，移除隐含的页面 DOM／全局变量依赖，不按页面名堆分支。原页面与第二个页面实际接入同一实现，确认旧调用退出后删除重复代码；按实际影响验证双方，更新本索引、CODEMAP，涉及可视交互配方时同步组件库。尚未完成第二个消费者接入的，只能记录为提取候选或待验证能力，不能宣称复用完成。

验收依据是“多个真实消费者使用同一实现、重复执行链已退出、原行为与操作路径保留”，不是拆出文件数。源码精简统计计入新增公共代码，未测量不宣称性能收益。

模块整理交付时分别报告：①源码职责是否分区；②状态所有者及通信接口是否明确；③隐含共享变量／初始化依赖是否解除；④公共能力是否经第二个真实页面接入验证。仅完成①只能称源码拆分；业务模块不要求都有第二个消费者，宣称公共复用的能力必须满足④。未完成项列出具体依赖和下一步，不用“已模块化”笼统覆盖，不继续靠拆文件数量代替解耦。

### 接入步骤

1. 按需求查表，搜索候选模块的导出及至少一个真实消费者；索引找不到时继续查仓库。
2. 确认输入、输出、状态归属、依赖顺序和释放方式；优先配置或组合已有能力。
3. 只补实际缺口。扩展公共 API 时兼容现有消费者，工具差异通过配置、回调或适配器表达。
4. 迁移时替换真实调用链，核对操作路径、旧入口、事件及初始化次数；确认无调用后清理旧实现。
5. 运行与影响匹配的检查，更新本索引的边界和消费者。不要为日常接入机械跑全量测试，也不要为了共用引入新的审批步骤。

新增索引项应至少写明：**源码入口／API、适用边界、真实消费者、相关测试或未验证项**。计划中的能力必须标为“待实现”，不得放入已交付清单。
