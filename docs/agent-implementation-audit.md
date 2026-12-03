# IsleChain Agent 能力实现核查报告

本报告保留初次核查时的结论。后续实现和实际测试以 [开发方案 §10.0](agent-capability-plan.md#100-实施进度2026-12-02) 为准。

复核时已确认双段摘要及一次格式修复、四段记忆预算和按任务装配提示词均已接线。角色事实已收口到 `memory/facts.md`，迁移、手改召回和降级导出见 [记忆专项](memory-alignment-spec.md)。当前 `run_task` 提供 JSON 和 CSV 校验，`run_command` 尚未实现。角色 MCP 超过 20 个时已有按需加载。

以本机 Python 3.13 运行 Agent 测试，调度测试使用隔离环境的 Croniter。Agent 组合中 202 项通过，Telegram 派工回执的命令文案断言失败，1 项需原生 JSON 沙盒的用例跳过。历史 72% 是首次静态核查的结果。

> 核查对象：`H:\AI-Tools\islechain`（当前工作区，最后提交 `e18e3d9 feat: converge static UI onto shared kit and add agent runtime modules`）
> 对照基准：`docs/agent-capability-plan.md` v1.3 + `docs/memory-alignment-spec.md` v1.0
> 核查方式：逐文件读实现 + 测试文件比对。**未能执行测试**：当前 Python 3.13.18 与 `CLI/.venv-comfy` 均无 pytest，故所有"已实现"结论基于代码与测试用例内容，不代表测试通过。
> 日期：2026-12-02

---

## 0. 总体结论

**完成度约 72%（26/36 项）。** 三个最关键的硬约束全部落地，且实现质量高于文档要求；缺口集中在三处："提示词未分层"、"记忆事实源未收口"、"沙盒只做了选择域没做路径层"。

| 阶段 | 应交付 | 已实现 | 部分 | 未实现 | 完成度 |
|---|---|---|---|---|---|
| P0 解耦 | 5 | 3 | 2 | 0 | 80% |
| P1 压缩 | 4 | 2 | 2 | 0 | 75% |
| P2 记忆 | 9 | 4 | 1 | 4 | 50% |
| P3 工具与沙盒 | 7 | 4 | 1 | 2 | 64% |
| P4 扩展与主动 | 4 | 2 | 1 | 1 | 62% |
| A1–A4 地基 | 4 | 3 | 1 | 0 | 87% |
| B1–B3 建议项 | 3 | 1 | 1 | 1 | 50% |

**最值得肯定的三件事**（都做对了，且比文档更保守）：

1. `core/agent_runtime.py` 第 810 行真的走 `gateway.execute(...)`，带 `operation_id` 与 `recorder`；第 815 行 `pending: requested[call_index:]` 完整保留同批剩余调用。
2. 审批挂起前**先裁剪再判定**：第 824–832 行先 `compact_tool_history` + `remove_inline_history_images`，再比 512 KiB，超了才抛——文档里最担心踩的那条坑没踩。
3. 文件能力没有做"路径白名单 + 任意读写"，而是改成**用户选择域**：只能用本轮选中的文件，写入只允许新建报告文件。这比我的方案更安全，虽然形态不同。

---

## 1. P0 · 运行时解耦（80%）

| 项 | 状态 | 证据 |
|---|---|---|
| 抽出通用 runtime | ✅ | `core/agent_runtime.py`（964 行）`run_model(...)`；`core/canvas_agent.py` 缩为 24 行 shim |
| 工具分派改注册 + 执行走 Gateway | ✅ | `agent_runtime.py:810` `gateway.execute(name, arguments, effective_context, approve=…, operation_id=…, recorder=…)` |
| 记账走 RunRecorder | ✅ | `recorder=tool_recorder` 传入 gateway；`test_agent_integration.py::BuiltinRunRecordingTests` 覆盖 |
| 系统提示分层按需加载 | ⚠️ 部分 | 已从循环里拆出 `core/canvas_agent_prompt.py`，但仍是**单个函数 + 一段长字符串**，没有 `prompts/*.md`、没有 `task_tags` 选择注入、没有 safety 置底断言 |
| 事件双发（不动前端） | ✅ | `core/agent_event_bus.py`（`AgentEventBus` + `stream_events` SSE，含 keep-alive、`resync_required` 溢出重同步） |
| 回归基线 10 条金标准 | ❓ 未见 | 有 `test_agent_integration.py`（6 个测试类），但没找到"录制旧事件流逐条比对"的基线文件 |

---

## 2. P1 · 上下文压缩（75%）

| 项 | 状态 | 证据 |
|---|---|---|
| 三级压缩 | ⚠️ 两级 | `agent_runtime.py:539–559`：`model` 级（LLM 摘要工具历史，只试一次）→ `local` 级（`compact_tool_history` 截断）。**没有第三级"保前缀缓存"压缩**，也没看到 prompt cache 相关处理 |
| 三预算分离 | ⚠️ 部分 | `MAX_TOOL_CONTEXT_BYTES = 512000`（:33）+ 可配置 `context_limit`；**按字节而非 token**；模型窗口与请求体共用一个判定 |
| 挂起前先裁剪 | ✅ | `agent_runtime.py:822–832` |
| compact 事件可观测 | ✅ | `{'type':'compact','level':'model'/'local','before_bytes','after_bytes','summarized_rounds'}` |
| 40 调用 + 3 审批 + 1 中断 | ❓ 未见 | 没有对应测试；`test_agent_store.py`(784) 覆盖 run 状态机，但未覆盖长会话压缩链路 |

**评**：两级已能解决"撞 512 KiB 报错"，但缺"压缩后仍能保住缓存"这一层。若后续接入按 token 计费的 provider，建议补 token 计量，否则"预算"和"账单"是两套单位。

---

## 3. P2 · 记忆（50%，缺口最集中）

| 项 | 状态 | 证据 |
|---|---|---|
| today / daily / week / longterm 四层 | ✅ | `core/persona_memory_timeline.py`（327 行）：`RECENT_DAYS=6`、`DAY_LIMIT=60`、`TODAY_LIMIT=300`、`WEEK_LIMIT=1200`、`LONGTERM_LIMIT=400`、`DAY_BOUNDARY_HOUR=4` |
| week 零 LLM 装配 | ✅ | `_rotate_views` 里纯字符串拼接 `week.md` |
| daily 先于 today（顺序硬约束） | ✅ | 同一函数内先归档昨日 `today.md` → `daily/<昨日>.md`，再写新 `today.md`（`:99–110`） |
| 用户手改不被覆盖 | ✅ | `write_view` 用 `fingerprints` 比对，发现是手工修改就**保留并告警**（`:78–80`） |
| 原子事实 + FTS5 检索 | ✅ | `core/persona_memory_index.py`：`CREATE VIRTUAL TABLE facts_fts USING fts5(...)`，内容指纹变更才重建，`-bm25()` 排序；中文二元/三元切分（`:20–28`） |
| 双轨 + TTL | ✅ | `TRACKS=('profile','work')`、`SCOPES=('image','video','model3d','game','global')`、`WORK_KINDS=(...)`、`ttl_days` + `is_expired`，pinned 永不失效 |
| 两节格式契约 + 校验 + 一次修复 | ❌ | 全仓无 `重要事实` / `事情经过`，也没有结构校验与修复；摘要仍是"提炼成 JSON 句子"的老路径 |
| `facts.md` 唯一写入源 + 迁移 + 回滚 | ❌ | `memory.json` 仍是**唯一事实源**，`memory/*.md` 只是投影视图；没有 `facts.md`、没有迁移脚本、没有 rollback |
| 四段预算（1800 token） | ❌ | `PIN_BUDGET=8000` 是**常驻技能**的字符预算，与记忆无关；记忆注入仍是 `recall_persona_memory` 2400 字符 + `timeline_context` 400，没有 profile/work/pinned 分段 |
| PII 落盘前脱敏 | ⚠️ 部分 | `safe_memory_entries` 要求 `sanitize(text)==text`（需净化的条目直接丢弃），但没有 `api_key / sk- / Bearer` 模式黑名单 |

**这就是上一版评审第 4 条指出的问题，只治好了一半**：手改不会被覆盖（`write_view` 指纹保护做到了），但"谁是唯一事实源"没定——`memory.json` 与 `memory/*.md` 同时存在，编辑入口仍在 `memory.json` 的 API 上，视图文件的编辑事实上是"被保留但不生效"。这是现在最需要收口的一处。

---

## 4. P3 · 工具与沙盒（64%）

| 项 | 状态 | 证据 |
|---|---|---|
| 通用文件读写 | ⚠️ 形态不同 | `core/agent_files.py`：`workspace_list_files / read_file / glob_files / grep_files` 全部**只读且限本轮选中文件**；写只允许 `workspace_write_report` 新建一个 md；`workspace_move_files` 只移到固定分类子目录。**没有** `write_file/edit_file` 对既有文件的改写 |
| 路径守卫（四级 PathGuard） | ❌ | 无 `path_guard.py`。安全性由"选择域"承担：工具的参数 schema 用 `enum` 锁死本次可选文件名，越界直接 `{'error': '只能读取本次选定的文件'}` |
| 联网抓取/搜索 | ✅ | `core/agent_web.py`：`_public_address` 拒内网、`_pin_destination` 防 DNS 重绑定、`_PageText` 抽正文、`fetch_web_page`/`search_web` |
| 浏览器 | ✅ | `core/agent_browser.py`：`validate_browser_urls` + URL 白名单注入 `browser_tools(allowed_urls)` |
| `run_task` 模板化 | ✅（极窄） | `core/agent_tasks.py`：只支持 `validate_json` 一个任务，走 `agent-json-sandbox.exe`（AppContainer），缺失时降级 `python -I -S` 最小环境；`timeout=5~6s`、`RiskLevel.DANGEROUS` |
| `run_command` 默认关闭 | ✅ | 全仓无 `run_command` 工具，符合 ADR-6 |
| 系统隔离（受限令牌 / Job Object） | ❌ | 无。当前只有 JSON 沙箱 helper 这一处进程隔离 |
| 文档解析 | ✅ 超出预期 | `core/document_extract.py`（224 行）：PDF + docx/xlsx/pptx 的 OOXML 解析、zip 校验、`max_chars=16000` |

**评**：安全模型换了一条路——用"用户选中什么就只能碰什么"替代"路径白名单"，这条路更简单也更稳，但它有个代价：**Agent 不能自己发现文件**。用户必须先选文件，Agent 才能读。对"帮我整理这个文件夹"这类任务，现在仍然做不到。

---

## 5. P4 · 扩展面与主动行动（62%）

| 项 | 状态 | 证据 |
|---|---|---|
| 插件给 Agent 加工具 | ✅ | `core/agent_plugin_tools.py`：把 `host.text` / `host.pipeline` 节点包成 ToolGateway 工具，带 revision 变化检测 |
| 插件加页面 / 路由 / widget | ❌ | 无 `plugin_surface`，manifest 仍只贡献画布节点 |
| 心跳监听 + 兜底扫描 | ✅ | `core/agent_schedule.py:112–131` `watchdog` 监听 `jian.md`，`desk_scan_due = now + 300` 兜底（:169），事件走 `event_bus.publish('schedule',…)` |
| cron 表达式 | ✅ | `next_cron_run` + `croniter`，保留 `interval_minutes` 兼容（:59） |
| 工具目录延迟披露 | ❌ | 无 catalog/describe 两级加载。**但影响被削弱**：工具按选择域裁剪后，单轮工具数本来就是小集合，30 工具同场的前提不成立 |
| 助手页 + 协议统一 | ❓ | 未见 `static/app/agent.html`；前端改动主要在共享 kit |

---

## 6. 地基四项 A1–A4（87%）

| 项 | 状态 | 证据 |
|---|---|---|
| A1 事件总线 | ✅ | `AgentEventBus`：按账号作用域、`include_shared`、topic 过滤、`deque(maxlen=128)` 溢出返回 `resync_required`、SSE keep-alive |
| A2 产出物交付链 | ⚠️ 部分 | `unified_asset_storage.output_artifact_id(url, owner, output_root)` 给了稳定 ID，`party_engine.py:514` 与 `assets.py:629` 已接；但**没有会话级文件身份层**（无 stage/materialize/会话文件列表），跨会话复用仍靠路径 |
| A3 用量账本 | ✅ | `core/agent_usage.py`：`UsageBudget` / `UsageContext`（含 `record_async`）、`_cost(usage, provider)`、`usage_summary(root, owner, session, persona, tool)`；runtime 里 `check_usage_budget()` 已接在流式请求前（:566） |
| A4 工具模式 PLAN | ✅ | `ToolMode.PLAN` 已接线：`propose_workflow`、`set_todo`、只读模式下仍允许 PLAN（`agent_runtime.py:283/431/444`） |

---

## 7. 建议项与小件

| 项 | 状态 | 证据 |
|---|---|---|
| B1 子 Agent | ⚠️ 部分 | `core/delegated_sessions.py`：`DelegatedSession` 有 `MAX_TURNS=6`、`MAX_TEXT_CHARS=2000`、`_SESSION_BYTES=160K`、单会话执行锁、可续聊。**但没有以 `subagent` 工具形态暴露给主 Agent**，只服务画布角色委派 |
| B2 自主循环 / 闹钟 | ❌ | 全仓 `alarm/autoloop/loop_control` 仅 4 处提及，无实现 |
| B3 文档解析 | ✅ | 见 §4 |
| 读 `AGENTS.md`/`CLAUDE.md` 注入 | ✅ | `agent_files.workspace_format_notes`：把选中项目约定作为 user 消息注入，标注"仅参考写作与交付格式" |
| todo 工具 | ✅ | `agent_context.TODO_TOOL` + `set_todo` + `todo_result`，仅 EXECUTE/PLAN 可用 |
| 完成通知 | ❌ | `notify` 仅 1 处且属 CLI，无托盘/消息提示 |
| 斜杠命令 | ❌ | 全仓 0 处 |
| 会话 fork | ❌ | 只有 `archived`；无分支 |

---

## 8. 需要补的六个点（按优先级）

1. **记忆事实源收口**（P2 遗留）：定 `memory.json` 或 `facts.md` 其中之一为唯一可写源，另一个降为投影。现在两套并存，手改"保留但不生效"是隐患。0.5 周。
2. **摘要格式契约**：两节结构 + 四条校验 + 一次修复。这是记忆质量的下限保障，当前完全缺失。0.5 周。
3. **记忆分段预算**：pinned / profile / work / 时间层各自上限 + 超限可见提示。0.5 周。
4. **提示词分层**：`prompts/*.md` + `task_tags` 选择注入 + `safety` 置底断言。0.5 周。
5. **补三条关键测试**：40 调用 + 3 审批 + 1 中断；崩溃后 `unknown` 不重放；同批第二个工具等审批。0.5 周。
6. **`run_command` 缺口明示**：现在不是"默认关闭"，是"不存在"。文档与 UI 都应说明"目前不支持任意命令"，避免用户以为隔离没做好。0.25 周。

合计约 **2.5–2.75 人周**，可把完成度从 72% 拉到约 90%。

---

## 9. 暂不建议做的

- `plugin_surface`（页面/路由贡献）：在 `run_command` 与路径层都没落地前开放插件注入页面，攻击面收益比不划算。
- 工具目录延迟披露：选择域模型下工具数天然有限，做了收益低。
- 自主循环 + alarm：属于"长任务无人值守"，是独立能力，不该塞进本轮。
- 会话 fork、斜杠命令、完成通知：体验件，等底座收拾干净再做。
