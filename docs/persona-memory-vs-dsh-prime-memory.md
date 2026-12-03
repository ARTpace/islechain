# 角色记忆对标：islechain vs dsh-prime-memory

> 状态：评估 + 改造路线。本文只讨论「角色记忆」这一条链路，不涉及 Agent 侧记忆。
> 对标对象：[drscrewdriver/dsh-prime-memory](https://github.com/drscrewdriver/dsh-prime-memory)（MIT，TypeScript，DSH 插件，49★ / 8 fork，2026-12-02 仍有提交）
> 本文所有 islechain 结论均带文件与行号，可直接核对。

---

## 0. 一句话结论

dsh-prime-memory 在**分层深度、检索手段、时效语义、决策可追溯**四处比 islechain 深；islechain 在**真源可控性、注入预算纪律、写入侧引导、蒸馏一致性校验**四处反而更成熟。

差距不在"谁写得更好"，而在**两者服务的场景不同**：

- dsh 服务的是「通用 agent 的长期记忆」，要回答"三个月前那句话我为什么忘了"，所以要 L0 全量留档、要凭证、要冲突裁决队列。
- islechain 服务的是「角色扮演 + 工作约定」，要回答"这个角色记住了主人什么偏好"，所以要人可读可手改的单文件、要固定预算、要角色自己会改口。

因此不建议整体对标，**只补三处真缺口**：冲突不静默合并、混合检索、决策凭证。其余保持现状，理由见 §7。

---

## 1. 双方的真实边界

### 1.1 islechain 角色记忆

| 模块 | 文件 | 职责 |
|---|---|---|
| 存储 | `core/persona_facts.py` (148 行) | `memory/facts.md` 唯一真源，Markdown 引用块 + JSON 注释元数据；兼容旧 `memory.json` |
| 检索 | `core/persona_memory_index.py` (126 行) | FTS5 投影 `memory/facts.db`，BM25 打分 + 陈旧度衰减 |
| 时间线 | `core/persona_memory_timeline.py` (365 行) | 按逻辑日分组的原句视图 + 日蒸馏 / 长期蒸馏 + 指纹校验 |
| 整理 | `core/persona_memory_dream.py` (528 行) | LLM 驱动的合并 / 遗忘，plan→verify→relax→revision 回滚 |
| 组装 | `routers/ability_packs.py:1463` `assemble_persona_memory` | 五段预算注入 + 逐条 reason |
| 写入 | `routers/ability_packs.py:2262` `add_role_memory` | 角色自记、去重、替换、淘汰 |

条目模型（`persona_memory_index.py:13-15, 40-56`）：

```
track: profile | work
work 附加: kind(param|style|project|ban|workflow) + value(≤240) + scope(image|video|model3d|game|global)
           + ttl_days(默认 90，ban 免) + confidence(explicit|inferred)
通用: pinned / enabled / source(user|role) / created_at / updated_at / superseded_by
```

元数据有强 schema 校验：`memory_metadata()` 任何字段不合规即返回 `None`，该条降级为普通记忆，不参与 work 打分。这是很好的防御，dsh 没有等价物。

### 1.2 dsh-prime-memory

- 分层：L0 原始对话 → L1 原子记忆 → L2 场景块 → L3 画像，逐层 LLM 蒸馏
- 双写：JSONL 只增事实源 + `memory.db` SQLite 主检索库
- 检索：keyword / embedding / hybrid 三态，hybrid 用 RRF（k=60）
- 时效：四轴（退场方式 / 有效性六态 / 客观持续性 / 现实有效期）+ 三扇灰度门
- 可追溯：`memory_receipts` 记录每次 L1 去重决策的候选池输入摘要 + 结论
- 冲突：`conflictFreeze` 把矛盾对停放到 `pending/` 等人工裁决（winner / loser / both）
- 成本：按 provider/model 记 token 成本，分层路由 + 回退链
- 工具面：3 基础 + 12 扩展（含 `memory_update` / `memory_reproject` / `memory_migrate_relation`）

---

## 2. 逐项对照

| 维度 | islechain | dsh-prime-memory | 判定 |
|---|---|---|---|
| 真源形态 | 单文件 `facts.md`，人能改、git 可 diff | JSONL + SQLite 双写，对用户黑箱 | islechain 优 |
| 原始对话留档 | 无 L0 常驻；原句按逻辑日进 `daily/` 归档 | L0 全量捕获 | dsh 优（场景不同） |
| 条目 schema | 强校验 + 脏数据自动降级 | 宽松 | islechain 优 |
| 关键词检索 | FTS5 + BM25 + 自造 CJK 二/三元组 | FTS/BM25 | 持平 |
| 语义检索 | 无 | 三态 embedding，本地 ONNX / 远程 OpenAI 兼容 | **dsh 明显优** |
| 混合排序 | 无（单一 BM25） | RRF k=60 | **dsh 优** |
| 陈旧度衰减 | `bm25 / (1 + age/90)` | `score × max(0.5, 0.5^(age/30))` | 各有取向，见 §2.1 |
| 失效判定 | `ttl_days` + `pinned` 免过期，一个 `expired` 布尔 | 六态派生 + `as_of` 时间点查询 + 取代链反查 | **dsh 明显优** |
| 注入预算 | 五段硬配额（300/400/450/550/400） | 单池 2000 字符 + top5 | **islechain 优** |
| 溢出告知 | 显式写"另有 N 条因预算未注入" | 无 | islechain 优 |
| 逐条 reason | included / expired / disabled / sensitive / budget / duplicate / not_matched | 无（靠凭证事后查） | islechain 优 |
| 写入去重 | 逐字拒写 + 相似度 0.62 就地改写 + 换值作废 + 返回 top3 候选让模型补 `replaces` | LLM 去重 + 候选池 5 | **islechain 优** |
| 冲突处理 | dream 里 LLM 自行 merge，只有理由白名单校验 | `conflictFreeze` 停放 + 三态裁决 | **dsh 明显优** |
| 合并可逆性 | 整份 revision 回滚（`MAX_REVISIONS=20`），单条不可逆 | 凭证 + 软删 + 恢复端点 | dsh 优 |
| 蒸馏一致性 | 源日 hash + 输出 hash 双校验，不符就不用蒸馏稿 | 无等价物（只能全量 rebuild） | **islechain 优** |
| 成本计量 | 多渠道路由，失败换道 | 按模型累计成本 + 看板 | dsh 优（islechain 暂不需要） |
| 配置面 | 常量写死（`MEMORY_LIMIT=80` 等） | 15 组、数百字段 | islechain 优（纪律） |

### 2.1 衰减曲线不是"谁更好"

- islechain：`1/(1+age/90)`，90 天掉到 0.5，之后继续平缓下降，无地板。
- dsh：`0.5^(age/30)` 带 `max(0.5, ...)` 地板，30 天掉到 0.5 后不再降。

dsh 更快地压低旧记忆，但有地板保证"老记忆永不完全消失"。islechain 慢衰减、无地板，长尾会持续占分。角色场景下 90 天半衰期合理（工作参数本来就该慢慢退场），不建议改。

---

## 3. 三个结构性差距（改造目标）

### 差距 A：冲突被静默合并

证据：

- `persona_memory_dream.py:19` `RELATIONS = ('distinct', 'same_meaning', 'subsumes')`，没有 conflict。
- `persona_memory_dream.py:43-44` PROMPT 把「用户叫宇良」/「用户现用名：煜亮」当作 `same_meaning` 的教学示例，直接合并成一条。
- `apply_plan:343-382` 合并是**物理删除**：`entries.pop(key, None)`，文件里只留一条。单条不可逆，只能整份 revision 回滚。
- `is_protected:112` 只保护 `pinned` 和 `PROTECTED_KINDS`，普通 `source: user` 的手写记忆照样可被合并或遗忘。

换名场景暴露了真实问题：主人改名是**新值覆盖旧值**，正确语义是旧条目标 `superseded_by` 后软停用，而不是两条措辞合并成一句。当前做法会把"曾经叫宇良"这段历史彻底抹掉，且模型合并时可能写出两边都不像的折中句子。

更危险的是互相排斥的偏好（"输出必须是 16:9" vs "输出必须是 1:1"）：模型可能判 same_meaning 直接合成"输出比例 16:9 或 1:1"，等于把两条真事实变成一条假事实，而且没有任何记录说明它这么判过。

### 差距 B：纯字面检索

证据：`persona_memory_index.py:81-127` 全程 BM25，无向量。中文靠 `_search_tokens` 的 CJK 二/三元组硬补（`index.py:20-28`）。

后果：主人说"上次那个竖版的海报"，记忆里存的是"出图参数：832x1216，steps 30，竖构图"，字面无交集，`search_memory` 返回空。

现有补丁：`ability_packs.py:1553-1573`，work 段为空时硬塞最多 3 条 `confidence == explicit` 的记忆。这是**保底而非召回**：塞进来的 3 条可能和当前任务无关，还占掉 550 token 的配额。

值得注意的是依赖已经齐了：`requirements.txt:11` 有 numpy，`:13` 有 `onnxruntime>=1.20`，`core/cutout_onnx.py` 已是成熟的 ONNX CPU 推理范式（session 单例、模型懒加载、异常降级），可以直接复用其骨架。

### 差距 C：决策不可追溯

现状能回答"这条为什么没注入"（`assemble_persona_memory` 的 `reasons`），但回答不了"三个月前那次整理为什么把它合掉了"。

`save_revision:385-399` 存了 `before`（全量清单）+ `plan` + `report`，其实已经很接近 dsh 的 receipts。缺三样：

1. 模型原始输出（出错时无法复盘 prompt 问题）
2. 每条决策当时的相似度分数（`plan` 里只有结论没有依据）
3. 读取入口（`read_revision` 存在，但没有前端页面/端点暴露）

---

## 4. 四处优于 dsh 的设计（改造时不要弄丢）

1. **五段预算制**（`ability_packs.py:1454`）：全局规则 300 token 独占，永不被相关性挤掉。dsh 单池 2000 字符没有这个保证。
2. **写入侧引导闭环**（`add_role_memory:2333-2358`）：相似度 ≥0.3 的候选回给模型，附 hint 让它把 id 填进 `replaces` 重写。这比事后审计更省事，从源头阻止事实分裂。
3. **蒸馏指纹校验**（`persona_memory_timeline.py:149-161`）：`_fingerprint('\n'.join(groups[day]))` 与 `output_hash` 双校验。源变了旧摘要自动失效，不需要全量重建。
4. **外部编辑检测**（`persona_facts.py:118-124`）：读前存字节、写前比字节，用户手改文件不会被静默覆盖，抛"角色记忆已更新，请重试"。

---

## 5. 改造方案

分三期。P0 是安全网（当前有数据风险），P1 是召回（体感最明显），P2 是复盘能力。P3 不做，仅记录。

### P0 冲突不静默合并

**改动面**

| 文件 | 位置 | 改动 |
|---|---|---|
| `core/persona_memory_dream.py` | `:19` | `RELATIONS` 加 `'conflict'` |
| 同上 | `:39-` `DREAM_PROMPT` | 新增第 5 条规则：互相矛盾（同一事实不同值、互斥偏好）判 conflict，必须给 `axis`；删掉「宇良/煜亮」这个错误示例 |
| 同上 | `:181-260` `parse_plan` | conflict 组校验：`len(ids) >= 2` 且 `axis` 非空且 ≤24 字，否则降级为 distinct |
| 同上 | `:343-382` `apply_plan` | 跳过 conflict 组，不改不删 |
| 同上 | `:429-` `dream_memory` | apply 后写冲突；report 加 `conflicts: n` |
| `core/persona_memory_conflicts.py`（新建） | — | 冲突队列读写：`list_conflicts` / `add_conflicts` / `resolve_conflict` |
| `routers/ability_packs.py` | `:2082` 附近 | 新增 `GET /personas/{name}/memory/conflicts`、`POST .../conflicts/{id}/resolve` |

**数据结构**（独立文件，不写进 `facts.md`，避免用户手改破坏状态）

`<角色目录>/memory/pending/conflicts.json`

```json
{
  "c-20261203-01": {
    "id": "c-20261203-01",
    "axis": "输出比例",
    "ids": ["role-a1b2c3d4", "4f1e..."],
    "texts": {"role-a1b2c3d4": "出图必须 16:9", "4f1e...": "出图必须 1:1"},
    "at": "2026-12-03T14:02:11",
    "state": "open",
    "resolution": null
  }
}
```

**裁决语义**（`resolve_conflict(path, conflict_id, verdict)`）

- `winner: <id>`：胜方保留；败方 `enabled=false` + `superseded_by=胜方`（软停用，可恢复）。走现有 `forget_role_memory` 的停用路径，不物理删。
- `both`：两条都留，各加 `distinct_axis` 标注同一 axis，检索时同 axis 最多各命中一条，避免注入自相矛盾。
- `close`：只关掉队列项，记忆不动（判错了的逃生口）。

**边界**

- 冲突条目不计入 `MEMORY_LIMIT=80` 的淘汰候选（否则无人裁决时会被悄悄淘汰）。
- `dream_memory` 在存在 open 冲突时，`report['changed']` 要能反映"有冲突待裁决"，让 `record_memory_health` 暴露到页面。
- `conflictFreeze` 式的自动超时降级不做。角色记忆是主人自己的，宁可挂着也不猜。

**验收**

构造 `"出图必须 16:9"` + `"出图必须 1:1"` 两条，跑 `dream_memory`，断言：

1. `facts.md` 两条都还在，正文未被改写
2. `pending/conflicts.json` 有 1 条，`axis` 非空
3. 调 resolve `winner` 后，败方 `enabled=false` 且 `superseded_by` 指向胜方
4. `assemble_persona_memory` 注入结果里不出现两句矛盾的输出比例

### P1 混合检索

**设计原则**：默认关闭，关闭时行为与现在逐字节一致。开启失败必须静默退回纯 BM25，绝不阻塞写入或注入。

**改动面**

| 文件 | 改动 |
|---|---|
| `core/persona_memory_index.py` | 新增向量表 + `_cosine` + 融合排序；`search_memory` 增加 `hybrid` 分支 |
| `core/persona_memory_embed.py`（新建，约 180 行） | 嵌入源三态：`off` / `local`(ONNX) / `remote`(OpenAI 兼容 `/embeddings`)；批量嵌入 + 缓存 |
| `routers/ability_packs.py:2262` | `add_role_memory` 写入成功后异步补嵌（失败忽略） |
| `persona_memory_dream.py:343` | `apply_plan` 后按需重嵌被改写的条目 |
| `routers/ability_packs.py` | 新增 `POST /memory/embedding/rebuild`（全量重嵌，带进度） |

**表结构**（加在同一个 `facts.db`，不新建文件）

```sql
CREATE TABLE IF NOT EXISTS vec (
  entry_id TEXT PRIMARY KEY,
  model    TEXT NOT NULL,
  dim      INTEGER NOT NULL,
  text_hash TEXT NOT NULL,
  vec      BLOB NOT NULL
);
```

`text_hash` 用 `sha256(text + '|' + value)`，变化即重嵌。模型或 dim 变化时整表重建，与现有 `fingerprint` 重建 `facts_fts` 的逻辑同构（`index.py:101-105`）。

**本地模型**

`bge-small-zh-v1.5` quantized（约 24MB，512 维）。加载范式直接抄 `core/cutout_onnx.py`：module 级单例 + 首用懒加载 + 加载失败记 health 并永久降级到 `off`，不在每轮重试。

模型放 `<角色库>/models/bge-small-zh/`，与 dsh 的 `models/<id>/` 布局一致。首次使用提示下载，不静默联网。

**融合方式**

用 RRF 而非加权求和，避免两路分数量纲不一致：

```
score = 1/(60 + rank_bm25) + 1/(60 + rank_vec)
```

保留现有后置乘子（scope 1.5 / explicit 1.3 / expired 0.4 / pinned 与 ban 提权）不变，只把 `ranks` 的来源从单路换成双路合并。这样 P0 之外的现有行为完全可预期。

**降级链**

```
embedding 关闭 or 模型缺失 → 纯 BM25（现状）
onnx 加载失败 → 纯 BM25 + 记 health，本次进程内不再尝试
远程接口超时 → 本轮纯 BM25，不抛错
向量表为空（新库） → 纯 BM25，后台补嵌
```

**成本**

- 本地：0 成本，CPU 单条 ~5ms，30 条记忆的全量重嵌 < 200ms，可接受。
- 远程：只在主人显式配置后启用，按条计费，写入时嵌一次。

**验收**

建 30 条记忆（含参数、偏好、项目、禁令各若干），准备 20 条"换个说法"的 query（同义、上位词、指代），跑 `search_memory` 对比 `recall@5`：

- 基线（纯 BM25）记录数值
- hybrid 记录数值
- 目标是同义/指代类 query 的 recall@5 从当前水平提升 ≥ 30 个百分点，参数类 query 不回退

### P2 决策凭证

不新建机制，把现有 revision 补全。

**改动面**

- `save_revision:385`：payload 增加 `raw`（模型原文，经 `scrub_memory_text` 脱敏）和 `decisions`。
- `decisions` 结构：

```json
[{"ids": ["a","b"], "relation": "same_meaning", "kept": "a",
  "score": 0.71, "reason": "model", "text_before": ["...","..."], "text_after": "..."}]
```

`score` 由 `_memory_similarity` 在 apply 前补算，作为"模型判断的量化旁证"。模型判合并但相似度只有 0.3，就是可疑信号，页面上应高亮。

- `list_revisions:402`：输出加 `decisions_count`、`conflicts`。
- 端点：`GET /personas/{name}/memory/revisions` 与 `GET .../revisions/{id}`，直接包装现有 `list_revisions` / `read_revision`。
- 前端：记忆页加"整理历史"抽屉，列出时间/触发方式/合并数/遗忘数/冲突数，点开看逐条 before→after。

**容量**

`MAX_REVISIONS = 20` 保留。但 `before` 是全量清单，200 条记忆时单份约 60KB，20 份 1.2MB，可接受。若超过 200 条，`before` 只存 `{id, text, track, kind, scope}` 用于恢复，其余元数据丢弃（恢复后按现有 schema 降级处理）。

### P3 时效升级（暂不做）

dsh 的四轴六态 + `as_of` 查询，对角色记忆收益有限：角色不像代码库，很少需要"回到 10 月 3 日那天这个角色知道什么"。

若将来要做，最小路径是在条目上加 `valid_to`（不引入六态），检索加 `as_of` 参数，`superseded_by` 已存在可作反查链。约 80 行，不与 P0-P2 冲突。

---

## 6. 实施顺序与影响面

| 期 | 改动文件数 | 动 `facts.md` 格式 | 需数据迁移 | 前端改动 | 风险 |
|---|---|---|---|---|---|
| P0 | 3 改 + 1 新 | 否 | 否 | 冲突裁决面板 | 低。纯增量，`RELATIONS` 加了新值，旧 plan 不受影响 |
| P1 | 2 改 + 1 新 | 否（字段已在元数据外，走 db） | 否 | 嵌入源设置项 | 中。新增依赖模型下载，必须保证关闭态零影响 |
| P2 | 1 改 | 否 | 否 | 整理历史抽屉 | 低 |

P0 应最先做，因为它防的是**数据被静默改写**。P1 收益最大但涉及外部模型，建议 P0 合并后再动。

---

## 7. 明确不照抄的部分

| dsh 特性 | 不抄的理由 |
|---|---|
| L0 全量对话入库 | islechain 的角色记忆定位是"提炼后的事实与约定"，不是对话归档。原句只以逻辑日视图短期存在（`daily/`），这是刻意的边界。引入 L0 会让库膨胀数倍且与 `chat` 会话存储重复。 |
| 四档会话档位 | 已有 `memory_auto` 开关 + `scope` 五档，够用。再加档位等于给用户加选择负担。 |
| 成本看板 | 单角色库规模在百条量级，一次整理的花费可忽略。`memory_channel_candidates` 的多渠道路由已经解决了真正的痛点（渠道失效导致静默写 0 条）。 |
| 15 组配置 | islechain 现在用常量（`MEMORY_LIMIT=80`、`_MEMORY_BUDGETS` 等）是优点，改预算应该改代码并 review，而不是散到配置文件里。 |
| TUI 终端面 | 现有 HTTP 端点 + 页面足够。 |
| 图谱层 | 角色记忆的条目量（≤80）不足以支撑图谱收益，反而增加"派生投影与真源不一致"的风险。 |
| `memory_reproject` 一类写面工具 | 真源只有一份 `facts.md`，纠错就是改文件，没有投影需要重投。 |

---

## 8. 评估基线（建议同时建立）

对标 dsh 的 `bench/`，但缩到能跑的最小形态：

```
memory_eval/
├── corpus.jsonl      # 30 条记忆，字段同 facts.md 元数据
├── queries.jsonl     # 20 条 query，字段 {q, expect_ids, type}
└── run.py            # 加载 corpus → search_memory → 输出 recall@5 / MRR
```

`type` 至少覆盖四类：`param`（参数类，字面可命中）、`synonym`（同义改写）、`anaphora`（指代，如"上次那个图"）、`ban`（禁令，必须命中且排前）。

`run.py` 只 import 现有函数，不改业务代码。这样 P1 前后各跑一次就能拿到可比的数字，而不是靠感觉判断"好像变准了"。

dsh 公布的那组数据（95.2% 总准确率、召回 78.1%）是作者自建场景库、单机、B 组只跑 1 次，**不能直接拿来当基线**，只能作为"这类系统通常能做到什么量级"的参考。

---

## 9. 关键结论复述

1. 深度差距是真实的，但集中在**检索手段**与**冲突语义**两点，不在整体架构。
2. islechain 的 `facts.md` 单文件真源、五段预算、写入侧引导、蒸馏指纹校验，都是 dsh 没有的，不要在对标过程中丢掉。
3. 当前有一个真实风险：`dream` 会把矛盾事实当同义合并，物理删除且单条不可逆。P0 先把这条堵上。
4. 其余优化按 P1 → P2 推进，P3 与图谱类特性明确不做。
