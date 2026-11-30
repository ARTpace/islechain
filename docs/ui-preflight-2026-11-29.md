# IsleChain UI 复用迁移前体检报告（2026-11-29）

> 目的：在把存量工具页批量迁移到共享组件库（`.ui-*`）之前，先盘点九态覆盖、动效/尺寸 token 缺口、存量内联与私有覆盖，列出踩坑点和处置顺序。所有数字来自对 `static/` 全量静态文件的脚本扫描（已排除 `.pre-*` 备份页）。

## 1. 分工原则（先对齐，避免后面改一处乱一片）

- **共享层（studio-ui.css → ui-kit.css → ui-kit.js）**：管「长什么样、怎么动、守什么规则」——皮肤、九态、动效曲线/幅度、命中区、尺寸档。
- **页面层**：管「是什么、范围多大、做完干什么」——业务文案、数据、布局、回调；参数（min/max/step/decimals/单位/选项/回调/尺寸档/语义状态）走配置，不另写皮肤。
- **同步边界**：只有已经复用为 `.ui-*` 的控件，才会随共享层更新自动同步；旧私有类、内联 `style`、页面自写脚本里的样式**不会**自动跟着变，必须先迁移。

## 2. 存量现状（扫描结果）

| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 静态页面 | 47 个 html | 不含 `.pre-*` 备份 |
| 挂 `ui-kit.css` 的页面 | 1 个 | 仅 `app/ui-kit-preview.html` 原型页 |
| 挂 `ui-kit.js` 的页面 | 2 个 | 原型页 + 1 处引用 |
| 挂 `studio-ui.css` 的页面 | 41 个 | 基础 token 层覆盖较广 |
| 内联 `style=` 总数 | 769 处 / 37 页 | 内联优先级最高，会压过共享样式 |

### 2.1 内联样式集中页（迁移前优先抽离）

| 页面 | 内联 style= 数 | 备注 |
| --- | --- | --- |
| app/tts.html | 127 | 状态点内联色值、情绪 chip，历史补丁已改两处 |
| app/litevideo.html | 80 |  |
| online.html | 74 |  |
| setting/comfyui-settings.html | 54 |  |
| setting/api-settings.html | 47 |  |
| app/generation-workspace.html | 44 | 私有 CSS 19 份 |
| setting/wildcard-settings.html | 23 |  |
| app/gaoqingxiufu.html | 22 |  |
| smart-canvas.html | 22 |  |
| app/angle.html | 18 |  |
| app/klein.html | 15 |  |
| app/poster.html | 12 |  |

> 原型页 162 处内联是双栏 mock 对照用，不计入存量债务。

### 2.2 私有 CSS 引用量（Top）

mobile-layout.css 74、gallery/style.css 63、canvas.css / canvas-mask-editor.css / canvas-media.css 各 30、generation-ui.css / canvas-agent.css / canvas-overlay.css / game-pipeline.css 各 29、lora-picker.css 16、settings-kit.css 16。

### 2.3 私有层里越界写 `.ui-*` 的位置

| 文件 | 情况 | 定性 |
| --- | --- | --- |
| css/appearance.css | 按 density/depth/radius/style 主题包 `.ui-btn/.ui-input/.ui-card` | 主题层，**有意为之**，保留 |
| css/studio-controls.css | 高权重选择器包 `.ui-btn-primary/.ui-btn/.ui-btn-ghost` 等做旧皮肤兼容 | 迁移共享皮肤后需逐条核对权重，防止后写覆盖压过新皮肤 |
| css/tool-ui.css | `.tool-page .ui-input / .ui-btn` 页面级微调 | 限定在 `.tool-page` 作用域，迁移时核对 |
| css/studio-ui.sync-conflict-20261031-180746-LLY4PON.css | 95 条 `.ui-*`，**全仓无任何 html 引用** | 孤立备份产物，待确认后归档，不擅自删除 |

页面内联 `<style>` 里写 `.ui-*` 的只有：`app/chat-gen.html` 的 `.row.ui-fade-in`（追加类，不覆盖皮肤）；原型页双栏 mock 两处。**页面 JS 未发现直接对 `.ui-*` 元素内联改样式。**

## 3. 九态覆盖矩阵（共享层现状）

| 状态 | 覆盖 | 实现方式 |
| --- | --- | --- |
| 默认 | ✅ | 基础皮肤 |
| 悬停 | ✅ | `:hover` + `.is-hover` |
| 按下 | ✅ | `:active` + `.is-pressed` |
| 选中 | ✅ | `.is-active` / `.is-selected` |
| 禁用 | ✅ | `:disabled` + `.is-disabled` |
| 加载 | ✅ | `.is-loading` / `aria-busy="true"` + `.ui-spinner` |
| 聚焦 | ✅ | `:focus-visible` + `.is-focus`，全局兜底环在 studio-ui.css |
| 错误 | ✅ | `[aria-invalid="true"]` 内描边 + `.ui-field-hint.is-error` |
| 空态 | ✅ | `.ui-empty-icon / -title / -hint` |

**结论**：九态在共享层基本齐备，不需要为迁移新造状态。缺口集中在 token 收敛与守卫，不在状态本身。

## 4. 本轮已落地的共享层 token（不改视觉，只去重复字面量）

写入 `ui-kit.css :root`，取值与原字面量一致，纯收敛：

| token | 取值 | 用途 |
| --- | --- | --- |
| `--ui-ring-w` | 2px | 键盘聚焦环线宽 |
| `--ui-ring-off` | 2px | 聚焦环与控件外扩距离 |
| `--ui-lift` | -1px | 普通按钮悬停上浮 |
| `--ui-press-y` | 1px | 按下下沉量 |
| `--ui-press-scale` | .98 | 按下回弹缩放 |

已接入：中央聚焦环规则、按钮按下下沉、按钮悬停上浮与按下回弹。

**保留为字面量的部分**：组件专属的缩放比（图标按钮 `.9`、复选 `.97`、媒体图 `.1.045` 等）和专属动画时长（shimmer、转场），不强行抽 token，避免过度抽象。

## 5. 踩坑清单与处置（按优先级）

### P0（迁移前必须先定）

1. **未迁移页面不会自动同步**。旧私有类、内联 `style`、页面脚本里的样式不受共享层更新影响。
   - 处置：按页逐个把控件换成 `.ui-*`；私有 CSS / 内联里禁止重定义共享选择器；迁移完在原型页双栏对照 + 浏览器实测。
2. **改共享 css/js 必须同步缓存哈希**。哈希算法 sha256 取前 16 位；改完要更新 `asset-versions.json` 对应条目和页面 `?v=`，否则浏览器继续吃旧缓存。
   - 处置：固定走「改文件 → 重算哈希 → 同步 json 与 `?v=` → 浏览器硬刷新实测」流程。
3. **两份 theme.css 并存**：根目录 `/static/theme.css`（app/setting/game 家族）与 `/static/css/theme.css`（canvas 家族）。改颜色/字重 token 时两边都要核对，避免主题断裂。

### P1（迁移过程中逐条清）

4. **私有层高权重覆盖**：studio-controls.css、tool-ui.css 用 `html body :is(...)` / 作用域前缀包 `.ui-*`。迁移到共享皮肤后，这些旧规则可能后写压过新皮肤，需逐条比对、删除被取代的旧兼容规则。
5. **内联 769 处集中在 tts / litevideo / online / 设置页**。内联优先级最高，先把颜色、尺寸、间距抽成类或 token，再换组件，否则换了皮肤也被内联盖掉。
6. **原生 `confirm/alert(` 140 处 / 21 文件**（历史项，Top：tts 26、api-settings 16、generation-workspace 14、comfyui-settings 12、gaoqingxiufu 9、rmbg 9）。两段式交互未统一，动效/交互迁移时一并换成共享 `twoStep / confirm`。

### P2（可排期的加固）

7. 孤立 `studio-ui.sync-conflict-*.css` 未被引用，确认后归档（本轮不删）。
8. **自动化守卫脚本缺失**：ui-kit.css 注释引用 `scripts/check-ui-kit.mjs`，但仓库里不存在。建议补：共享 css 禁 hex 字面量（遮罩/阴影兜底除外）、页面禁重定义 `.ui-*` 选择器。
9. 聚焦环二级选择器（select/switch/tab/media-card 等）仍是写死的 `2px/1px/3px`，后续统一替换为 `--ui-ring-w / --ui-ring-off`。

## 6. 建议迁移顺序

1. **低交互、内联少的展示页**：poster / angle / klein 等，先跑通「换类名 → 抽内联 → 实测」流程。
2. **输入/参数密集页**：api-settings、comfyui-settings、generation-workspace、wildcard-settings。
3. **高频交互页**：tts、litevideo、online。
4. 每页迁完：原型页双栏对照 → 浏览器实测九态（悬停/按下/聚焦/禁用/加载/错误）→ 确认无错位、无宽高变化、无横向溢出。

## 7. 待决策项

- 全局 `scale(.92)` 是否只保留桌面端（历史项，待拍板）。
- 原型页兜底旧栏：目前 table/compose-* 已补朴素 mock，其余走旧类名标签兜底；是否要逐组补更贴近存量页面的旧控件 mock。
- 3 处两项下拉未换开关/分段（game-workbench.html:114、setting/api-settings.html:1058、app/skill-library.html:1688），迁移时一并处理。
