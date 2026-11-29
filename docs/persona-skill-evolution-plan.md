# 角色、技能与自我成长系统开发方案

> 状态：P0–P4 已按本文落地，核心行为由 `tests/test_persona_runtime.py` 覆盖；视觉身份（2.2.1）与对话生图接入已落地，由 `tests/test_persona_visual.py`、`tests/test_persona_visual_plan.cjs` 覆盖。界面入口 `static/app/skill-library.html`（`persona-island.html` 为旧链接跳转）。
> 界面确认稿：`artifacts/ui-prototypes/persona-island/index.html`（复用 `static/css/studio-ui.css` 深浅双主题）。

---

## 1. 目标与核心原则

将 `islechain` 现有的「人设库」「技能库」「MCP / CLI 能力包」从松散拼接升级为统一闭环：

1. **三层联动**：角色（立场、风格、习惯）× 技能（`SKILL.md` 做法与参考）× MCP / CLI（可执行工具与权限）。
2. **渐进式披露**：角色已装备的常驻技能（`pin`）直接生效；已装备的按需技能（`auto`）只给名称和一句话。未装备的技能库与全部 MCP 工具说明不进每一轮上下文，由模型先搜索再读取、再调用。
3. **真实自我成长**：基于真实采纳与验证反馈，支持积累习惯、技能升级（`★1 → ★5`）、老技能派生新技能、从实战领悟新技能、以及解锁连招与工具免批。
4. **零黑话、图形直觉 UI**：外壳 100% 沿用 `studio-ui.css`（去边框微明度分层，深浅双主题同源）；交互采用「角色总览 → 角色详情（技能 / 习惯 / 风格）」两级动线，删除括号说明与文字引导。

---

## 2. 数据模型与存储契约（向后兼容）

沿用现有用户目录 `%APPDATA%\art-canvas\ability-library\`，所有新字段均为可选，旧数据零迁移即可继续读取。

### 2.1 `SKILL.md` Frontmatter 扩展

兼容标准 Agent Skills 格式（无 Frontmatter 的旧 `SKILL.md` 仍正常读取，缺省值自动回退）：

```yaml
---
name: blender-optimizer
description: "在现有 3D 模型上减面并保持轮廓与 UV。处理减面、LOD 或面数优化时使用。"
mode: pin                         # pin（常驻） | auto（按需，默认）
affinity: 建模与材质               # 职业契合标记
icon: scissors                    # Lucide 图标键名
requires_packs: ["blender-mcp"]   # 依赖的 MCP / CLI 能力包 ID
requires_skills: ["glb-audit"]    # 前置技能；模型按链接自行串联，不再另配「连招」
allowed_tools: ["blender_exec"]   # 可选：建议放行的工具白名单
tool_order:                       # 收工前必须按序调用；缺步不得宣称完成
  - measure_tris
  - blender_exec
done:                             # 完成清单，界面用勾选展示，不写成长段说明
  - "三角面数不高于目标"
  - "UV 与材质槽保持原样"
cut_mark: "## 标杆脚本"            # 复用 core/blender_skills.py 截断机制，避免模型照抄范例
version: "1.3.0"
---
```

### 2.2 角色扩展字段（`ability-library/personas.json`）

在 `routers/ability_packs.py` 现有 `PersonaSkill` / `PersonaEdit` 基础上扩展：

```python
class PersonaSkill(BaseModel):
    skill: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,63}$')
    mode: Literal['pin', 'auto', 'keyword'] = 'auto'   # 旧数据含 keywords 时自动按 keyword 兼容
    reference: str = Field(default='', max_length=240)
    keywords: list[str] = Field(default_factory=list, max_length=12)

class PersonaEdit(BaseModel):
    # 现有字段保持不变：name, description, prompt, hidden, standards, acceptance, category, tags
    skill_bindings: list[PersonaSkill] | None = Field(default=None, max_length=10)
    habits: list[str] | None = Field(default=None, max_length=6)          # 实战沉淀的简短习惯
    traits: list[int] | None = Field(default=None, min_length=4, max_length=4)  # 4 项风格滑条 (0-100)
    server_ids: list[str] | None = Field(default=None, max_length=16)     # 角色绑定的 MCP ID
    allowed_cli: list[str] | None = Field(default=None, max_length=16)    # 角色绑定的 CLI 能力包 ID
    trusted_tools: list[str] | None = Field(default=None, max_length=32)  # 觉醒后允许免批的低风险工具
    ref_images: list[str] | None = Field(default=None, max_length=3)      # 视觉参考袋（资产库/本地媒体相对路径）
    preferred_chat_model: dict | None = None                              # 专属对话模型偏好 {provider, model}
    preferred_image_model: dict | None = None                             # 专属生图模型/工作流偏好 {provider, model, workflow}
    handoff_rules: list[dict] | None = Field(default=None, max_length=6)  # 小队交接规则 [{when, target_persona_id}]
    visual: dict | None = None                                            # 视觉身份，见 2.5
```

### 2.2.1 视觉身份（`visual`）——角色库跨工具的唯一「长相声明」

角色库要融入所有出图工具，所以「这个角色长什么样」只声明一份，各处读取同一份编译结果，
不各写一套拼装逻辑。形状由 `core/persona_visual.py` 定义，**只加不改**：

```json
{
  "image_prompt": "silver hair, red eyes, black uniform, painterly",
  "negative": "hat, glasses, photorealistic",
  "loras": [{"name": "chara_silver", "strength": 0.8}],
  "strength": "strict"
}
```

- 参考图与出图模型**不重复定义**：沿用顶层 `ref_images`（最多 3 张，存 `library/refs/<uuid>.png`）与 `preferred_image_model`，避免两份真相。
- `strength` 三档：`off` 只聊文字；`soft` 把外观写进对话上下文，由模型自己组织提示词；`strict` 之外还强制拼前缀、合并负面词与 LoRA。
- 编译出口：`GET /api/packs/personas/{name}/visual`（`with_refs=true` 才带上 base64 参考图）。前端不解析角色原始数据，只消费这一份。
- 注入点：对话生图（`persona-visual-plan.js` → `drawWithConsole`）、画布 AI 分派（`canvas-agent.js` 的 `withPersonaVisual` 只作用于生成类节点）、角色上下文（`build_context` 的「角色形象」段落）。
- 边界：视频生成与画布节点自身直出尚未注入；角色首选出图模型不自动切换。

### 2.2.2 会话与角色的绑定（对话页直接选角色）

角色不能只在试聊里存在，否则「把角色库融入所有工具」就落不了地。契约是**会话记录**：

> 技能库里的「试聊」标签页已移除：对话页本身就是试聊，多做一个入口只会让人以为角色有两套对话。后端 `/personas/{name}/trial` 接口保留（脚本、外部调用仍在用），只是前端不再有独立入口。

| 层 | 字段/接口 | 说明 |
|---|---|---|
| 请求 | `ChatRequest.persona_id` | 只在新建会话时生效，之后由会话记录接管 |
| 存储 | `conversation.persona_id` | 会话归属的唯一真相，`stream_chat` 落盘 |
| 裁决 | `routers/chat.py: resolve_persona_id()` | 已绑角色优先；请求带别的角色 → 409「请新建对话」 |
| 装配 | `read_persona` + `trial_context` + `compose_system(人设, image_protocol)` | 人设与出图协议叠加，不互相覆盖 |
| 前端 | `chat-persona-picker.js` + `activePersonaId()` | 预选（首句前）与会话记录合并成一个可读值 |

六条硬规则：

1. **不中途换角色**。同一会话换人设会让前文历史与新人设互相打架，所以换角色一律开新会话（前端先 `confirm`，旧对话留在对话历史）。
2. **角色会话只读**。带 `persona_id` 的请求强制 `use_tools=False`，与试聊一致，避免角色在对话页绕过装备白名单。
3. **前端只读编译结果**。选择器只关心「有哪些角色、选了谁」，形象注入仍走 `/visual`，不在这里拼提示词。
4. **模型归属**。对话页的模型以页面上选的为准；角色的 `preferred_chat_model` 只在用户没选模型时兜底，且渠道必须真的可用（`routers/chat.py: usable_channel`），否则静默回退到用户选择，绝不把整轮对话变成「未配置 Key」报错——顶栏显示的是 agnet，实际却偷偷换成 Qwen 是欺骗。
5. **旧后端要看得见**。`/visual` 返回 404/405 说明服务还在跑旧代码，顶栏那行小字显示「角色形象 · 服务需重启」；否则「选了角色但回答没变」会被误判成人设写得不对。人设不生效时先查这个信号，再动人设。
6. **顶栏只留一个选择器**。角色的形象强度是角色自己的属性（技能库「出图形象」里三档），对话页不再放「角色视觉」开关、也不放「返回角色试聊」——顶栏越少控件，越不容易让人以为「同一角色还有两种样子」。形象是否需要临时关闭，属于改角色设定，不属于改这次对话。

### 2.2.3 小人形象（look）：角色库的头像语言

角色库的门面是「像素小人 + 浮岛」，而 `visual` 是给**出图模型**看的长相锚定词。两者服务对象不同（渲染 vs 生成），所以分两份声明，互不覆盖：

| 层 | 字段/接口 | 说明 |
|---|---|---|
| 契约 | `core/persona_look.py` | `look = {hair, skin, shirt, pants, accent, eye, hat, prop, island}`，只加不改 |
| 默认 | `normalize_look(raw, seed)` | 缺字段按**角色 id 的 sha1** 从 `PALETTE`（12 套）补；与列表顺序无关 |
| 头像来源 | `persona.avatar_style` | `pixel`（默认，画小人）/ `portrait`（用 AI 立绘缩略图做头像） |
| 渲染 | `static/modules/persona-look.js` | `svg(look)` 浮岛整身 / `avatar(look)` 只取头部（22px 圆里塞整座岛会糊） |
| 编辑 | `static/modules/persona-look-editor.js` | 实时预览 + 颜色/部件 + 现成配色，挂在技能库「小人形象」区 |
| 目录 | `GET /api/packs/persona-look/palette` | 配色与部件清单由后端给，前端不复制一份 |
| 随卡走 | `CARD_FIELDS` 加 `look` / `avatar_style` | 否则导入后头像退回随机配色 |

硬规则：

1. **颜色是配置不是自由文本**。只接受 `#rgb/#rrggbb/#rrggbbaa`（CSS 解析器与 SVG 属性共用这条正则），非法值静默回退——颜色最终拼进 SVG 属性，放任等于给属性注入开门。
2. **默认色不写盘**。`_clean_persona_payload` 只在 `has_look()` 为真时存 `look`，且 `diff()` 与打开时的值一致就返回 `{}`。否则调色板以后更新，老角色会被钉死在旧颜色上。
3. **不再按下标取色**。早前前端 `LOOKS[index % 6]`，插一个角色全员换脸；现在按 id 稳定取，代价是内置角色会一次性换一次配色（可接受，一次性）。
4. **头像与出图锚定分开**。「小人形象」改像素小人，「出图形象」改 `visual`（锚定词/LoRA/参考图/强度）。用户抱怨「头像不是像素小人」时改的是前者，不要动出图参数。

### 2.2.4 提示词设定已并入角色技能库（旧风格功能退役）

提示词风格曾经走一条独立链路：`prompt/presets/*.json` → 账号预设选择器 → 角色 `prompt_skill` 单值绑定 → 角色卡内嵌 `prompt_style`。这条链路已整体删除：

- 前端：预设选择器 / 管理器 / 使用指导 / 角色绑定模块 / 抽屉风格折叠条全部移除；对话页按钮现在只打开「角色卡 + 技能装备」抽屉（pin / keyword / auto）。
- 后端：`/api/prompt-module/presets|selected-preset|effective-style|groups` 与 `/api/smart-prompt/presets|selected-preset` 路由下线；角色接口与角色卡不再读写 `prompt_skill` / `prompt_style`；生成管线不再接受风格覆盖。
- 数据：磁盘上历史 `slot: prompt` 技能保持原样（用户数据不删），但只作为普通技能文件存在，运行时按 `slot` 过滤，不进聊天上下文、不进角色装备列表。

保留边界：AI 提示词生成的规则预设（`prompt/core.py`）继续工作；导演台整条脚本生成固定用 H3 规则。

### 2.3 小队编组与试炼样本存储

- **小队编组（Party）**：`ability-library/parties.json`
  ```json
  {
    "id": "party_asset_pipeline",
    "name": "3D 资产小队",
    "captain": "game:game-director",
    "members": ["game:game-director", "game:art-director", "game:hard-surface", "game:optimizer"],
    "handoff": "captain"
  }
  ```
- **技能试炼样本（Eval）**：`ability-library/skills/<name>/evals/sample.json`（可选，含固定输入/测试资源路径及客观断言，如 `max_tris`、`exit_code == 0`）。
- **PNG 角色卡封装**：导出时将角色 JSON + 绑定的自定义 `SKILL.md` + 参考图缩略打包并写入像素立绘 PNG 的自定义 `tEXt/iTXt` chunk（`islechain_persona_v1`），**强制剥离所有本地路径与密钥**；导入时校验 schema 并展示冲突提示。v2 起 payload 带 `card_version=2` 与 `visual`，参考图以 `data:image/png;base64,` 内嵌进 `visual_refs`（384px，导入还原到 `refs/`）；`import-card` 同时接受 v1，`strip_handoff` 只清长度 ≤512 的类路径串，避免误伤以 `/` 开头的 base64。携带字段由 `CARD_FIELDS`（`routers/persona_system.py`）单点声明，导出与导入共用，含身份、心性、对外口吻、交接规则、装备与模型偏好；装备 id 指向本机能力包，缺失时只显示未安装，不影响导入。全量功能样本卡见 `docs/samples/persona-yanqiu.png`。

### 2.4 成长轨迹与技能版本存储

- **成长状态**：`ability-library/growth/<persona_slug>.json`
  ```json
  {
    "level": 12,
    "xp": 420,
    "runs": 34,
    "accepted": 32,
    "skill_stats": {
      "blender-optimizer": { "uses": 18, "accepted": 17, "stars": 4 }
    },
    "proposals": [
      {
        "id": "prop_xxx",
        "kind": "upgrade",
        "skill": "blender-optimizer",
        "title": "对称角色默认开启 X 轴对称",
        "patch": "...",
        "evidence_count": 2,
        "created_at": 1764259200
      }
    ]
  }
  ```
  `proposals[].kind` 支持 4 种成长形态：
  - `upgrade`：原技能升级（补丁合并进 `SKILL.md`，星级 +1）
  - `fork`：原技能派生新技能（拆出新目录，原技能不变）
  - `learn`：从无技能实战轨迹领悟新技能（生成新 `SKILL.md`）
  - `habit`：提炼为角色习惯（写入 `habits`）
- **技能版本快照**：`ability-library/skills/<name>/.versions/<timestamp>-<version>.md`
  - 每次执行 `upgrade` 前自动备份旧 `SKILL.md`，支持一键回滚。
- **档案记忆**：`ability-library/archive/<persona_slug>.jsonl`
  - 只收已采纳或校验通过的短记录（任务、做法、结果指标）。检索结果以资料注入，不当作新的角色规则。
- **失败记录**：`ability-library/incidents/<persona_slug>.jsonl`
  - 记录工具报错签名、当时参数和后来修好的一步。同一签名再次出现时，把上次修法交给队长，不再让原队员自动重试。
- **技能调用计数**：写在成长状态的 `skill_stats` 里。搜索排序只在已经匹配的结果之间参考调用次数，不靠热度把不相关技能排上来。

---

## 3. 运行期联动架构（角色 × 技能 × MCP / CLI）

新增统一解析模块 `core/persona_runtime.py`（只依赖 `core/ability_packs.py`、`core/mcp_tools.py`，遵守 `CODEMAP.md` 依赖方向）：

```
选中角色 (personaId)
        │
        ▼
resolve_persona_runtime(persona_id, task, overrides)
  ├─ 1. 组装系统上下文：prompt + standards + acceptance + habits + traits 编译约束
  ├─ 2. 注入视觉参考袋（ref_images）：自动并入多模态 media 上下文（最多 3 张，不覆盖用户本轮手动附图）
  ├─ 3. 解析专属模型偏好（preferred_chat_model / preferred_image_model）：经 ModelAvailability 校验可用性，不可用时无缝回退当前默认模型
  ├─ 4. 注入常驻技能（mode == "pin"）：全文（按 cut_mark 截断），并附带该技能的完成清单与 tool_order
  ├─ 5. 已装备的按需技能只给名称和一句话；未装备技能与 MCP 工具说明不预加载
  ├─ 6. 合并可用范围：角色 server_ids ∪ 已装技能 requires_packs。范围用于搜索过滤，不把全部工具 schema 塞进上下文
  └─ 7. 权限与审批：读取角色 trusted_tools，其余写操作仍走 make_approver 人工确认
```

`core/canvas_agent.py` 的 `run_agent()` 增加一组固定工具，数量不随技能库或 MCP 数量增长：

| 工具 | 作用 |
|---|---|
| `search_skills(query)` | 在角色可使用的技能里返回最多 8 条：名称、一句话、星级。不返回正文 |
| `read_skill(skill, reference="")` | 读取已搜到的 `SKILL.md` 或其中列出的参考文件。路径必须留在该技能目录内 |
| `search_tools(query)` | 在该角色可用的 MCP / CLI 里返回匹配工具的说明，不执行 |
| `recall_archive(query)` | 检索该角色的成功档案；结果标明为资料 |
| `recall_incident(signature)` | 同一类报错再次出现时取出上次修法 |
| `call_persona(persona_id, artifact, acceptance)` | 把当前产物和验收标准交给另一角色，只收回结果，不把整段聊天交过去 |

完成判定：技能声明了 `done` 或 `tool_order` 时，缺步或清单未满足，模型不得在本轮宣称完成。

### 3.1 新建角色时自动配技能

技能库变大后，新建角色不手挑全库。用户写下角色要做的事，并勾选它要用的功能（MCP / CLI）后，调用 `suggest_skills` 得到一份可改的草案。

匹配只看已安装技能的名称、一句话、`affinity`、`mode` 和 `requires_packs`，不把技能正文送进模型：

1. 职业一致的技能优先。
2. 技能声明的功能与用户勾选的功能有交集时优先。
3. 职责文本与技能名称、描述的词面重合作为补充。
4. 调用次数只在前三项已经接近时用来分先后。

草案最多放入 2 个常驻槽和当前等级允许的按需槽。每条结果带一个匹配来源（职业、功能或职责），界面只用圆点区分，不写推荐理由段落。用户可以去掉、替换或留空，确认后才写入角色。之后若改了职责或功能，详情页出现一次重新匹配；不自动覆盖现有技能。

本地技能填不满槽时，再用 [skills.sh](https://www.skills.sh/) 补空槽。查询只用职责文本、职业和已勾选功能拼成的短句，请求 `GET https://skills.sh/api/search?q=&limit=8`。这个地址不需要钥匙，是 skills CLI 正在用的搜索；需要 Vercel 登录的 `/api/v1/skills/search` 不走。网站暂时打不开时，保留本地草案，创建角色不受影响。

网站结果只看名称、来源仓库和安装次数，不下载正文，也不把正文送进模型。已安装和内置技能从结果里去掉。排序仍按职业、功能、职责文本，安装次数只在前三项接近时用来分先后。空槽最多补满，来源圆点为「网站」。

点下安装图标才下载。只取该条结果写明的 GitHub 仓库里、根目录含 `SKILL.md` 的那个技能文件夹，写入现有技能目录，并复用现有安装校验：路径不能跳出目录，`SKILL.md` 为非空 UTF-8 且不超过 256 KB，整个文件夹不超过 64 MB。同名已存在则不覆盖。安装不运行技能里的脚本，也不调用 `npx skills add`。装好后进入草案槽，用户仍可去掉；确认创建角色后才写入绑定。改职责或功能后的重新匹配同样只补空槽，不盖掉未确认的调整。

### 3.2 多角色协作时技能重合

技能正文全库只有一份。多个角色装备同一技能时，只是各自引用它，不复制规则。协作时不把所有成员的技能并进同一个上下文。

同一份产物上，同一技能只执行一次：

1. 交接包除产物和验收标准外，带上已完成项：`[{skill, persona_id, checks}]`。
2. 下一位角色看到该技能已完成，且结果满足自己的完成清单，就跳过，不再读一遍正文、不再调一遍工具。
3. 谁先做：职业与技能 `affinity` 一致的角色优先；多人都一致时，按小队顺序里第一个装备该技能的角色执行。
4. 完成清单互相矛盾时（例如一位要求降到目标面数，另一位要求面数保持原样），停在这一步，把两边的勾选结果并排给出，不自动覆盖上一份产物。

点名调用 `call_persona` 使用同一规则。主角色已经做过的技能，被点名的角色只补充自己清单里尚未满足的项。

### 3.3 按需求推荐组队

用户写下这次要完成的事，并勾选要用的功能后，`suggest_party` 从已有角色里给出一套有顺序的阵容。匹配只看角色的职业、标签、已装备技能的名称和一句话、技能声明的功能，不把角色规则和技能正文送进模型。

挑选按覆盖来，不按单人分数堆人：

1. 从需求文本和勾选的功能得到要覆盖的技能与功能。
2. 每次选入能补上最多未覆盖项的角色。常驻技能已被前面成员完全包含的角色不再加入。
3. 没有角色能覆盖的功能留一个虚线空位，只显示缺失功能的图标。
4. 推荐 2 到 4 人。排序先按需求文本里事项出现的先后，再按工序：判断与设计在前，制作在中，检查在后。

每名成员带一个来源圆点（职业、技能或功能），不写推荐理由。推荐同时标出一名队长：优先选职业是判断、统筹的角色，否则用顺序里的第一人。用户可以去掉、换人、从角色列表补人，拖动头像改顺序，并把队长标记拖到另一名成员上，最多 6 人。确认后才写入 `parties.json`。之后改了需求或功能，可以再推荐一次，不覆盖尚未保存的调整。

### 3.4 队长：指挥与协助

小队有一名队长。对话停在队长身上，队员不各自对用户说话。没有 `captain` 字段的旧小队仍按成员顺序接力。

队长机制对齐这些现成做法，不另造一套调度器：

- [CrewAI 层级流程](https://docs.crewai.com/edge/en/learn/hierarchical-process)：管理者不进执行名单，只有两件工具——把任务派给同事，或向同事提问；收回结果后对照 `expected_output` 决定收下或退回。
- [LangGraph 交接](https://docs.langchain.com/oss/python/langchain/multi-agent/handoffs)：执行者做完把控制交回主管；交给下一位的是明确的一小包状态，不是整段聊天。官方已建议用「主代理把其他代理当工具调用」，不再使用已停止维护的 `langgraph-supervisor` 包。
- [my-team](https://github.com/vik-srinivasan/my-team)：队长负责计划、派遣、转达和判定结束，自己留在对话里。
- [Shipmates](https://github.com/luthermonson/shipmates)：任务进行中可以改派，写操作仍等人确认。
- [GitHub Squad](https://github.com/github/squad/)：互不依赖的成员可以同时开工，决策留在可查看的记录里。

队长在本轮只多两个工具，界面用两个图标，不写说明：

1. **指挥** `command_member`：把当前产物、这一步的完成清单和目标成员交给该成员。成员只用自己的技能和工具做事，结果回到队长。队长按完成清单判断。同一产物上的技能重合仍按 3.2，只做一次。
2. **协助** `assist_member`：成员只读产物并回答或勾选，不调用写入类工具，不拿走这一步。队长继续持有产物。

队长自己的制作技能，只在没有其他成员覆盖该步骤时才执行。两名成员的产物互不依赖时，队长可以同时指挥这两人，两人都回来后再继续。写入类 MCP / CLI 仍走 `make_approver`。

开工前，队长先把需求排成带队员头像的步骤，用户拖改确认后才开始。小队另有一份整单完成清单，未勾满时队长不能宣布结束。完成标准含糊时先问用户一句，不猜着派工。同类步骤被采纳多次后，可以生成一条「通常交给谁」的习惯，确认后才记住，不自动改成员。

队员一步内卡住必须立刻回到队长，禁止在同一问题上继续消耗：

1. 同一队员、同一步最多 6 轮工具调用。同一工具配同一参数出现第二次，或完成清单仍未满足，立即停止并交回。
2. 同一报错签名在这一步出现第二次时，不再调用该队员。上次修法放进交回包，由队长决定。
3. 交回包只含报错签名、未勾选项和最后一次工具结果，不附带队员的整段过程。
4. 队长的处理只有四种：改派另一名成员、让其他成员协助排查、自己补位、停下交给用户。刚刚失败的报错签名不能再派回同一名队员。

队长在开发过程中收下一步之前先查问题。成员口头说完成不算数。技能或整单清单里声明的客观检查（退出码、测试、面数等）必须先跑；失败则这一步保持未完成，下一步不开始，界面用未勾选标出。没有客观检查、清单也未勾满时，同样不能进入下一步。

---

## 4. API 契约设计

### 4.1 技能与角色读写（扩展 `routers/ability_packs.py`）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/packs/skills` | 返回技能完整元数据列表（`name`、`displayName`、`mode`、`affinity`、`icon`、`requires_packs`、`stars`、`version`、`bundled`） |
| `POST /api/packs/skills/create` | 图形化表单创建新技能（自动生成带 Frontmatter 的 `SKILL.md`） |
| `POST /api/packs/skills/install-remote` | 按用户点选的 skills.sh 结果安装对应 GitHub 技能文件夹；校验同本地安装；不执行脚本 |
| `GET /api/packs/skills/{name}/versions` | 查看技能历史版本列表 |
| `POST /api/packs/skills/{name}/rollback` | 回滚到指定历史快照 |
| `GET /api/packs/personas` | 列表附带轻量图形摘要（`level`、`pin_skills`、`auto_skills`、`habit_count`、`has_proposal`），首屏不返长 `prompt` |
| `POST /api/packs/personas/{name}/habits` | 行内新增/删除单条习惯 |
| `GET /api/packs/personas/{name}/export.png` | 导出自包含 PNG 角色卡（像素立绘 + 角色配置 + 绑定技能，剥离密钥与本机绝对路径） |
| `POST /api/packs/personas/import-card` | 拖入 PNG 角色卡解析校验并导入角色与缺失技能 |
| `POST /api/packs/personas/distill` | 丢资料反向捏人：上传 1–3 张参考图 / 文档 / 对话片段，生成角色草稿（风格滑条 + 初始习惯 + 初始技能草稿） |
| `POST /api/packs/personas/suggest-skills` | 按职责文本、职业和已选功能返回常驻/按需技能草案及匹配来源；本地填不满时附带 skills.sh 的空槽推荐；不写入角色、不下载技能 |
| `GET/POST/PUT/DELETE /api/packs/parties` | 小队编组 CRUD（成员顺序、交接方式） |
| `POST /api/packs/parties/suggest` | 按需求文本和勾选功能返回有序成员、队长、来源圆点和未覆盖的功能空位；不写入小队 |
| `GET /api/packs/personas/{name}/archive` | 查看该角色已采纳的档案与失败记录，供详情页点开图标查看 |
| `GET /api/packs/personas/{name}/visual` | 编译后的视觉身份（`visual`、`active`、`configured`、`refs`、`model`、`context`）；`with_refs=true` 才转 base64 参考图 |
| `POST /api/packs/personas/{name}/refs` | 上传视觉参考图（最多 3 张，缩到 768 存 `library/refs/`），返回新的 `ref_images` |
| `DELETE /api/packs/personas/{name}/refs/{index}` | 删除某张参考图，只删本目录内文件名合规的文件 |
| `GET /api/packs/persona-refs/{filename}` | 参考图静态出口 |

> **对话系统提示的两层拆分**：角色会话的 system 由「角色人设段落（角色库）」+「出图协议（前端 `ChatRequest.image_protocol`）」叠加而成，见 `core/persona_visual.compose_system`。此前角色会话直接整段替换 `system_prompt`，模型拿不到 `IMAGE {"prompt":…}` 协议，出图链路实际是断的；前端也同步摘掉了 `conversationPersona` 对 `readImageSpec` 的屏蔽。

### 4.2 自我成长与反馈（新增 `routers/persona_growth.py`）

| 方法与路径 | 用途 |
|---|---|
| `POST /api/packs/growth/feedback` | 对话/画布触发：记录「采纳 / 纠偏 / 校验通过（如 GLB 面数达标）」，计算 XP、更新技能熟练度，满足条件时异步生成成长提案 |
| `GET /api/packs/growth/{persona_id}` | 读取角色等级、经验、熟练度与待确认提案 |
| `POST /api/packs/growth/{persona_id}/proposals/{id}/eval` | 技能升级前自动试炼：使用 `evals/sample.json` 跑新旧版对比并返回客观指标（如面数、报错数） |
| `POST /api/packs/growth/{persona_id}/proposals/{id}/apply` | 用户确认提案：执行 `upgrade`（备份+写入+升星）/ `fork`（新建派生技能）/ `learn`（新建技能）/ `habit`（写入习惯） |
| `POST /api/packs/growth/{persona_id}/proposals/{id}/dismiss` | 忽略提案 |

### 4.3 画布对话联动（修改 `routers/mcp_tools.py`）

- `POST /api/mcp/agent` 接收 `personaId` 时调用 `resolve_persona_runtime()`：
  - 若前端未显式覆盖 `serverIds`，自动使用角色解析出的 MCP 范围；
  - 注入 `search_skills`、`read_skill`、`search_tools`、`recall_archive`、`recall_incident`；
  - `call_persona` 只传递产物与验收标准，被调角色使用自己的技能和工具，结果回到主角色；
  - 小队 `handoff` 为 `captain` 时，注入 `command_member` 与 `assist_member`：指挥交回产物和完成清单，协助只读；队员同一步超过 6 轮、重复调用或同一报错再次出现时立即交回队长，禁止自动重试；
  - 兼容现有手动选择 `skillName` / `skillReference` 的用法。

---

## 5. 前端改造清单

### 5.1 角色与技能页面（`static/app/skill-library.html`）
严格以确认稿 `artifacts/ui-prototypes/persona-island/index.html` 为视觉与交互标准：
- **第一层「角色」总览**：像素小人小草岛卡片 + 等级标 + 底部纯图标技能圆点；顶栏 `角色 / 技能` + 搜索 + `+ 新建`。
- **第二层「角色详情」**：左栏像素小人舞台与经验条；右栏 `技能 / 习惯 / 风格` 三页签：
  - `技能`：`常驻`（2 槽）+ `按需`（4 槽，随等级解锁）。常驻槽下有一条用量：两条常驻技能按 `cut_mark` 截断后的正文合计达到 8000 字时条子满，只提示，不自动改装备。底部工具状态点：绿点就绪，黄点就地安装，环走完变绿，不离开当前页。可升级技能右上角显示金色 `↑★N` 徽章（点开可看试炼对比数据再升级）；
  - `习惯`：彩色圆点标签 + 尾部 `+` 行内回车输入；
  - `风格`：4 根双端滑条 + **视觉参考袋（3 个缩略图 `+` 槽，支持拖图）** + **专属模型选择胶囊** + 右上角 `</>` 切换编辑原文规则。
- **技能列表与拖拽装备**：切到「技能」时一行一条，显示图标、名字和一句话，悬停才出现装备。从列表拖到角色详情的常驻或按需槽，拖动时槽亮，松手装备；槽满则拖不动。悬停已装备槽可去掉，去掉可撤销一次，不弹确认。双击技能行或已装备槽，就地打开只读手册，关闭后仍停在原页。
- **新建角色自动配技能**：填写职责并勾选功能后，常驻槽和按需槽先填入本地匹配结果。仍有空槽时，用网站圆点补上 skills.sh 的推荐。点安装图标才下载；可点掉。确认创建后才保存。之后修改职责或功能时，可手动重新匹配，只补空槽，不覆盖未确认的调整。网站打不开时只保留本地结果。
- **拖拽导入与一键分享**：直接把 PNG 角色卡拖进页面即可导入还原；角色详情页右上角提供导出 PNG 角色卡按钮；新建角色弹窗支持拖入参考图/文档触发反向捏人。
- **形象（设定页）**：`static/modules/persona-visual-editor.js` 统一挂载——注入强度三档（不用 / 建议 / 严格）、外观锚定词、角色负面词、LoRA（每行 `名称:权重`）、参考图槽（上传 / 删除，最多 3 张）。改动即时 `PUT /personas/{id}` 落盘；参考图增删走独立接口并回写宿主的 `ref_images`，避免整份保存把旧值盖回去。
- **对话生图接入**：`static/modules/persona-visual-plan.js` 按强度给出本次生成该用的 prompt / 负面 / LoRA / 参考图；任务条显示「已应用：形象锚定 · 负面词 · LoRA ×N」。
- **小队视图**：顶栏或画布侧栏支持选择多角色并肩头像组，按序自动交接执行。
- **按需求组队**：写下要做的事并勾选功能后，头像按推荐顺序排开，来源用圆点表示，其中一人头上有队长标记。可拖动改顺序、点掉成员、补人，或把队长标记拖到另一人；盖不住的功能是虚线空位。确认后才保存。改需求后可再推荐一次，不盖掉未保存的调整。

### 5.2 画布侧栏联动（`static/js/canvas-agent.js`）
- 切换角色时，自动勾选该角色关联的 MCP / CLI 服务（若依赖服务未安装，显示轻提示），并按 `preferred_chat_model` 自动切换可用模型（不可用时按 `ModelAvailability` 无缝降级）；
- 输入框旁的技能图标和 `/` 打开同一份列表，只含当前角色已装备的常驻和按需技能；点一项即用于这一轮。常驻技能自动生效。列表旁用和角色页相同的用量条；
- 小队执行时，正在做事的角色亮起，完成清单在步骤上当场打勾；队员卡住时亮回队长；
- 选中「小队」时，`handoff: sequential` 仍按成员顺序接力；`handoff: captain` 时对话留在队长，队长用指挥、协助两个图标调度队员，结果回到队长；互不依赖的两步可同时进行；
- 对话里可以把另一个角色当一次调用：只交出当前产物，收回结果后仍停在原来的角色，并记住上次活跃的角色；
- 技能执行结束时用完成清单的勾选状态表示结果，不另写一段验收说明；
- AI 消息底部新增极简图标按钮：「采纳（+XP）」与「记住习惯（直接写入当前角色 `habits`）」。

---

## 6. 分期里程碑与验收标准

| 阶段 | 范围 | 核心文件 | 客观验收标准 |
|---|---|---|---|
| **P0 · 数据与运行期联动** | `SKILL.md` Frontmatter 解析、`PersonaSkill` 支持 `pin/auto`、`resolve_persona_runtime`、技能与工具现用现查、MCP 范围过滤、视觉参考袋与专属模型偏好解析 | `core/persona_runtime.py`、`routers/ability_packs.py`、`routers/mcp_tools.py`、`core/canvas_agent.py` | 1. 常驻技能自动生效；未装备技能不进上下文，模型先 `search_skills` 再 `read_skill`；<br>2. MCP 工具说明不预加载，`search_tools` 只返回该角色可用范围内的结果；<br>3. 角色带上视觉参考图并应用可用模型偏好；旧数据兼容，单元测试通过 |
| **P1 · 新界面落地与卡片分享** | 按原型重构 `skill-library.html`（含视觉参考袋、模型偏好）、技能行拖进槽、对话内技能列表与用量条、新建角色自动配技能、skills.sh 空槽推荐与点选安装、PNG 角色卡导出/拖入还原、画布侧栏选角色联动 | `static/app/skill-library.html`、`static/js/canvas-agent.js`、`core/persona_card_png.py`、`core/persona_runtime.py`、`routers/ability_packs.py` | 1. 浅色/深色双主题视觉与原型一致，无多余文字引导与黑话；<br>2. 技能行拖进空槽即装备，去掉可撤销；双击就地打开手册且不离开当前页；常驻正文合计 8000 字时用量条满；<br>3. 画布技能图标和 `/` 只列出当前角色已装备技能；本地技能填不满时给出网站推荐，点安装后进入空槽，确认前不写入角色；<br>4. 导出的 PNG 角色卡拖入后可完整还原且不含任何本地密钥 |
| **P2 · 自我成长闭环与试炼对比** | 采纳/校验反馈记 XP 与等级、档案与失败记录、完成清单和工具顺序、技能升级提案、试炼对比与版本回滚 | `core/persona_growth.py`、`routers/persona_growth.py`、`static/app/skill-library.html`、`static/js/canvas-agent.js` | 1. 采纳或 GLB 校验通过后 XP 增长，并写入可检索档案；同类报错能召回上次修法；<br>2. 声明了完成清单或工具顺序的技能，缺步时不能标为完成；<br>3. 纠偏 2 次后生成升级提案，可看试炼对比，升级可回滚 |
| **P3 · 技能派生、觉醒与反向捏人** | 技能分化（`fork`）、无技能实战领悟（`learn`）、丢资料反向捏人（`distill`）、前置技能链接（`requires_skills`）、低风险工具熟手免批 | `core/persona_growth.py`、`core/persona_runtime.py`、`routers/ability_packs.py` | 1. 能从通用技能派生专属子技能且原技能不受影响；<br>2. 拖入参考图/规范文档可生成完整可用角色草稿；<br>3. 连续安全执行达标后可一键开启该角色对指定只读工具的免批 |
| **P4 · 小队编组、队长与按需点名** | 按需求推荐组队并指定队长；队长排步骤、指挥、协助和验收；队员卡住立即交回；黄点就地安装；执行中当场打勾；顺序接力仍可用 | `core/persona_party.py`、`routers/ability_packs.py`、`routers/mcp_tools.py`、`core/canvas_agent.py`、`static/app/skill-library.html`、`static/js/canvas-agent.js` | 1. 写下需求和功能后给出 2 到 4 人的有序阵容和一名队长，改顺序、换人或改队长后再保存，刷新不丢；<br>2. 队员同一步第 7 轮工具调用、重复同一调用或同一报错再次出现时停止，控制回到队长，且不再自动派回该队员；<br>3. 客观检查失败或清单未勾满时下一步不开始；执行中当前角色亮起，清单在步骤上当场打勾；黄点就地安装完成后变绿且不离开当前页；协助不写入；技能重合只执行一次 |

---

## 7. 安全与防跑偏红线

1. **绝不静默改写**：任何 `SKILL.md` 修改、派生或习惯晋升必须由用户点击确认后落盘。
2. **准入门禁**：仅用户明确采纳或客观校验通过（如 `glb_stats`、CLI 退出码 0）的记录才进入成长反思池。
3. **路径与权限隔离**：`read_skill` 严格校验路径在技能目录内；`search_tools` 不能搜到该角色范围外的工具；写操作类 MCP / CLI 永不因角色升级自动绕过 `make_approver` 人工审批。
4. **随时回滚**：所有技能升级自动保存历史快照，回滚原子写回。
5. **召回不当规则**：档案和失败记录只作为资料提供给模型，不能覆盖角色的 `prompt`、习惯和技能正文。`call_persona`、`command_member`、`assist_member` 不传递密钥、本机绝对路径和无关聊天记录。协助不能调用写入类工具，指挥不能绕过 `make_approver`。
6. **卡住即停**：队员不能在同一报错或同一调用上自动重试。未通过客观检查或完成清单的步骤不能被标成完成，也不能触发下一步。
7. **网站技能**：只搜索 [skills.sh](https://www.skills.sh/) 公开结果，只下载该结果指明的 GitHub 技能文件夹。安装不运行其中的脚本，不覆盖同名技能，用户点安装后才落盘。
