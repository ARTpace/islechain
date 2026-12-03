# 角色记忆对标：islechain vs dsh-prime-memory

> 状态：评估 + 改造路线。本文只讨论「角色记忆」这一条链路，不涉及 Agent 侧记忆。
> 对标对象：[drscrewdriver/dsh-prime-memory](https://github.com/drscrewdriver/dsh-prime-memory/tree/f3b4cb83b3efcc88b6d424f57e7ed0e8b3aa1182)（MIT，TypeScript，DSH 插件，固定提交 f3b4cb8）
> 本文所有 islechain 结论均带文件与行号，可直接核对。

---

## 0. 一句话结论

dsh-prime-memory 在**分层深度、检索手段、时效语义、决策可追溯**四处比 islechain 深；islechain 在**真源可控性、注入预算纪律、写入侧引导、蒸馏一致性校验**四处反而更成熟。

差距不在"谁写得更好"，而在**两者服务的场景不同**：

- dsh 服务的是「通用 agent 的长期记忆」，要回答"三个月前那句话我为什么忘了"，所以要 L0 全量留档、要凭证、要冲突裁决队列。
- islechain 服务的是「角色扮演 + 工作约定」，要回答"这个角色记住了主人什么偏好"，所以要人可读可手改的单文件、要固定预算、要角色自己会改口。

优先落实任务范围过滤、冲突保护和完整恢复。账号隔离仅在同一安装需要服务不同使用者时立项。随后扩展现有整理历史，明确会话开关与删除语义。混合检索在取得召回基线后决定是否立项。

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
| 冲突处理 | 预去重、角色自记和模型整理均可能覆盖同槽旧值 | `conflictFreeze` 停放 + 三态裁决 | **dsh 明显优** |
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

现有补丁：`ability_packs.py` 的工作记忆保底分支，work 段为空时硬塞最多 3 条 `confidence == explicit` 的记忆。这是**保底而非召回**：塞进来的 3 条可能和当前任务无关，还占掉 550 token 的配额。

值得注意的是依赖已经齐了：`requirements.txt:11` 有 numpy，`:13` 有 `onnxruntime>=1.20`，`core/cutout_onnx.py` 已是成熟的 ONNX CPU 推理范式（session 单例、模型懒加载、异常降级），可以直接复用其骨架。

### 差距 C：决策不可追溯

现状能回答"这条为什么没注入"（`assemble_persona_memory` 的 `reasons`），但回答不了"三个月前那次整理为什么把它合掉了"。

`save_revision:385-399` 存了 `before`（全量清单）+ `plan` + `report`，其实已经很接近 dsh 的 receipts。缺三样：

1. 关键复核信息（必要时保留限长脱敏后的模型输出）
2. 实际采用的动作与复核依据（事后相似度仅提供辅助线索）
3. 逐条变更详情（`GET /memory/dream` 已返回历史摘要，前端已用它判断能否撤销）

---

## 4. 四处优于 dsh 的设计（改造时不要弄丢）

1. **五段预算制**（`ability_packs.py:1454`）：全局规则 300 token 独占，永不被相关性挤掉。dsh 单池 2000 字符没有这个保证。
2. **写入侧引导闭环**（`add_role_memory:2333-2358`）：相似度 ≥0.3 的候选回给模型，附 hint 让它把 id 填进 `replaces` 重写。这比事后审计更省事，从源头阻止事实分裂。
3. **蒸馏指纹校验**（`persona_memory_timeline.py:149-161`）：`_fingerprint('\n'.join(groups[day]))` 与 `output_hash` 双校验。源变了旧摘要自动失效，不需要全量重建。
4. **外部编辑检测**（`persona_facts.py:118-124`）：读前存字节、写前比字节，用户手改文件不会被静默覆盖，抛"角色记忆已更新，请重试"。

---

## 5. 改造路线

| 顺序 | 阶段 | 交付条件 |
|---|---|---|
| 1 | P0 范围过滤、冲突保护与完整恢复 | 任务只注入适用的条目，自动整理可以完整撤销 |
| 2 | P2 整理历史、会话开关与删除语义 | 复用现有历史列表，补逐条变更详情、会话级暂停和删除反馈 |
| 3 | §6 召回评估 | 记录现有检索与最终注入的基线，定位同义改写的实际缺口 |
| 4 | P1 混合检索 | 基线确认有召回缺口后，先评估本地方案 |

### P0 范围过滤、冲突保护与完整恢复

- **先过滤任务范围，再做排序。** 当前搜索只给同范围条目加分，工作记忆为空时还可能跨范围补入。任务范围优先由调用方传入，正文推断用作回退。已知范围的任务只允许全局与同范围的工作记忆，范围未知时只自动注入全局工作记忆。过滤覆盖固定工作条目、按范围设置的禁令、保底、时间线和蒸馏摘要。摘要无法确认范围时，使用过滤后的原文重组。 [现有排序](../core/persona_memory_index.py#L109) · [范围保底](../routers/ability_packs.py#L1584)

- **先查所有覆盖路径。** `dream_memory` 在调用模型前会执行 `deduplicate_memory_file`，后者可能用新值覆盖旧值并删除另一条。角色自记 `add_role_memory` 也会按文本相似度原地改写。两处都应先检查是否为同作用范围下的不同值，只有确认为等价的条目才走合并。用户明确更新旧值时，保留旧条目并用 `superseded_by` 链接新条目。修正 `RELATION_ALIASES` 中把 `conflict` 映射成 `distinct` 的规则，删除将两个不同名字当成同义的提示词示例。 [整理器](../core/persona_memory_dream.py#L429) · [去重和自记](../routers/ability_packs.py#L2208)
- **待裁决时阻止互斥值进入提示词。** 两条原文保留，按作用范围、参与条目 ID 和内容版本登记冲突，重复整理只更新同一项。两条仍适用于当前任务时，双方均暂停注入，并给出待裁决原因。过滤须覆盖固定条目、工作记忆保底和时间线。已有摘要包含该冲突时，回退到过滤后的原文或暂时跳过该摘要。 [注入入口](../routers/ability_packs.py#L1494)
- **裁决按条目 ID 执行。** 「保留一条」会停用败方并写入 `superseded_by`。「分别保留」须明确各自适用的范围或条件，同一请求最多命中一条。「误报」关闭当前版本的冲突项，条目变化后重新判断。裁决前校验条目版本，发现手改或并发修改时要求刷新。待裁决条目和承诺可恢复的败方须受整理与淘汰规则保护，并明确保留期限。现有按关键词停用的接口可作为行为参照，裁决只更新指定 ID。 [停用逻辑](../routers/ability_packs.py#L2392) · [淘汰逻辑](../routers/ability_packs.py#L2706)
- **整理可完整撤销。** 在去重及模型整理前取得完整快照，从该快照生成候选变更。应用前复核当前事实版本，冲突状态和事实的更新须支持失败重试。完整快照须在事实变更提交前持久化。恢复前检测之后的编辑，存在更新时明确提示覆盖范围并保留恢复前快照。 [当前整理与恢复](../core/persona_memory_dream.py#L429)

**验收。** 分别通过手动去重、角色自记和自动整理测试「同一场景 16:9 与 1:1」。覆盖待裁决时最终提示词、重复登记、跨场景并存、明确换值、并发修改及整理失败。验证完整恢复可还原正文和元数据，并能找回败方。

用「出图 16:9、视频 9:16」验证正常搜索、零命中保底、固定项及摘要路径，范围未知时只注入全局工作约定。

#### 账号隔离的立项条件

同一人使用多个登录账号时，每个角色继续使用现有的一份记忆和一个查看入口。项目约定有串用需求时，优先给条目补项目范围，并在读取时过滤。

同一安装确实服务不同使用者时，再设计个人记忆隔离与显式共享。现有后台总结会遍历多个账号的会话，届时需同时约束总结取材、写入、召回和恢复。迁移前先核对旧条目能否确定归属，并制定来源不明条目的处理办法。界面默认直接显示当前用户可用的记忆。 [现有角色存储](../routers/ability_packs.py#L1069) · [自动总结](../routers/ability_packs.py#L3350)

### P2 整理历史、会话开关与删除语义

沿用 `GET /personas/{name}/memory/dream` 返回状态和历史摘要，补一条按 revision ID 查看详情的接口。记忆页复用现有整理入口，直接打开历史，展示触发时间、触发方式及逐条变更。复用现有 revision 文件，记录实际执行的动作、参与条目、正文差异、复核结果和原因。若展示事后计算的文本相似度，明确标为辅助指标。 [现有历史接口](../routers/ability_packs.py#L2113) · [现有 revision](../core/persona_memory_dream.py#L385)

保留 20 份 revision，每份 `before` 都含完整字段。仅限制展示内容的长度，模型原文若需留存则单独脱敏、限长，并沿用角色记忆权限。验收覆盖旧 revision 正常读取，以及回滚后 `enabled`、`pinned`、`value`、`ttl_days`、`superseded_by` 等字段完整还原。

- **会话级暂停。** 在对话输入区直接切换「暂停角色记忆」。暂停同时关闭该会话的自动注入、主动召回和记忆写入，暂停期间的轮次也从后台总结材料中排除。角色级「自动记」继续控制该角色的自动提炼。验收覆盖重开会话、恢复开关、切换到另一会话，以及后台整理不会补记暂停期间的内容。 [现有注入开关](../routers/ability_packs.py#L1494) · [上游会话模式](https://github.com/drscrewdriver/dsh-prime-memory/blob/f3b4cb83b3efcc88b6d424f57e7ed0e8b3aa1182/src/store/session-modes.ts)
- **区分移除、撤销和清除。** 普通移除立即停止召回，保留可撤销快照，并在反馈里说明。彻底清除若上线，须明确清理范围，覆盖事实文件、索引、摘要、冲突记录和可恢复版本，并说明原始会话与已导出的副本如何处理。原始会话保留时，还须避免自动总结重新提炼该条。验收验证普通移除后可恢复，以及已清除内容无法通过搜索、恢复或后台总结重新出现。 [现有删除逻辑](../routers/ability_packs.py#L2589)

### P1 混合检索（待基线支持后立项）

默认使用现有 BM25。基线若确认同义改写存在稳定的召回缺口，先借鉴上游的本地嵌入与 RRF，复用 IsleChain 的索引、过滤和预算。RRF 初始参数可用 `k=60`，仅为实际命中的分支计分。固定条目、禁令、作用范围和时效继续按既有规则处理。指代缺少必要上下文时单独计分，评估会话上下文能否补足。 [现有索引](../core/persona_memory_index.py#L81)

向量是可重建的派生数据。只使用同时匹配条目 ID、正文与值的哈希、模型版本和维度的向量。手改 `facts.md`、页面编辑、导入、删除、整理和恢复都通过真源对账收敛。索引冷启动、过期、模型缺失或推理失败时沿用 BM25，并留可读状态。只读预览须维持无持久写入，关闭模式保留现有结果。

本地模型候选可沿用 `bge-small-zh-v1.5`，先核验具体产物、分词和池化契约及安装体积，在目标设备测冷启动和热路径延迟。远程嵌入单独评估，启用时明确服务地址、发送的记忆字段与查询文本、费用和超时。 [现有 ONNX 会话管理](../core/cutout_onnx.py#L105)

## 6. 评估与上线判定

先用现有测试框架建立固定语料和标注查询。原案的 30 条记忆、20 条查询可作为首批样例，覆盖精确参数、同义改写、跨轮指代、禁令、冲突及旧值。按题型输出分子、分母和测试配置。

| 层次 | 指标 |
|---|---|
| 搜索结果 | recall@5、MRR、精确参数和禁令的排名 |
| 最终注入 | 预期条目是否进入实际提示词，冲突、旧值是否遗漏过滤，预算是否挤掉禁令 |
| 运行开销 | 首次加载、热查询、全量重建耗时，及远程调用次数与费用 |

原案的「同义召回提升 30 个百分点」作为待验证目标。立项时结合基线与样本量确认门槛，精确参数和禁令用例须通过。上游的 95.2% 是端到端答题准确率，78.1% 是被动注入命中率，分母和评估层次均有差异，单独列作参考。 [上游基准报告](https://github.com/drscrewdriver/dsh-prime-memory/blob/f3b4cb83b3efcc88b6d424f57e7ed0e8b3aa1182/bench/baseline/dialog-report.md)

## 7. 对标范围

继续以角色事实与工作约定为核心。原始对话沿用会话历史，角色侧使用逻辑日视图和已有蒸馏。时效沿用 TTL 与取代链，历史时间点查询留作后续需求。配置、界面和用量优先复用现有模块。FTS 和未来的向量索引都由事实文件派生，修复或重建时以事实文件为准。
