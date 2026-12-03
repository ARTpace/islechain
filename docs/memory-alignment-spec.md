# 记忆子系统对齐规格（IsleChain × HanaAgent）

角色记忆已接通画像与工作双轨、中文 FTS5 检索、归档摘要、有序日切及日记和长期蒸馏。人设库「召回预览」与 Agent 共用四段装配，显示实际注入内容、预算和排除原因。角色事实统一保存在 `memory/facts.md`，人设库编辑、角色卡和自动提炼共用同一份条目。阶段状态见 [Agent 开发方案 §10.0](agent-capability-plan.md#100-实施进度2026-12-02)。

旧角色首次更新或由调度器整理时，迁移条目、ID 和元数据，再保留原始 `memory.json.legacy.bak`。可直接修改 `facts.md` 的引用块正文，也可另起一行写 `- 记忆内容`。保存后，人设库和下次召回读取最新文件。日稿、本周和长期 Markdown 属于派生视图，既有手改会保留，生效的修改请写入 `facts.md` 或人设库。降级前可用 `python -m core.persona_facts "角色目录/memory.json"` 导出当前事实，导出命令拒绝覆盖同名文件。

S1 已接入活跃对话与归档。启用自动记忆的角色会话每新增十个完整文字轮次，沿用归档队列把这十轮并入上一版双段摘要。升级前的历史轮次和分支复制的消息从新回复开始计数，选定本机文件助手的回复也排除在活跃摘要之外。归档将近 14 条文本消息并入通过来源校验的活跃摘要，每条最多 220 字。快照在角色目录的 `memory/summaries/` 按账号和会话哈希保存，删除原会话时清理。普通角色流式续聊在早期消息被裁剪后按消息 ID 和内容指纹复用本账号、本会话的活跃快照，删改来源即失效，已覆盖的消息退出旧上下文压缩。原有 JSON 事实提取独立写入角色记忆。每批双段摘要通常增加一次模型请求，格式有误时只提交一次脱敏草稿修复。相同批次最多处理三轮，重启后沿用计数，失败到上限保留上一版摘要。升级时处理仍排队的旧回执，已完成的历史归档在下次主动归档时按需生成。账号私有的日稿增量汇入仍待接入。

自动总结沿用角色调度器，每 30 分钟检查一次，按本机 04:00 切换逻辑日。每角色每逻辑日最多一次成功总结，最近 32 次成功材料的 SHA-256 保存在 `auto-memory.json`。历史数字时间戳仍可读取。模型超时、调用失败或返回无效 JSON 时保留原状态，下一次检查可重试。原材料沿用最近对话和定时任务结果的现有上限。

调度器启动及跨逻辑日时，时间线先将上一逻辑日的最终今日稿保存为 `daily/<日期>.md`，再刷新本周和长期视图，最后生成当前日期的 `today.md`。`memory/timeline-state.json` 记录日期、已完成的日稿和生成指纹，支持中断恢复。修改过的 Markdown 会保留并记录告警。现有记忆条目继续决定实际注入内容。

日记蒸馏读取已经归档且指纹一致的上一逻辑日日稿，按角色现有模型生成最多 240 字的独立日记，保存在 `daily-distilled/<日期>.md`。每轮后台检查最多发起一次日记蒸馏请求。同一日稿的成功指纹会跳过后续调用，人工编辑的输出会保留。蒸馏失败可在之后重试，时间线照常更新。

长期蒸馏处理已滚出最近六个逻辑日的归档，每轮后台检查最多发起一次请求，每次最多读取六份日记或原始日稿。成功输出最多 400 字，以本批最后一天为文件名保存到 `longterm-distilled/<日期>.md`。后续批次携带指纹一致的已有长期摘要，日期水位和源内容指纹记录在时间线状态中。源稿、已有长期视图和人工修订均保留。模型无结果时仍可查看 `longterm.md`，失败的批次可在后续检查重试。

角色召回和调试接口使用同一时间线。当摘要的输出指纹及对应日期的当前启用源条目均可验证时，装配优先使用蒸馏摘要并标记其对应的条目 ID。源条目删除、禁用、过期，原文已进入较高优先级段，角色关闭自动记忆，或者旧产物缺少可核对来源时，时间线从当前有效条目重建。召回过程只读取本地摘要。

启用自动记忆的角色会话可以从对话历史显式归档。归档完成后，后台按归档账号读取该会话，沿用每日总结的材料指纹和角色记忆写入路径。待处理记录只保存账号及会话标识。失败在既有调度器的下一次检查重试，恢复会话或关闭自动记忆后会跳过尚未处理的总结。

> 目的：把 IsleChain 的记忆从「一个扁平条目池」升级到「分层、可编辑、可检索、可回滚」的记忆流水线。
> 版本：v1.0　日期：2026-12-01　范围：仅记忆子系统，不含工具与沙盒
> 前置：`docs/agent-capability-plan.md` v1.1 的 P2 阶段拆解

---

## 0. 先给结论

**「完全对齐」可以做到，但不能照抄内容策略。** 机制必须全对齐（8 条硬指标），内容要拆成两轨。

HanaAgent 的记忆有一条非常明确的红线：**禁止记工作方式、工具偏好、文件名、命令、执行步骤**。因为它的目标是"像认识很久的老朋友"，记这些会让记忆变成协作手册。

但 IsleChain 是创作工具。用户想被记住的恰恰是"我常用 832×1216、某 LoRA 权重 0.8、这个角色禁止出现某种画风"。**如果照抄它的提示词，你的记忆会记住"用户在关注图像生成"，却记不住那组参数。**

所以本规格的设计是：**一套流水线，两条内容轨。**

| 轨 | 内容 | 预算 | 检索方式 | 生命周期 |
|---|---|---|---|---|
| A · 画像轨（profile） | 用户是谁、审美、喜好、禁忌、长期方向 | ≤450 token | 常驻注入 | 长期 |
| B · 工作轨（work） | 常用参数、风格组合、项目约定、工具禁忌 | ≤550 token | 按任务关键词 + scope 检索 | 带 TTL，最近使用优先 |

**对齐总工期：3.5–4 人周**（M1–M5）。巩固层（dream）可选，另计 1.5 人周。

---

## 1. 双方现状

### 1.1 HanaAgent 记忆全景

代码在 `lib/memory/`，23 个文件约 6000 行。

**存储分层（一个 Agent 一个目录）**

```
<agentDir>/
  memory/
    summaries/<sessionId>.json   session 滚动摘要（两节格式 + snapshot + cursor）
    today.md                     当天草稿（3-5 条，≤300 字，带粗时间锚点）
    daily/<YYYY-MM-DD>.md        已结束逻辑日（2-3 句，≤60 字）
    week.md                      最近 6 个已结束逻辑日纯文件装配（≤1200 字符，零 LLM）
    longterm.md                  滚出窗口的 daily fold 进来（≤400 字）
    facts.md                     可编辑事实（≤200 字，增量编译）
    facts.db                     SQLite + FTS5，原子事实 + 标签 + 时间
    memory.md                    装配产物（≤2000 token），注入用
    state.json                   各阶段水位线
  pinned.md                      用户钉住的条目（独立文件，永远注入）
```

**六段流水线**（`memory-ticker.ts`）

| 段 | 输入 | 输出 | 何时跑 |
|---|---|---|---|
| 1 滚动摘要 | 距 cursor 的对话增量 + 上一版摘要 + 身份人格 + 已有记忆 | summaries/*.json（两节格式） | 每 10 轮、session 结束 |
| 2 compileToday | 上一版草稿 + 时间线 delta | today.md | 每 10 轮、session 结束 |
| 3 compileDaily | **昨天最终版** today.md | daily/昨天.md | 每日一次（逻辑日切换） |
| 4 compileToday 重置 + 增量 | 今日 delta | today.md（新一天） | 紧随第 3 段 |
| 5 rollDailyWindow | 滚出 6 天窗口的 daily | fold 进 longterm.md，删源文件 | 紧随第 4 段 |
| 6 compileEditableFacts | 当前 facts.md + 新摘要的 facts 段 | facts.md | 紧随第 5 段 |
| 7 assemble | today + week + longterm + facts | memory.md（≤2000 token） | 紧随第 6 段 |
| 8 deep-memory | summary 与 snapshot 的 diff | facts.db 原子事实 + 标签 | 每日一次 |

**顺序是硬约束，不是习惯**：`compileDaily` 必须先于 `compileToday`。因为日期切换会重置 today.md，一旦先跑 compileToday，昨天的最终草稿就永久消失。这条在源码注释里写得很清楚，是从事故里学到的。

**格式契约**（`rolling-summary-format.ts`）

摘要必须只有两个三级标题，文本与顺序固定：

```
### 重要事实
- …
### 事情经过
- …
```

空段必须显式写 `- 无`。写入前校验四类结构破坏：缺 facts 标题、缺 timeline 标题、timeline 嵌套比 facts 深导致 facts 段收不了尾、facts 段空体。校验失败允许**一次**格式修复（只基于草稿重排，不重发对话），修不好就放弃——因为再试通常说明模型配置有更深的问题。

**量化参数（可以直接抄）**

| 项 | 值 | 出处 |
|---|---|---|
| 摘要触发 | 每 10 轮 + session 结束 | `TURNS_PER_SUMMARY = 10` |
| 摘要预算 | `min(400, max(40, 轮数×40))` 字符 | `_rollingSummaryBudget` |
| 摘要 token 上限 | 预算 × 1.5，夹在 150–750 | 同上 |
| facts 段占比 | 30%（timeline 70%） | `_callRollingLLM` |
| 逻辑日窗口 | 6 个已结束逻辑日 | `DAILY_WINDOW_RETENTION_DAYS` |
| 注入总量 | ≤2000 token | `assemble()` |
| 硬截断阈值 | 0.85 | `DEFAULT_HARD_TRUNCATE_THRESHOLD` |

**检索**（`fact-store.ts`）：SQLite FTS5，`unicode61` 分词，另存一列 `search_text` 灌入中文 2/3-gram，触发用 `content=facts` 的 FTS 表。**明确不用 embedding、向量、score、decay、hit_count**——v1 用过，v2 删了。

**注入位置**（`core/agent.ts`）：记忆块放在 system prompt 的**动态尾部**，在 cache 分界线之后。前面是平台、环境、用户档案、人格、行为指南这些静态前缀。理由写在注释里：前缀 cache 按严格前缀匹配，把会漂移的记忆放前面会白白打碎缓存。

**记忆使用规则**（三条，独立于内容）：

1. 只有用户提到相关内容，记忆才参与，且是无声的——影响角度和语气，不写在文字里。
2. 永远不要让用户感觉到"记忆"这个东西存在，禁止"我记得""你之前说过"，除非用户主动问。
3. 记忆可能过时，当前对话永远优先。

### 1.2 IsleChain 记忆现状

代码在 `routers/ability_packs.py`（约 200 行）+ `core/persona_runtime.py`。

**存储**：`ability-library/personas/<sha256(persona_id)>/memory.json`，一个扁平 dict。

```json
{
  "<uuid>": {
    "text": "用户偏好暗色调海报",
    "enabled": true,
    "pinned": false,
    "source": "role",
    "created_at": "2026-11-30T10:12:00"
  }
}
```

同一目录下还有 `desk.json` 和 `files/`（书桌），这是现成的多文件布局，扩展成本很低。

**写入**（`summarize_persona_memory`）：
- 材料 = 最近会话的末 14 条消息（各截 220 字）+ 该角色定时任务最近结果
- 提示词 `MEMORY_DIGEST_PROMPT`：提炼"以后会反复用到的事实"，输出 `[{"text": "..."}]`，每项 ≤120 字，最多 5 项
- 去重 `memory_is_duplicate`：归一化后字符串相等，或长句包含短句（短句 ≥6 字）
- 上限 `MEMORY_LIMIT = 80` 条

**触发**：手动 `POST /personas/{name}/memory/summarize`；自动 `auto_summarize_accounts` 每角色每日最多一次（`AUTO_MEMORY_INTERVAL = 86400`）。

**读取**（`recall_persona_memory`，这一版文档此前写漏了，实际已有）：
- `pinned` 且 `enabled` 的全部拼上
- 其余用 `search_skills(require_match=True)` 按任务关键词取前 3
- 总输出截 2400 字符

**维护**：`deduplicate_memory_file` 每日清理完全重复项。

### 1.3 逐项差异

| 维度 | HanaAgent | IsleChain | 差距 |
|---|---|---|---|
| 时间分层 | today / daily / week / longterm 四层 | 无，只有一条时间戳 | **核心差距** |
| 会话摘要 | 每 10 轮滚动，两节格式，光标增量 | 无 session 级摘要 | 核心差距 |
| 事实原子化 | 单条一事 + 2–5 标签 + 时间 | 整句文本，无标签 | 差距大 |
| 检索 | FTS5 全文 + 标签 + 时间 | 关键词打分取前 3 | 差距中 |
| 格式保证 | 契约 + 校验 + 一次修复 | 只取 JSON 数组，坏了就放弃 | 差距中 |
| 预算控制 | 分层限额，装配 ≤2000 token | 全局 2400 字符，无分层 | 差距大 |
| 固定记忆 | pinned.md 独立文件，永远注入 | `pinned` 字段，全量注入 | 接近 |
| 可编辑 | facts.md 用户可直接改 | 只有 API 改单条 | 差距中 |
| 回滚 | dream revision，可恢复历史版本 | 无 | 缺失 |
| 巩固 | 五阶段（原子化/去重/优化/组合/校验） | 只有字符串去重 | 差距大 |
| 触发时机 | 轮次 / session 结束 / 每日 | 手动 / 每日 | 差距中 |
| PII | `scrubPII` 落盘前脱敏 | 提示词里说"不写密钥"，无强制 | 缺失 |
| 用户画像 vs 工作细节 | 明确只记画像，禁工作细节 | 混在一起 | 策略冲突（见 §2） |

---

## 2. 必须先做的判断：内容分两轨

### 2.1 为什么不能照抄

HanaAgent 的记忆提示词里有大量"不要记"清单：执行步骤、文件名、工具、命令、检查顺序、协作偏好、工具偏好、格式要求、术语规则。它的判别标准写得很直白：

> 如果这条信息回答的是"用户是谁、喜欢什么、在意什么"，可以抽。
> 如果这条信息回答的是"和用户工作时该怎么做"，不要抽。

对"老朋友"产品这是对的。对创作工作台这是错的——用户第二次来，最想听到的是"还是上次那组参数吗"，而不是"你今天心情如何"。

### 2.2 双轨设计

**轨 A · 画像轨（profile）**

沿用 HanaAgent 的规则和"宁可漏不可错"标准。落 `facts.db` 的 `track='profile'`。

记：身份、审美、兴趣、喜欢或讨厌的风格、长期方向、称呼习惯、禁忌话题。
不记：工具、参数、文件名、命令、步骤。

**轨 B · 工作轨（work）**

IsleChain 独有。落 `facts.db` 的 `track='work'`，强制结构化字段：

```json
{
  "kind": "param | style | project | ban | workflow",
  "value": "832x1216, steps=28, cfg=5.5",
  "scope": "image | video | model3d | game | global",
  "ttl_days": 90,
  "last_used_at": "2026-11-30T21:00:00",
  "confidence": "explicit | inferred"
}
```

规则：

1. 只记**可复用**的东西。一次性的"这次把图放大两倍"不记。
2. `confidence=explicit` 来自用户明说（"以后都用这个尺寸"）；`inferred` 来自重复出现（同参数 ≥3 次）。
3. 必须有 `ttl_days`，默认 90 天；过期后不注入，但检索命中时以"可能已过时"提示。
4. `ban`（禁忌）类永不自动过期，与 pinned 同等待遇。
5. 每次被注入并实际影响生成，更新 `last_used_at`；30 天未被使用降权。

### 2.3 两轨的预算与冲突

- 总注入预算 1800 token（IsleChain 还要给技能留位置，比 HanaAgent 的 2000 略低）。
- pinned ≤400（最高优先级，先扣）
- profile ≤450
- work ≤550
- today / week / longterm 共享剩余 ≤400

冲突裁决：pinned > ban > profile > work > 时间层。任何一段超限都必须在注入文本尾部写明"另有 N 条因预算未注入"，不允许静默丢弃。

---

## 3. 目标目录与 schema

### 3.1 目录

在现有 persona 目录下扩展，不动既有文件位置：

```
ability-library/personas/<sha256>/
  memory.json                     ← 保留为 legacy 导入源（迁移后只读）
  desk.json                       ← 不动
  files/                          ← 不动
  memory/                         ← 新增
    summaries/<conversationId>.json
    today.md
    daily/YYYY-MM-DD.md
    week.md
    longterm.md
    facts.md
    pinned.md
    facts.db
    memory.md
    state.json
```

`memory.md` 是装配产物，任何时刻都可以由其他文件重建，禁止手改（写入时校验 `generated_at` 指纹）。

### 3.2 facts.db

用 Python 标准库 `sqlite3`。**已验证本机可用**：SQLite 3.53.1 / Python 3.13.18，FTS5 建表成功，零新增依赖。

```sql
CREATE TABLE facts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  track       TEXT NOT NULL,              -- profile | work
  fact        TEXT NOT NULL,
  value_json  TEXT,                       -- work 轨结构化字段
  tags        TEXT NOT NULL DEFAULT '[]',
  scope       TEXT,
  kind        TEXT,
  time        TEXT,
  ttl_days    INTEGER,
  last_used_at TEXT,
  confidence  TEXT,
  session_id  TEXT,
  source      TEXT,                        -- legacy | summary | manual | dream
  created_at  TEXT NOT NULL
);

CREATE INDEX idx_facts_track ON facts(track);
CREATE INDEX idx_facts_time  ON facts(time);
CREATE INDEX idx_facts_scope ON facts(scope);

CREATE VIRTUAL TABLE facts_fts USING fts5(
  fact, search_text, content=facts, content_rowid=id,
  tokenize='unicode61'
);
```

`search_text` 由写入方灌入：原文 + 中文 2-gram/3-gram（照 HanaAgent 的 `cjkNgrams`，2 和 3 两种切法）。中文没有词边界，这一列是检索质量的关键。

### 3.3 state.json

```json
{
  "schema_version": 1,
  "migration": { "legacy_memory_json": 1, "done_at": "2026-12-01T10:00:00" },
  "logical_day": "2026-12-01",
  "today_cursor": { "conversation_id": "…", "through_message_id": "…", "hash": "…" },
  "daily_compiled": { "2026-11-30": "<content hash>" },
  "facts_fingerprint": "<facts.md 内容 hash>",
  "last_summary_at": { "<conversationId>": 1730000000 }
}
```

所有水位线基于**内容 hash**，不基于外部文件时间戳——这是"用户手改不被覆盖"的技术基础。

---

## 4. 流水线与触发矩阵

### 4.1 六段流水线

| 段 | 函数 | 输入 | 输出 | 是否调 LLM |
|---|---|---|---|---|
| S1 滚动摘要 | `summarize_session()` | 增量对话 + 上版摘要 + 角色人设 | `summaries/<id>.json` | 是 |
| S2 今日草稿 | `compile_today()` | 上版草稿 + 摘要 delta | `today.md` | 是 |
| S3 日记蒸馏 | `compile_daily()` | **昨天最终版** today.md | `daily/<昨天>.md` | 是 |
| S4 窗口滚动 | `roll_daily_window()` | 滚出 6 天窗口的 daily | fold 进 `longterm.md` | 是 |
| S5 事实编译 | `compile_facts()` | facts.md + 摘要的 facts 段 | `facts.md` + facts.db 增量 | 是 |
| S6 装配 | `assemble()` | today + week + longterm + facts + pinned | `memory.md` | **否（纯文件）** |

加上两个旁路：`extract_atoms()`（摘要 → 原子事实入 facts.db）与可选的 `dream()`（巩固）。

### 4.2 触发矩阵

| 触发 | 执行 | 顺序约束 |
|---|---|---|
| 每 10 轮对话 | S1 → S2 → S6 | 顺序固定 |
| 会话结束 | S1（final）→ S2 → S6 | 顺序固定 |
| 逻辑日切换 | **S3 → S5 → S4 → S6**，然后 S2 重置今天 | **S3 必须先于 S2**，否则昨天的草稿被清空 |
| 手动「整理记忆」 | S1 → S2 → S5 → S6 | 幂等 |
| 手动「巩固」 | dream() | 需先 S6 成功 |

现有 `core/agent_schedule.py` 的 5 秒 tick 可以直接复用：它本来就在跑 `auto_summarize_accounts` 与每日 `deduplicate_memory_file`，把新流水线挂进去，不要另起一个调度器。

### 4.3 失败处理

- 任何一段失败**不阻塞后续**，只写 `state.json` 的失败计数与下次重试时间。
- 同一 session 连续 3 次摘要失败则标记 `summary_failed`，跳过直到会话有新消息。
- LLM 返回结构不合法 → 触发一次格式修复 → 仍失败则本次放弃（不写半成品）。
- 每日链一旦 S3 成功而 S5 失败，第二天重跑时 S3 必须幂等（用 `daily_compiled[date]` 的 hash 判断），不能重复蒸馏。

---

## 5. 提示词契约

### 5.1 摘要格式（照抄结构，重写内容）

```
### 重要事实
- 用户偏好暗色、低饱和、大留白的海报风格
- 用户不接受生成图里出现文字水印
### 事情经过
- 2026-12-01 14:20 用户在调试某角色的三视图一致性问题
```

校验四条（缺任一即不通过）：
1. 存在事实段标题
2. 存在时间线段标题
3. 时间线标题不得比事实标题层级更深且在其后
4. 事实段正文非空（空时写 `- 无`）

失败后一次修复：只把草稿重排进结构，不增删事实，不解释。

### 5.2 各层字数约束

| 层 | 约束 |
|---|---|
| 摘要 | 轮数 × 40 字，夹在 40–400；facts 段占 30% |
| today.md | 3–5 条，每条 1–2 句，总 ≤300 字，必须带粗时间锚点 |
| daily/*.md | 2–3 句，≤60 字 |
| longterm.md | ≤400 字，必须是重写而非追加 |
| facts.md | ≤200 字 |
| week.md | ≤1200 字符 |

### 5.3 内容规则（两轨分开写）

**画像轨提示词要点**（可直接借 HanaAgent 的判别句）

- 可以抽：回答"用户是谁 / 喜欢什么 / 在意什么 / 最近关注哪个大主题"
- 不要抽：回答"和用户工作时该怎么做"、具体子问题、具体方案、文件名、命令、测试步骤
- 拿不准一律不抽，宁可漏不可错

**工作轨提示词要点**（IsleChain 自建）

- 只抽"下次还能直接用"的东西：参数组合、风格/画师倾向、项目约定、明确禁令
- 每条必须能填进 `kind / value / scope / ttl_days`，填不进的不抽
- 一次性指令、本次临时调整、闲聊不抽
- 用户明说的记 `explicit`，重复三次以上出现的记 `inferred`

### 5.4 注入时的话术规则

HanaAgent 用"永远不要让用户感觉到记忆存在"。IsleChain 建议改成**有条件可见**：

- 生成类任务：可以直接说"按你常用的 832×1216、28 步"，这反而增强体验
- 对话类任务：保持无声，不要主动翻旧账
- 任何情况下：当前对话优先于记忆；记忆过时不要拿来纠正用户

---

## 6. 检索

`recall(query, scope, track, limit)` 的算法：

1. **pinned 与 ban 无条件全取**（不参与打分）
2. FTS5 `MATCH` 取候选：`search_text` 命中，BM25 排序
3. 时间衰减：`score × exp(-days_since_last_used / 90)`
4. scope 加权：命中当前工具的 scope（image / video / model3d / game）× 1.5
5. TTL 过滤：`now > created_at + ttl_days` 的条目降权 ×0.4，并在注入文本里标注"（可能已过时）"
6. `confidence=explicit` × 1.3
7. 取 top-N 后按轨预算截断

不引入向量检索。HanaAgent 在 v2 主动删掉了 embedding 与向量库，理由是维护成本与召回质量不成正比；IsleChain 规模更小，更没理由上。

---

## 7. 注入与预算

### 7.1 注入位置

IsleChain 现在把 persona 的 sections 拼进 system。新规则：

```
[静态前缀]
  身份 / 人格 / 岗位规则 / 工作规范 / 交付验收 / 长期技能常驻内容
  ← cache 分界线 →
[动态尾部]
  置顶记忆 pinned
  画像记忆 profile
  工作记忆 work（按本轮任务检索）
  近期记忆 today / week / longterm
  会话开始时间
```

记忆一律放在末尾，理由同 HanaAgent：前缀 cache 按严格前缀匹配，动态内容放前面会打碎缓存。`persona_runtime.build_context` 现在把人物、习惯、技能混在一起输出，需要新增一个 `stable` / `dynamic` 分区标记，避免前端或后端拼接时又把动态内容插到前面。

### 7.2 预算分配与降级

| 段 | 上限 | 超限行为 |
|---|---|---|
| pinned | 400 token | 保留最近 N 条，尾部写"另有 X 条未注入" |
| profile | 450 token | 按时间倒序截断到条目边界 |
| work | 550 token | 先砍 TTL 过期的，再砍 inferred，再按 last_used_at |
| today/week/longterm | 400 token | 先砍 longterm，再砍 week |

任何截断都要写提示，不能静默。这一点在 v1.1 已被评审指出，本规格把它变成统一规则而不是单点修复。

### 7.3 PII 与凭据

照 HanaAgent 的做法在**落盘前**脱敏，而不是只在提示词里要求：

- 命中 `api_key|token|secret|password|sk-[A-Za-z0-9]{20,}|Bearer ` 等模式的行整条丢弃
- 命中本地绝对路径的，替换为 `<path>`
- 脱敏发生在写入 `facts.db` 与 markdown 之前，读时不再处理

---

## 8. 迁移方案

1. 首次编辑或调度器整理时，读取角色目录中的旧 `memory.json`，保留条目编号、正文和元数据。
2. 以原子写入发布 `memory/facts.md`，再将旧文件保留为 `memory.json.legacy.bak`。之后读取以 Markdown 为准。FTS5 索引按内容重建。
3. 降级前运行 `python -m core.persona_facts "角色目录/memory.json"`，把当前 Markdown 序列化为旧版 JSON。原始备份和 Markdown 均保留。

---

## 9. 接口与可观测

| 接口 | 说明 |
|---|---|
| `GET /api/packs/personas/{name}/memory` | 读取当前事实条目 |
| `GET /api/packs/personas/{name}/memory/search?q=&scope=` | 按关键词和范围检索事实 |
| `GET /api/packs/personas/{name}/memory/debug` | 预览实际召回、四段预算及排除原因 |
| `PUT /api/packs/personas/{name}/memory/{entry_id}` | 保存正文、启用状态和固定状态 |
| `DELETE /api/packs/personas/{name}/memory/{entry_id}` | 删除事实条目 |
| `POST /api/personas/{name}/memory/summarize` | 保留现有语义，改为触发 S1→S2→S5→S6 |
| `GET /api/personas/{name}/memory/debug` | 装配结果全文 + 每段 token + 因预算丢弃的条目清单 |

已接入 `GET /api/packs/personas/{name}/memory/debug?q=&scope=`。返回注入正文、四段预算与估算量，以及每个条目的注入或省略原因。估算沿用画布的每两个 UTF-8 字节计一个 token 的保守口径。调试请求使用临时索引，敏感或无效条目只返回 ID 和省略原因。

---

## 10. 测试清单

存储与迁移

1. `test_memory_migrate.py::test_legacy_entries_preserved` —— 条目数、pinned 数守恒
2. `test_memory_migrate.py::test_migrate_idempotent` —— 跑两次结果相同，`memory.json` 不被二次改名
3. `test_memory_migrate.py::test_rollback_restores_memory_json` —— 回滚后原文件结构与内容一致

流水线与顺序

4. `test_memory_pipeline.py::test_daily_before_today_on_day_switch` —— 日期切换时 S3 先于 S2，昨天草稿不丢
5. `test_memory_pipeline.py::test_order_violation_is_detected` —— 人为调换顺序时测试失败（防止回归）
6. `test_memory_pipeline.py::test_daily_window_rolls_to_longterm` —— 第 7 天，最早一天进 longterm 且源文件删除
7. `test_memory_pipeline.py::test_week_assembly_has_no_llm_call` —— week 装配期间 LLM 调用数 = 0
8. `test_memory_pipeline.py::test_watermark_prevents_recompile` —— 同内容二次触发不产生第二次 LLM 调用
9. `test_memory_pipeline.py::test_segment_failure_does_not_block_rest` —— S5 失败后 S6 仍执行

格式契约

10. `test_memory_format.py::test_missing_fact_heading_rejected`
11. `test_memory_format.py::test_nested_timeline_rejected` —— timeline 层级比 facts 深时识别为结构破坏
12. `test_memory_format.py::test_repair_once_then_give_up` —— 修复只允许一次，二次失败不写入

双轨与检索

13. `test_memory_tracks.py::test_work_fact_requires_structured_fields` —— 缺 kind/scope 的工作事实拒收
14. `test_memory_tracks.py::test_ban_never_expires` —— ban 类超过 TTL 仍注入
15. `test_memory_search.py::test_cjk_bigram_hit` —— "三视图" 能被 "三视图一致性" 命中
16. `test_memory_search.py::test_ttl_downgrades_not_drops` —— 过期条目降权而非消失，且带"可能已过时"
17. `test_memory_search.py::test_scope_boost` —— image 范围内 work 条目加权生效

预算与注入

18. `test_memory_budget.py::test_pinned_over_budget_degrades_visibly`
19. `test_memory_budget.py::test_total_never_exceeds_1800` —— 构造极端条目集，断言总量
20. `test_memory_inject.py::test_memory_after_cache_boundary` —— 记忆段位置在静态前缀之后
21. `test_memory_pii.py::test_api_key_line_dropped_before_write` —— 含密钥的条目整条不落盘

可编辑性

22. `test_memory_facts.py::test_user_edit_survives_recompile` —— 手改 facts.md 后重编译仍在，legacy 不回灌

---

## 11. 里程碑与工期

| 里程碑 | 内容 | 人周 | 出口条件 |
|---|---|---|---|
| M1 | 目录、schema、facts.db（FTS5）、迁移与回滚、只读接口 | 0.75 | 迁移四测通过，旧数据零丢失 |
| M2 | S1–S6 流水线 + 触发矩阵 + 失败处理 | 1.25 | 跨 7 天模拟跑通，顺序约束可验证 |
| M3 | 双轨事实化 + 标签 + 检索打分 | 1.0 | 检索 6 测通过，work 轨结构化校验生效 |
| M4 | 注入分区 + 四段预算 + 降级提示 + PII 脱敏 | 0.5 | 预算三测通过，注入位置可断言 |
| M5 | 编辑/重建/调试接口 + 观测面板 | 0.5 | debug 接口能解释"为什么这条没注入" |
| — | 合计 | **3.5–4.0** | 见 §12 |
| 可选 | dream 巩固（简化为三阶段：原子化→去重→校验，带 revision 回滚） | 1.5 | 可恢复上一版记忆 |

**与主方案的关系**：`agent-capability-plan.md` 里记忆原估 2–3 人周，本规格细化后为 3.5–4 人周，原因是补了双轨拆分、格式契约与迁移回滚三项。主方案的 P2 工期需同步上调 1 人周，总工期变为 13.5–18 人周。

---

## 12. 「完全对齐」判定表

以下 10 条全部满足，才可称"完全对齐"。每条都对应上面的实现与测试，不接受"差不多"。

- [ ] 一个角色同时具备 today / daily / week / longterm 四层时间记忆，且 week 为零 LLM 装配
- [ ] 会话每 10 轮产出两节格式摘要，结构不合法时被拦截并最多修复一次
- [ ] 日期切换链路顺序为 S3→S5→S4→S6→S2，昨天草稿不丢（有测试防回归）
- [ ] 事实以原子条目存入 FTS5，支持中文二元/三元切分检索，不依赖向量库
- [ ] 内容分画像轨与工作轨，工作轨强制结构化字段与 TTL
- [ ] 注入总量 ≤1800 token，四段各有独立预算，任何截断都有可见提示
- [ ] 记忆段位于静态前缀之后（cache 分界线之后）
- [x] `facts.md` 是唯一可写事实源，用户手改后供检索及召回读取
- [x] 支持旧 `memory.json` 迁移及当前记忆的降级导出，保留原始备份
- [ ] `debug` 接口能列出本轮注入的每一条、每段 token 数、以及因预算被丢弃的条目

---

## 13. 不做

- 不做向量检索 / embedding（HanaAgent v2 已删，规模越小越不需要）
- 不做 5 语言记忆提示词（只做中文）
- 不把 `memory.json` 立即删掉（保留备份，至少两个版本周期）
- 不把记忆迁进主数据库（继续文件 + 单库 facts.db，目录拷贝即迁移）
- 不在第一版做 dream 的五阶段全量实现（先三阶段，验证收益再扩）
