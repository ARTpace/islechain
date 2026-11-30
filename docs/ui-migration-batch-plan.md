# UI 复用迁移 · 逐页分批规划（2026-11-29）

> 配套：`docs/ui-reuse-migration-plan.md`（架构/门禁/回滚总方案）、`docs/ui-preflight-2026-11-29.md`（体检与风险清单）。
> 本文件把存量页面落到具体批次，每页给出规模、控件构成、迁移重点与档位。控件数字来自 `static/**/*.html` 脚本扫描（已排除 `.pre-*` 备份）。

## 0. 迁前必须先完成的前置项

1. **基线留痕**：当前未提交改动先备份并打可回溯点；迁移中只做增量编辑，不 commit / stash / 回滚。
2. **接入方式拍板**：老页面直接挂 `ui-kit.css`，还是先做 token 作用域隔离，避免新 `--ui-*` 覆盖老主题。
3. **遗留决策**：全局 `scale(.92)` 是否只留桌面；3 处两项下拉（`game-workbench.html:114`、`setting/api-settings.html:1058`、`app/skill-library.html:1688`）迁移时一并换开关/分段。
4. **组件 API 定稿**：试点用到的按钮、输入、上传区、Toast、模态、空态、进度先在原型页确认外观。
5. **门禁脚本就位**：`scripts/check-ui-kit.mjs` + 豁免名单（每迁一页从名单删一页），否则复用不会成为默认路径。

## 1. 批次总览

| 批次 | 目标 | 页面数 | 进度 |
| --- | --- | --- | --- |
| B2 试点 | 先跑通流程，3 页 | 3 | rmbg、kuotu 完成（后被 tool-ui 版替换，见 B2-4）；skill-library 第 1 轮（地基+提示）、第 2 轮（按钮家族）完成，待第 3 轮（弹层外壳/分段/开关/表单） |
| B2-4 共享层接入 | tool-ui 七页挂共享层 + 原生弹窗归零 | 7 | 完成（2026-11-30） |
| B3 轻量工具簇 | 控件简单、内联少 | 14 | 未开始；其中 `threeview`、`watermark-removal` 现已是 tool-ui 版并已接入共享层，只剩把私有控件换共享类 |

| B4 中页 | 参数/控件密集，逐页核对业务 | 15 | 未开始 |
| B5 重页 | 只换外壳与共享控件，业务 JS 不动 | 4 | 未开始 |
| B6 画布族 | 引擎逻辑不动，换容器与样式 | 4 | 未开始 |
| 不迁移 / 壳与原型 | 占位、演示、外壳、原型页 | 6 | 不在本批范围 |

## B2 试点（先跑通流程，3 页）

| 页面 | 行 | KB | 内联 | 主要控件 | 迁移重点 | 档位 |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `app/rmbg.html` | 776 | 40.2 | 4 | 按钮9 / 输入2 / 下拉2 / 上传4 / 原生确认9 | 上传区、两段式确认 | 中 |
| `app/kuotu.html` | 527 | 29.7 | 5 | 按钮2 / 输入8 / 上传4 / 原生确认4 | 上传区、两段式确认、输入/参数 | 轻 |
| `app/skill-library.html` | 4506 | 189.6 | 2 | 按钮36 / 输入7 / 下拉6 / 弹层31 / 原生确认1 | 模态/抽屉、下拉/分段、输入/参数、按钮主次/图标 | 重 |

### B2-1 rmbg.html 已迁移（2026-11-29）

用这一页跑通流程，作为后续批次的模板。

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 共享层接入 | 只有 studio-ui.css | + `ui-kit.css?v=7a6b5d62cd6f86a8`、`ui-kit.js?v=566d1fd78e181a2f`、`body[data-ui-kit="1"]` |
| 内联 `<style>` | 215 行 | 118 行（两块合计，低于 200 行门禁） |
| 内联 `style=` 属性 | 4 | 2 |
| 原生 `alert()` | 9 处 | 0（1 处为 UIKit 缺失时的兜底分支） |
| 下拉 | `.model-select` 自绘皮肤 | `.ui-select`（模型 / 背景两个） |
| 数字步进 | `.param-stepper` + `<span>` 文本 | `.ui-stepper` + `input[type=number]` + `UIKit.stepper`（min/max 走配置） |
| 布尔开关 | `.param-toggle` 自绘按钮 | `.ui-switch` + `UIKit.switch`（role=switch、空格/回车可切） |
| 主按钮 | `.btn-rmbg-glow` 青色渐变 + `translateY(-2px)` | `.ui-btn ui-btn-primary`（42px、全站动效） |
| 加载态 | 换文字「处理中…」导致按钮变宽 | `UIKit.busy()`：文字转透明 + 定位转圈，宽度不变 |
| 高级参数按钮 | `.adv-toggle` 自绘 30px | `.ui-btn ui-btn-sm ui-btn-ghost` + `aria-expanded` + 图标 90° 过渡 |
| 进度条 | `.progress-bar-*` 旧结构 | `.ui-progress`（保留 `progressFill/progressPercent/progressStatus` 三个 id，运行时无需改动） |
| 上传区图标 | 📷 emoji | SVG 上传图标（`.upload-zone-ico`） |
| JS 读取参数 | `span.textContent` / `classList.contains('on')` | `input.value` / `input.checked`（新增 `readParam`、`readSwitch`） |
| 内联旧皮肤 | `.model-select` `.param-stepper` `.param-toggle` `.adv-toggle` `.btn-render` `.btn-rmbg-glow` 全部规则 | 已删除，改由共享层提供 |

实测（内置浏览器，`/static/app/rmbg.html`）：

- 控件尺寸：`#mainGenBtn` offsetHeight 42、`#modelSelect` 42、`.ui-stepper` 34、高级参数按钮 34 —— 均等于 `--ui-ctl-h / --ui-ctl-h-sm`；`getBoundingClientRect` 偏小是页面原有的全局 0.851 缩放，不是本次引入。
- 步进：0 → +3 → 3 → −1 → 2；连点 − 到 0 后不再下穿（钳制生效）。
- 开关：点击后 `aria-checked=true`、`input.checked=true`，与 `readSwitch` 读到一致。
- 进度：宽 62% 时填充比 0.62，标签与百分比同排。
- 布局：1277px 与 <1024px 堆叠态均无横向溢出；浅色（`StudioTheme.set('light')`）下卡片 `#fffdf7`、页面 `#f1eee7`、`.ui-select` `#e9e4da`、按钮焦糖色，均正确。
- 控制台：仅 `401 请先登录后再使用`（直连页面无 token 导致 `/api/image-cutout/models` 取不到），迁移前即存在。

**踩坑记录**

1. **主题切换有 140ms 过渡**：切浅色后立刻读 `getComputedStyle` 会读到过渡中的深色值（曾误判 `.ui-select` 浅色下发黑）。验证要等过渡结束再读或再截图，或用 `StudioTheme.set()` 后延时 300ms。
2. **页面自带的通用 `select` 兜底规则**：删掉 `.model-select` 后一度担心露出生效的旧 `select{}` 规则；实测 `.ui-select`（类选择器）稳定压过标签选择器，深浅色都正确。
3. **`UIKit.busy` 会置 `disabled=true`**：关闭时必须再调一次 `updateGenButtonState()`，否则上传后按钮仍禁用。
4. **进度条容器被页面 `.progress-inline{display:none}` 控制显隐**：不能把 `.ui-progress` 直接加到该容器上（`display:grid` 会覆盖 `none`），要嵌在内层。

**本页遗留（下一轮处理）**

- 上传区仍是旧 `.upload-zone` + `upload-zone.js`（Ctrl+V、预览、清除按钮都挂在它上面），换 `.ui-dropzone` 要连 JS 一起换，单独一轮做。
- 底部画廊（搜索、批量管理、缩略图卡、右键菜单）来自 `modules/gallery/*`，与页面无关，未动。
- 模型列表与「工作流模型禁用背景/高级参数」分支依赖登录态，需在应用外壳内复测一次。

### B2-2 kuotu.html 已迁移（2026-11-29）

比 rmbg 更轻：没有弹层、没有下拉，只有参数输入、一个开关和一个主按钮。同时把「老上传区图标」下沉成了共享类。

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 共享层接入 | studio-ui.css | + `ui-kit.css?v=01d4d5fae89cd578`、`ui-kit.js?v=566d1fd78e181a2f`、`body[data-ui-kit="1"]` |
| 内联 `<style>` | 104 行 | 80 行 |
| 内联 `style=` 属性 | 6 | 2 |
| 原生 `alert()` | 4 处 | 0（1 处兜底分支） |
| 四向扩展参数 | 自绘 `.pad-input input` 皮肤 + `:focus` 光晕 | 结构不变（4 列网格是布局），输入框换 `.ui-input`，标签换 `.ui-field-label` |
| 缩放开关 | 原生 checkbox 13px | `.ui-switch` + `UIKit.switch`（role=switch，键盘可切），`#scaleEnabledToggle` id 保留在 input 上，原 change 监听不动 |
| 尺寸 / 种子输入 | `border-b-2` 下划线自绘 | `.ui-input` |
| 随机种子按钮 | `🎲` emoji | `.ui-icon-btn ui-icon-btn--sm` + 骰子 SVG |
| 主按钮 | `.btn-glow` 青色渐变 + 上浮 2px | `.ui-btn ui-btn-primary`（42px，深色皮自动走「软底亮字」形态） |
| 加载态 | 文字改「扩图中...」 | `UIKit.busy()`，宽度锁定 |
| 进度条 | `.progress-bar-*` 旧结构 | `.ui-progress`（`progressFill / progressPercent / progressStatus` 三个 id 不变） |
| 上传区图标 | `📷`（text-4xl） | 共享 `.ui-upload-ico`（28px 线性图标） |

实测：

- 尺寸：主按钮 offsetHeight 42、参数输入 42、种子输入 42、图标按钮 28×28、开关 32×18（studio-controls 定义的紧凑款）；视觉值偏小仍是全局 0.851 缩放。
- 开关：点一次 `aria-checked=true` + 尺寸行 display:block；再点回到 false + display:none，`input.checked` 同步。
- 进度：填充 62% 时实测比 0.62，轨道与填充同高 6px。
- 随机种子：点击后 14 位 → 15 位随机数，值确实变了。
- 空图提交：`handleRender()` 走到 Toast「请先上传图像」，没有原生弹窗。
- 布局：1271 / 900 / 420 三个宽度都无横向溢出（420 用同源 iframe 模拟，参数网格仍是 4×77px，主按钮转全宽 334px）。
- 浅色：页面 `#f1eee7`、输入 `#e9e4da`、标签 `#686258`、按钮浅焦糖底，正确；测完已 `set('dark')` 还原。

**新增踩坑（后续页面必看）**

1. **这份 tailwind.min.css 是裁剪版，`shrink-0` / `px-8` 这类没被用过的工具类根本不存在**。加 `shrink-0` 后按钮照样被压缩（实测 `flex: 0 1 auto`），主按钮宽度一度只剩 83px、文字贴边。凡是「必须不被压缩」的控件，要么在页面 CSS 里写 `flex: 0 0 auto`，要么确认该类在 tailwind 里真的有。
2. **`.ui-input` 自带 `width: 100%`**，塞进 flex 行会把兄弟控件挤没（图标按钮从 28px 被压到 23.5px）。正确做法是给这一行加 `.input-row`（页面级布局类）：输入框 `flex: 1 1 auto; width: auto`，后缀控件 `flex: 0 0 auto`。
3. **开关在深色皮下是「软底 + 亮字 + 亮边」的半透明形态**（studio-controls 的深色主题规则），不是实心填充；这与 rmbg 完全一致，属设计意图，不要按「没上色」当 bug 修。
4. 四向扩展参数是 4 列网格，单格只有 77px，放不下 `.ui-stepper` 的「− 输入 +」三段（合计 122px），所以这 4 个数字用 `.ui-input` 而不是步进器；原生数字框的上下箭头由页面 `input::-webkit-inner-spin-button{display:none}` 关掉。

**本轮共享层变更（唯一一处）**：`ui-kit.css` 新增 `.ui-upload-ico`（28px 线性图标 + 下间距），并让 rmbg 停用自己那份 `.upload-zone-ico` 改用它。哈希 `7a6b5d62cd6f86a8 → 01d4d5fae89cd578`，已同步 `asset-versions.json`、`ui-kit-preview.html`、`rmbg.html`、`kuotu.html` 四处 `?v=`；`ui-kit.js` 未动，保持 `566d1fd78e181a2f`。

### B2-3 skill-library.html 第 1 轮（2026-11-29）

这页 199 个私有类、424 条规则、1421 行内联样式，是全批最重的一页，按「地基 → 通用件 → 私有组件」拆三轮。本轮只做地基 + 提示条，**不动布局、不动业务 JS**。

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 内联 `<style>` | 1546 行（1421 非空） | **0 行**，抽成 `static/app/skill-library.css`（第 1 轮 `ff2e9b7e384a2051` → 第 2 轮 `e0a6b0e4484eba2e`） |
| 页面行数 | 4506 | 2944 |
| 共享层接入 | studio-ui.css | + `ui-kit.css?v=78afe0a904fba1ad`、`ui-kit.js?v=fd00e506c2d62f0f`、`body[data-ui-kit="1"]` |
| 提示条 | 自绘 `.toast` + `let toastTimer` + 40 行 CSS | `UIKit.toast()`；带撤销的用新加的 `action` 参数 |
| 提示 DOM | `<div class="toast" id="toast">` | 删除，统一由共享层建 host |

**等价性验证**：抽取前后对 `.topbar / .seg-tab / .seg-tabs / #searchWrap input / .filter-row / .btn-primary / .toast / body / .studio-close` 取计算样式快照，逐项完全一致（height、padding、radius、背景、字体、阴影、宽高全等），确认外链化没有改变任何视觉。

**共享层新增能力**：`UIKit.toast(msg, { action: { label, onClick } })` —— 撤销/重试这类「带动作的提示」原来只有本页自绘，现在成了共享能力（默认 4.8s，点和自动消失都走同一个 dismiss，返回的元素带 `.close()`）。CSS 侧新增 `.ui-toast-action`。哈希：`ui-kit.css 01d4d5fa… → 78afe0a904fba1ad`、`ui-kit.js 566d1fd7… → fd00e506c2d62f0f`，四处页面 `?v=` 与 `asset-versions.json` 已同步。

实测：普通提示出现在底部居中（`z-index:80`，fixed）；带 `action` 的提示宽 177×37，按钮文案「撤销」、青色、点击后 `onClick` 立即执行且提示在 200ms 内移除；rmbg / kuotu 回归通过（Toast 正常、`UIKit.busy` 宽度仍是 224→224 不变、开关 role 与步进仍在）。

**本轮踩坑（重要，影响所有后续验证）**

1. **后台标签页会把 CSS 动画冻住**：这页在第二个标签里时 `document.visibilityState === 'hidden'`，`animation: ui-toast-in` 的 `currentTime` 永远停在 0、`opacity` 恒为 0，怎么等都不出现——看起来像「提示条坏了」，其实是浏览器不给后台页跑合成。验证动效前必须先 `bu.switch_tab()` 把目标页切到前台。
2. **PowerShell 的 `Get-Content` / `Select-String` 读 UTF-8 中文会显示成乱码**（`澶栧３鍚屾簮` 之类），那是控制台解码问题，文件本身没坏。凡是搬运大段含中文的 CSS/HTML，一律用 Python 按 `read_bytes()/decode('utf-8')` 处理，绝不照着控制台输出"修"文件。
3. 抽 CSS 到外链必须**在原来的 `<link>` 位置**插入，否则层叠顺序变了（这页 studio-ui.css → 页面样式 的顺序是靠位置保证的）。

### 第 2 轮：按钮家族全量交给共享层

这页的按钮不是「静态几个」，而是静态 21 个 + 动态 20 余个（技能槽移除键、收藏星标、装备卡安装键、详情页启用键都是 JS 里拼 `className` 造出来的）。只改静态部分会留下「一半 `.btn`、一半 `.ui-btn`」的混合状态，同一颗按钮在两种外观间跳，所以本轮**全量改名**：页面 HTML 的 `class="..."` 与 JS 的 `className = '...'` 一起换，20+ 处模板串全部覆盖。

| 原类名 | 新类名 | 语义 |
| --- | --- | --- |
| `btn btn-primary` | `ui-btn ui-btn-primary` | 主操作 |
| `btn btn-soft` / `btn btn-soft btn-sm` | `ui-btn ui-btn-ghost` / `ui-btn ui-btn-ghost ui-btn-sm` | 次级操作（静默态） |
| `btn btn-primary btn-icon` | `ui-btn ui-btn-primary ui-btn-square` | 详情页「启用/停用」文字↔图标切换 |
| `btn btn-soft btn-icon btn-sm` | `ui-icon-btn ui-icon-btn--boxed` | 弹层关闭键、返回、上一步/下一步 |
| `btn btn-icon btn-sm roster-icon roster-star` | `ui-icon-btn ui-icon-btn--sm roster-icon roster-star` | 卡片角标收藏星 |
| `btn btn-soft btn-icon btn-sm skill-slot-remove` | `ui-icon-btn ui-icon-btn--sm skill-slot-remove` | 技能槽移除键 |
| `.studio-close`（自带 28×28 全量重绘） | `.studio-close` + `ui-icon-btn ui-icon-btn--sm` | 抽屉关闭键，页面只留 `position/opacity` |

CSS 侧：删掉 `.btn / .btn:hover / .btn:active / .btn svg / .btn-primary / html:not(.studio-theme-dark) .btn-primary / .btn-soft / .btn-icon / .btn-sm` 九条规则（共 37 行），换成 7 行「形状参数」；`.studio-close` 从 8 行重绘降到 5 行定位。**颜色、悬停、按下、聚焦环、禁用、加载态一律不再由本页定义**。

遗留的上下文规则（原先以 `.btn` 为键，不改就整条失效）一并改名：

| 位置 | 原选择器 | 现选择器 |
| --- | --- | --- |
| 触屏加高 | `@media (pointer: coarse) .btn { height:44px }` | `.ui-btn { min-height:44px }` |
| 分类栏窄屏 | `.skill-category-bar .btn-sm` | `.skill-category-bar .ui-btn-sm` |
| 装备组表头 | `.loadout-group > header > .btn`（含 hover/focus-visible） | `... > .ui-btn` |
| 槽位小键 | `.skill-slot > .btn-icon`、`:hover > .btn-icon`、`transition:none` 组 | `.skill-slot > .ui-icon-btn` |
| 槽位防抖 | `.skill-slot > .btn:hover,.ui-btn:active { transform:none }` | 追加 `.ui-icon-btn` 两态 |
| 卡片星标 | `.roster-icon.btn`、`.roster-icon.btn:hover` | `.roster-icon.ui-icon-btn` |
| 迷你表单 | `.mini-form > .btn`、`.mini-actions .btn` | `.ui-btn` |

**为什么 `.btn-soft` 落到 `ui-btn-ghost` 而不是 `ui-btn`**：共享 `.ui-btn` 是「面板底 + 投影」的中性态，直接映射会让 20 多个次级按钮全部变成有底有影的实心块，主次层级消失。`ui-btn-ghost` 是透明底、`--ui-muted` 字，恰好承接原来的「弱一档」语义，且不再需要页面自造一套 soft 变体。

**保留的页面形状参数**（只此一处，共 7 行）：
```css
.ui-btn { border-radius: var(--ui-r-pill); min-height: 38px; box-shadow: var(--ui-shadow); font-weight: var(--ui-fw-medium); white-space: nowrap; }
.ui-btn.ui-btn-sm { min-height: 32px; padding: 0 12px; font-size: 13px; }
.ui-btn.ui-btn-square { width: 38px; min-width: 38px; padding: 0; gap: 0; }
.ui-btn svg { width: 15px; height: 15px; flex: none; }
.ui-icon-btn { border-radius: var(--ui-r-pill); }   /* 共享层默认 --ui-r-sm 方形，本页统一胶囊 */
```
触屏加高另有一条 `@media (pointer: coarse) .ui-btn { min-height: 44px }`。

**等价性/门禁**：`node --check` 内联脚本 1 段 117413 字符通过；CSS 花括号平衡；`skill-library.css` 哈希 `ff2e9b7e384a2051 → e0a6b0e4484eba2e`，页面 `?v=` 与 `asset-versions.json` 同步；5 个页面 × 3 个共享资源的三方一致性全部 OK。

**实测数据（1277 宽，深色）**：页面内 `.btn*` 残留 0；`#primaryAction` 82×38 胶囊、强调色；弹层关闭键 42×42 胶囊、面板底+1px 边；次级键 32 高、透明底、`--ui-muted` 字；收藏星 28×28、胶囊圆角、透明底；技能槽移除键 28×28，加 `.is-armed` 后尺寸不变、只换危险色边框（两段式，不弹 confirm）；横向溢出 0。

**浅色验证**：走 `window.StudioTheme.set('light')`（不是摘类名），弹层内主按钮为「浅底 + 强调色字 + 强调色边」的软形态，ghost 仍是透明；验完 `set('dark')` 还原，未污染 `localStorage` 偏好。

**多宽度**：900 / 768 / 600 三档横向溢出均为 0。420 宽时 `documentElement` 溢出 410 vs 483，定位到 `.top-actions`（搜索框有最小宽度、页头不折行）；把图标按钮临时压回旧尺寸 38×32 后溢出量仍是 73 —— **与本轮改动无关，是这页没有 ≤480 的页头断点**，记在「不迁移/不修」侧，不在此轮顺手改布局。

**第 2 轮踩坑**

1. 上下文规则是这批改名的暗雷：类名换完了，`@media` 与子选择器里的 `.btn-icon` 还在，功能面（28×28 槽位键、触屏 44 高、星标透明）会静默失效，肉眼只在特定视口/特定卡片上看得出。改完必须用 `(?<!ui-)\.btn` 这类负向断言扫一遍，不能只数 `class=` 里的字符串。
2. `.ui-icon-btn` 在 `studio-ui.css` 里是 `--ui-r-sm`（8px）方形，在 `ui-kit.css` 里只管尺寸/命中区，所以本页要胶囊必须自己写一条 `.ui-icon-btn { border-radius: var(--ui-r-pill) }`；只给 `--boxed` 加圆角会出现「带边框的是胶囊、透明的是方角」的混搭（首测就是这个问题，星标 8px、收藏键 999px）。
3. 直接访问 `/static/app/*.html` 时 `/api` 全 401，列表为空 → 动态按钮（槽位键、星标、安装键、详情页启用键）根本不渲染，`querySelectorAll` 全是 0。要验这些，用页面全局的 `SKILLS` / `PERSONAS` / `state` / `render()` 注入 mock（只渲染，不点保存，不触发写接口）。

**第 3 轮待做（本轮有意未迁）**

- `<dialog>` 外壳 → `.ui-modal`：本页 `.modal-head` / `.modal-foot` 的 padding 计算值是 0（内边距在外层容器上），与 `.ui-modal`（head/body/foot 各自带 padding）结构不同，直接套会双层内边距，需要先重排 DOM。
- `.seg-tab` / `.seg-tabs`（`aria-pressed` 驱动，分类胶囊、收藏、图标选择共 8 处）→ `.ui-seg`，要连带改状态语义，和第 3 轮的私有胶囊一起收口。
- `.skill-toggle`（自绘 34×20 按钮式开关）→ `.ui-switch` + `UIKit.switch`。
- 表单字段（页面 input 实测 41px / 12px 圆角，与 `.ui-input` 42px / `--ui-r-sm` 只差 1px）→ `.ui-input`，涉及 100+ 处，单独一轮。

**顺带修的两处**

- `canvas.html` 一直只引 `ui-kit.js`、没引 `ui-kit.css`（历史半接入），且脚本版本还停在 `566d1fd7…`。本轮把版本号同步到 `fd00e506…`；缺 CSS 的问题留到 B6 画布族统一补，避免现在动它的渲染。
- 做了一次全站版本一致性扫描（排除 `*.pre-*` 备份）：引用共享层的 5 个页面现在全部对齐 `ui-kit.css 78afe0a904fba1ad` / `ui-kit.js fd00e506c2d62f0f`，`asset-versions.json` 与文件实体三方一致。






## B3 轻量工具簇（控件简单、内联少）

| 页面 | 行 | KB | 内联 | 主要控件 | 迁移重点 | 档位 |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `app/2dstyle.html` | 423 | 25.4 | 1 | 按钮2 / 输入3 / 上传4 / 原生确认4 | 上传区、两段式确认 | 轻 |
| `app/cgstyle.html` | 419 | 25.0 | 1 | 按钮2 / 输入3 / 上传4 / 原生确认4 | 上传区、两段式确认 | 轻 |
| `app/textmatting.html` | 382 | 20.1 | 1 | 按钮1 / 输入1 / 上传4 / 原生确认5 | 上传区、两段式确认 | 轻 |
| `app/promptgen.html` | 626 | 33.3 | 1 | 按钮5 / 输入2 / 下拉1 / 上传3 / 原生确认3 | 上传区、两段式确认 | 轻 |
| `app/watermark-removal.html` | 927 | 46.3 | 11 | 按钮11 / 输入5 / 下拉1 / 上传6 / 原生确认3 | 上传区、两段式确认、输入/参数 | 中 |
| `app/poster.html` | 634 | 38.0 | 12 | 按钮10 / 输入9 / 下拉1 / 原生确认4 | 两段式确认、输入/参数 | 中 |
| `app/threeview.html` | 173 | 11.5 | 4 | 按钮3 / 输入5 / 上传3 | 上传区、输入/参数 | 轻 |
| `app/training.html` | 47 | 7.5 | 0 | 按钮25 / 输入6 / 下拉2 | 输入/参数、按钮主次/图标 | 中 |
| `setting/cli-settings.html` | 157 | 11.6 | 1 | 按钮4 | 基础控件对齐 | 轻 |
| `setting/mcp-settings.html` | 149 | 11.4 | 1 | 按钮5 | 基础控件对齐 | 轻 |
| `setting/random-panel.html` | 347 | 15.9 | 3 | 按钮2 / 输入1 / 下拉4 | 下拉/分段 | 轻 |
| `app/chat-gen.html` | 420 | 19.2 | 0 | 按钮8 / 输入1 | 基础控件对齐 | 轻 |
| `app/studio-chat.html` | 219 | 9.8 | 0 | 按钮2 | 基础控件对齐 | 轻 |
| `app/generation-dashboard.html` | 19 | 4.0 | 0 | 按钮10 / 输入2 / 下拉5 / 弹层1 | 下拉/分段 | 轻 |

## B4 中页（参数/控件密集，逐页核对业务）

| 页面 | 行 | KB | 内联 | 主要控件 | 迁移重点 | 档位 |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `app/texture-repaint.html` | 1100 | 54.3 | 0 | 按钮24 / 输入10 / 下拉5 | 下拉/分段、输入/参数、按钮主次/图标 | 中 |
| `app/yichuwuti.html` | 1218 | 49.8 | 5 | 按钮4 / 输入4 / 上传3 / 弹层2 / 原生确认3 | 上传区、两段式确认 | 中 |
| `app/rodin3d.html` | 1227 | 61.1 | 1 | 按钮31 / 输入5 / 弹层10 | 模态/抽屉、输入/参数、按钮主次/图标 | 中 |
| `setting/angle.html` | 1343 | 60.4 | 2 | 按钮7 / 输入7 / 上传19 / 弹层2 / 原生确认2 | 上传区、输入/参数 | 中 |
| `app/gaoqingxiufu.html` | 1434 | 85.6 | 22 | 按钮16 / 输入9 / 下拉2 / 上传9 / 原生确认9 | 先抽内联、上传区、两段式确认、输入/参数 | 中 |
| `app/klein.html` | 1490 | 80.4 | 15 | 按钮16 / 输入2 / 下拉1 / 原生确认5 | 先抽内联、两段式确认 | 中 |
| `app/angle.html` | 1876 | 71.6 | 18 | 按钮15 / 输入4 / 弹层3 / 原生确认2 | 先抽内联、模态/抽屉 | 重 |
| `setting/wildcard-settings.html` | 539 | 28.0 | 23 | 按钮11 / 输入3 | 先抽内联 | 中 |
| `setting/comfyui-settings.html` | 1863 | 120.9 | 54 | 按钮18 / 输入16 / 下拉4 / 原生确认12 | 先抽内联、两段式确认、下拉/分段、输入/参数 | 重 |
| `gpt-chat.html` | 603 | 37.3 | 2 | 按钮14 / 下拉1 | 基础控件对齐 | 中 |
| `setting/gpt-chat.html` | 735 | 46.8 | 0 | 按钮16 / 下拉2 | 基础控件对齐 | 中 |
| `setting/online.html` | 671 | 43.5 | 1 | 按钮11 / 输入7 / 下拉4 / 原生确认4 | 两段式确认、下拉/分段、输入/参数 | 中 |
| `setting/api-settings.html` | 3041 | 216.9 | 47 | 按钮58 / 输入23 / 下拉6 / 弹层11 / 原生确认17 | 先抽内联、模态/抽屉、两段式确认、下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `game-workbench.html` | 149 | 19.3 | 0 | 按钮75 / 输入21 / 下拉22 | 下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `login.html` | 114 | 6.9 | 1 | 按钮6 / 输入9 / 弹层1 | 输入/参数 | 轻 |

## B5 重页（只换外壳与共享控件，业务 JS 不动）

| 页面 | 行 | KB | 内联 | 主要控件 | 迁移重点 | 档位 |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `app/tts.html` | 4505 | 281.0 | 127 | 按钮56 / 输入29 / 下拉5 / 弹层10 / 原生确认26 | 先抽内联、模态/抽屉、两段式确认、下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `app/litevideo.html` | 8121 | 450.7 | 80 | 按钮56 / 输入22 / 下拉3 / 上传4 / 弹层38 | 先抽内联、上传区、模态/抽屉、下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `app/generation-workspace.html` | 5671 | 347.2 | 44 | 按钮31 / 输入4 / 下拉1 / 原生确认14 | 先抽内联、两段式确认、按钮主次/图标 | 重 |
| `online.html` | 2432 | 164.3 | 74 | 按钮33 / 输入2 / 下拉6 / 上传3 / 弹层215 / 原生确认8 | 先抽内联、上传区、模态/抽屉、两段式确认、下拉/分段、按钮主次/图标 | 重 |

## B6 画布族（引擎逻辑不动，换容器与样式）

| 页面 | 行 | KB | 内联 | 主要控件 | 迁移重点 | 档位 |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `canvas.html` | 501 | 45.7 | 8 | 按钮108 / 输入10 / 下拉3 / 上传2 / 弹层16 | 模态/抽屉、下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `smart-canvas.html` | 479 | 42.0 | 22 | 按钮108 / 输入14 / 下拉5 / 上传2 / 弹层8 | 先抽内联、模态/抽屉、下拉/分段、输入/参数、按钮主次/图标 | 重 |
| `canvas-list.html` | 140 | 8.4 | 1 | 按钮14 / 输入2 | 基础控件对齐 | 轻 |
| `asset-manager.html` | 62 | 3.3 | 1 | 输入1 | 基础控件对齐 | 轻 |

## 2. 不纳入本轮迁移的页面

- `app/persona-island.html`（7 行 / 0.2 KB）
- `app/zimage.html`（11 行 / 0.3 KB）
- `content-preview-demo.html`（33 行 / 3.6 KB）
- `test-random-plan.html`（159 行 / 9.3 KB）
- `index.html`（1982 行 / 101.7 KB）
- `app/ui-kit-preview.html`（3464 行 / 561.1 KB）
- `index.html` 是 iframe 外壳，只维护入口与帧契约，不迁内部控件。
- `ui-kit-preview.html` 是组件原型与对照页，本身就是共享层的展示载体。

## 3. 逐页固定动作（每页走完才算迁完）

1. **先抽内联**：标签上写死的颜色/尺寸/间距先抽成类或 token，再换组件；内联优先级最高，不抽会压掉新皮肤。
2. **换类名与接线**：旧私有类换成 `.ui-*`；min/max/step/单位/选项/回调走配置；业务文案、布局、回调留在页面。
3. **核对私有覆盖**：`studio-controls.css`、`tool-ui.css` 等旧兼容规则逐条比对，被新皮肤取代的删除，作用域限定的微调保留。
4. **实测三档**：深色 / 浅色 / 760px 窄窗；走一遍上传 → 执行 → 进度 → 结果 → 清空；控制台无 error。
5. **九态核对**：默认、悬停、按下、选中、禁用、加载、聚焦、错误、空态；确认按钮宽高不变、不错位重叠、无横向溢出。
6. **同步版本**：改了共享 css/js 才重算 sha256 前 16 位，更新 `asset-versions.json` 与页面 `?v=`；只改页面文件不动共享哈希。
7. **出名单**：该页从 `check-ui-kit.whitelist.json` 移除，一次提交一页便于回滚。

## 4. 重点风险页提示

- **`skill-library.html`**：弹层 31 处、结构与其他页差异最大，放试点是为了尽早暴露问题；模态/抽屉与焦点返回要逐项测。
- **`api-settings.html`**：按钮 58、输入 23、原生确认 17、内联 47，参数密集；先抽内联与确认弹窗，再换控件。
- **`tts.html`**：内联 127、原生确认 26、按钮 56；状态点、情绪 chip 此前已打过补丁，迁移时保留业务语义。
- **`litevideo.html`**：8121 行、弹层 38；只换外壳与共享控件，轮询/队列等业务 JS 不动。
- **`canvas.html` / `smart-canvas.html`**：按钮各 108，节点壳走 `UIKit.nodeShell` 稳定接口；`canvas-color-tags.js` 已解耦 DOM，换壳前不要回退到直接读 `.node-head`。

## 5. 待核对的别名/重复页面

扫描发现同名或近名页面各两份，迁移前先确认是 iframe 别名、历史副本还是两套独立功能，避免重复迁移：

- `app/angle.html` ↔ `setting/angle.html`
- `online.html` ↔ `setting/online.html`
- `gpt-chat.html` ↔ `setting/gpt-chat.html`

## 6. 验收口径（每页 checklist）

- [ ] 引用 `studio-ui.css` + `ui-kit.css` + `ui-kit.js`，`?v=` 与 `asset-versions.json` 一致
- [ ] 有 `data-ui-kit="1"` / `class="ui-page"` 骨架；内联 `<style>` ≤ 200 行且不含被禁选择器重定义
- [ ] 顶栏/卡片/进度/Toast/弹窗/上传区来自共享层，外观与原型对照一致
- [ ] 深色 / 浅色 / 窄窗无溢出、错位；九态正常；交互前后盒子宽高不变
- [ ] 控制台无 error；全链路可走；业务逻辑（参数、能力禁用、账号隔离、历史加载）未改

## B2-4 共享层接入：tool-ui 七页（2026-11-30，第 3 轮）

**背景**：11-29 的 stash 事故让 `static/css/tool-ui.css` 那套设计（分栏 + 滑条 + 亮起式开关）被整体收起，恢复后这七页是 tool-ui 版，而 `ui-kit` 是另一套共享组件层。两套并存会出现「页面各写各的控件」。本轮不重排布局，只把共享层接进来，让行为层（Toast/确认/忙碌态）和状态样式统一，走通「tool-ui 落地 / ui-kit 管行为」的分工。

| 页面 | 接入前 | 本轮动作 |
| --- | --- | --- |
| `rmbg.html` | 3 `.ui-btn` / 3 `.ui-input` / 9 alert | 挂共享层，9 处改 Toast |
| `gaoqingxiufu.html` | 16 `.ui-btn` / 5 `.ui-input` / 9 alert | 挂共享层，9 处改 Toast |
| `kuotu.html` | 3 `.ui-btn` / 4 `.ui-input` / 4 alert | 挂共享层，4 处改 Toast |
| `angle.html` | 0 共享类 / 2 alert | 挂共享层，2 处改 Toast，另修 CSS |
| `klein.html` | 4 `.ui-btn` / 5 alert | 挂共享层，5 处改 Toast |
| `threeview.html` | 0 共享类 / 0 alert | 挂共享层（该页无 studio-ui.css，改挂 tool-ui.css 之前） |
| `watermark-removal.html` | 0 共享类 / 3 alert | 挂共享层，3 处改 Toast |

**为什么接入不会把 34px 的紧凑控件撑成 42px**：`ui-kit.css` 的 `.ui-btn { min-height: var(--ui-ctl-h) }` 特异性是 0,1,0，而 `tool-ui.css` 的 `.tool-page .ui-btn { height: 34px; min-height: 34px }` 是 0,2,0。后者在任何加载顺序下都赢，等于页面用「更具体的选择器」保留了工具页的密度，共享层只提供状态与动效。这是本轮的关键机制，动这两份 CSS 任一方的选择器特异性都会把按钮撑高。

**alert → Toast 的映射规则**（32 处，`threeview` 本身没有弹窗）：

- 含「失败 / 无法 / 未加载 / 刷新页面 / Error / 异常」→ `{ type: 'error' }`；含「已清理 / 扫描完成 / 成功」→ `{ type: 'ok' }`；含「请…」的校验提示 → `{ type: 'info' }`；非字面量表达式（多为 catch 里的 `e.message`）→ `error`。其中 rmbg 的「没有找到失效图片 / 未找到本地图片」按提示归到 `info`，不用红色。
- `return alert(X)` 一律改写成 `{ UIKit.toast(X, …); return; }`——保留「提前退出」语义，且不让语句返回 Toast 元素（有调用方会拿返回值判真假）。
- 交互不变：仍是即时提示，不引入 confirm；按钮宽高不变。

**两个踩到的坑（后面别再犯）**：

1. `UIKit.toast(msg, o)` 第二参是**对象**，写成 `UIKit.toast(msg, 'error')` 会把字符串当 o，`o.type` 取不到，于是全部渲染成中性样式（类名没有 `ui-toast--error`）。正确写法 `UIKit.toast(msg, { type: 'error' })`。
2. `angle.html` 的内联样式里有一行重复选择器 `body.studio-theme-dark .masonry-item img {` 出现两次，导致该块尾部 4 条暗色规则被浏览器整段丢弃（括号差 1）。删掉重复行后括号平衡，暗色规则才生效——这是回退前就存在的老问题，顺手修了。

**实测（127.0.0.1:7000）**：

- 七页均 `ui-kit.css` 加载成功、`window.UIKit` 为 object；`UIKit.toast` 三种类型类名与指示点配色正确。
- 盒子尺寸零变化：gaoqingxiufu 16 个 `.ui-btn` 仍 `68/20/20/65 × 34`，5 个 `.ui-input` 仍 `23/34`（textarea `48/70`）；rmbg、kuotu 的 3 个按钮仍 `65 × 34`。
- 七页横向溢出 0；内联脚本 `node --check` 全通过，`<style>` 括号全平衡。
- 行为链路实测：watermark-removal 直接调 `handleRender()`（未上传）→ 弹出 `请先上传至少一张图片` 的 `ui-toast`，无原生对话框。
- 全局名不冲突：页面原有 `window.StudioConfirm`（`js/ui-confirm.js`）与 `window.UIKit` 互不覆盖。

**仍未做（下一轮）**：`angle` / `watermark-removal` 两页仍是私有控件为主，还没换 `.ui-btn` / `.ui-input`（换完要逐页量尺寸）；`skill-library` 第 3 轮（弹层外壳 → `.ui-modal`、`.seg-tab` → `.ui-seg`、`.skill-toggle` → `.ui-switch`）；`scripts/check-ui-kit.mjs` 门禁仍缺位。

## B3-1 threeview.html 优化（2026-11-30）

**先否掉了两个看着合理、实际是改版的方案**：

1. 把 `#presetSeg` / `#stepsSeg` 换成 `.ui-seg`——查 `generation-options-panel.css` 发现这两个容器本来就有底槽：`.generation-options-segments { display:flex; gap:3px; padding:3px; border-radius:12px; background:var(--ui-soft) }`，选中态走 `button[aria-pressed=true]`。换成 `.ui-seg`（pill 槽 + `.active`）等于换一套圆角与选中语言，属于重绘不是收敛，放弃。
2. 把 `.gen-input` 换成 `.ui-input`——`.gen-input` 是下划线风格（`border-bottom` + focus 变亮），`.ui-input` 是填充软底块。换了会把这套生成系外观（多个页面共用）撕开，放弃。

**真正修掉的问题（有实测证据）**：`syncAll()` 每次都调 `renderPresetSeg()` / `renderStepsSeg()`，用 `innerHTML` 整体重建。实测点一下预设后：被点的按钮 `document.contains(btn) === false`，`document.activeElement` 变成 `BODY` —— 键盘用户点完就丢焦点，连续快速点击也可能点空。

改法：给两个段控加「选项签名缓存」（`seg.dataset.sig`），签名不变就只就地改 `aria-pressed`，不重建 DOM；只有切引擎导致预设表变化时才重建。签名把**徽标文案**也算进去（`key + ':' + badge`），否则键相同、文案不同时会留下旧标签。

**顺带补的无障碍**（零视觉变化）：

- 滑条 `#loraRange` 补 `aria-label="一致性强度"`，并让 `aria-valuetext` 跟数值双向同步（拖动与初始化都写）；数值显示仍是原来的 `.gen-slider-value` span，没换成 `<output>`——`output` 是 inline，会丢掉 `.gen-slider-value` 的 `min-width:52px` 右对齐，布局会飘。
- 两个段控容器补 `role="group"` + `aria-label`（视角预设 / 每张步数），让读屏能按组播报。

**实测（127.0.0.1:7000）**：

- 点预设：焦点仍在原按钮（`document.activeElement === btn`），按钮未被重建，`aria-pressed` 正确翻转。
- 点步数 6：焦点保住，五个分段尺寸前后均 `140 × 30`，横向溢出 0。
- 连点 6 次：按钮引用仍有效、`onclick` 未丢、状态只有一个 true。
- 切引擎：预设表按配置重建一次，`aria-pressed` 与摘要（`1024 × 1536 · 4 步 · 约 150 秒`）同步正确。
- 滑条拖到 1.2：显示值 `1.20`、`aria-valuetext` 同为 `1.20`。
- `threeview.ui.js` hash `070b202b22a674b3 → 7fde4d1c8d1fe099`，页面 `?v=` 与 `asset-versions.json`（242 条）已同步，`node --check` 通过。

**这套「段控签名缓存」是可复制模板**：凡是「参数变更后重建分段/标签 DOM」的页面都有同样的焦点丢失问题（`angle` 的快捷视角 chip、`klein` 的模式开关都是轻量实现，暂未发现重建；后续迁到 `skill-library` 的 `.seg-tab` 时同样要按签名缓存来写，别用 innerHTML 全量重绘）。

## 批次记录：2026-11-30 存量页并行接线 + 弹窗收口（6 路并行）

**执行方式**：文件级互斥切分，6 路 sub-agent 并行 + 主调度自做两包（种子页与画布族），一页一包、页内自测自验。全程**零 git 写操作**（未 commit / stash / checkout / restore / clean / reset），只做增量字节编辑；`static/css/*`、`static/modules/*`、`static/asset-versions.json` 一律不改，因此共享层四个哈希文末声明不变。

**统一接线口径**（每页 3 行，紧跟 `studio-ui.css` / `tool-ui.css` 之后、页面内联脚本之前）：

```html
<link rel="stylesheet" href="/static/css/ui-kit.css?v=78afe0a904fba1ad">
<script src="/static/modules/ui-kit.js?v=fd00e506c2d62f0f"></script>
```
外加 `<body data-ui-kit="1">`。`ui-kit.css` 全部规则挂在 `.ui-*` 选择器下，属纯 opt-in，对未使用 `.ui-*` 的页面零视觉影响，故可安全整站挂载。

**alert → toast 映射**：失败 / 异常 / `e.message` / 未加载 / 校验未通过 → `error`；成功 / 已保存 / 已复制 / 已创建 → `ok`；"请先…" / 未找到 / 无重复 → `info`。`return alert(X)` 改写为 `{ UIKit.toast(X, { type: '…' }); return; }`，提前返回语义原样保留。第二参数**一律对象字面量**，禁止 `UIKit.toast(msg, 'error')` 这种字符串形态。

### 一、本轮接线与改动清单

| 页面 | 改动 | alert 前→后 | 字节 前→后 |
|---|---|---|---|
| `static/app/2dstyle.html` | 接线 + 4 toast + 📷🎲→内联 SVG（种子页，定配方） | 4 → 4（info×2 / error×2） | → 26280 |
| `static/app/cgstyle.html` | 接线 + 4 toast + 📷(30px)🎲(12px)→SVG | 4 → 4（info×2 / error×2） | 25610 → 26784 |
| `static/app/textmatting.html` | 接线 + 3 toast + 📷→SVG | 3 → 3（info×2 / error×1） | 20603 → 21199 |
| `static/app/promptgen.html` | 接线 + 5 toast + 🖼️🎲→SVG | 5 → 5（info×3 / error×2） | 34059 → 35095 |
| `static/app/poster.html` | 接线 + 4 toast | 4 → 4（info×2 / error×2） | 38902 → 39168 |
| `static/app/training.html` | 接线 | 0 | 7660 → 7828 |
| `static/app/chat-gen.html` | 接线 + 空态 ✶(28×28)与发送 ↑→SVG | 0 | 19700 → 20527 |
| `static/app/studio-chat.html` | 接线 + 发送 ↑→SVG | 0 | 10071 → 10434 |
| `static/app/generation-dashboard.html` | 接线 | 0 | 4107 → 4265 |
| `static/app/yichuwuti.html` | 接线 + 3 toast（2 处带提前 return） | 3 → 3（info×2 / error×1） | → 51232 |
| `static/app/texture-repaint.html` | 接线 | 0 | → 55786 |
| `static/app/rodin3d.html` | 接线 | 0 | → 62755 |
| `static/app/tts.html` | 接线 + 26 toast | 26 → 26（error×12 / info×10 / ok×4） | 287703 → 288499 |
| `static/app/generation-workspace.html` | 接线 + 14 toast + 1 处 `onError: alert`→toast | 15 → 15（error×12 / info×2 / ok×1） | 355532 → 356091 |
| `static/app/litevideo.html` | 接线（仅 3 行） | 0 | 461546 → 461706 |
| `static/canvas.html` | 补 `ui-kit.css`（原有 js）+ data 属性 | 0 | 46721 → 46881 |
| `static/smart-canvas.html` | 接线 | 0 | 42985 → 43145 |
| `static/canvas-list.html` | 接线 | 0 | 8660 → 8820 |
| `static/asset-manager.html` | 接线 | 0 | 3396 → 3556 |
| `static/gpt-chat.html`（根） | 接线 | 0 | 38219 → 38379 |
| `static/game-workbench.html` | 接线 | 0 | 19807 → 19967 |
| `static/online.html` | 接线 + 8 toast | 8 → 8（info×5 / error×3 / ok×1） | 168251 → 168612 |
| `static/setting/cli-settings.html` | 接线 | 0 | 11869 → 12037 |
| `static/setting/mcp-settings.html` | 接线 | 0 | 11692 → 11860 |
| `static/setting/random-panel.html` | 接线 + 🎲与 4 个 `.source-icon`(👤🎨⚙️🎯)→SVG | 0 | 16276 → 18625 |
| `static/setting/gpt-chat.html` | 接线 | 0 | 47972 → 48140 |
| `static/setting/online.html` | 接线 + 4 toast + 3 个 ✎ 编辑按钮→SVG | 4 → 4（info×2 / error×2） | 44566 → 45690 |
| `static/setting/wildcard-settings.html` | 接线 + 🎲→SVG + 1 处预存语法修复 | 0 | 28702 → 29205 |
| `static/setting/api-settings.html` | 接线 + 17 toast | 17 → 17（info×11 / error×5 / ok×1） | 222095 → 222667 |
| `static/setting/comfyui-settings.html` | 接线 + 12 toast | 12 → 12（error×10 / info×2） | 123825 → 124291 |
| `static/setting/angle.html` | 接线 + 2 toast | 2 → 2（info×1 / error×1） | 61811 → 62028 |

合计：**30 页改动**，alert 全站归零（累计消灭 76 处原生 `alert`），其中 24 页为存量大页首次接入共享层。

### 二、实测口径与结果

服务 `http://127.0.0.1:7000`（`python main.py` pid 50036，`NoCacheStaticFiles`）。每页独立无头 Playwright（chromium `channel="msedge"`，本机 Edge 158.0.4370.45）访问宿主 localhost——**共享内置浏览器本轮不可用**（浏览器 VM 连不到宿主 7000 端口，`ERR_CONNECTION_REFUSED` 后 session 进入 `BU_SESSION_STALE` 无 active page），改用每 agent 独立进程后获得真正并行实测能力。

- **静态校验**：`verify_inline.py` 对 31 个改动页 **31/31 `ok: true`、ALL_OK**（内联脚本 `node --check` + `<style>` 括号配平 + `?v=` 与实际文件 sha256 前 16 位一致 + `asset-versions.json` 登记核对）。
- **运行时实测**：所有页面在 **1277 / 900 / 600** 三档宽度下 `documentElement.scrollWidth - clientWidth = 0`（零横向溢出）；浅色主题 `body bg = rgb(241, 238, 231)`、暗色 `rgb(20, 22, 28)`；`window.UIKit` 为 object、`topicProbe.ok = true`、`nAlert = 0`；过滤既有 401/404 资源噪声后 `realErrors = []`。
- **尺寸不回归抽查**：`poster`/`chat-gen`/`studio-chat` 的图标位 `offsetHeight` 前后一致（`.ico` 64/54/64、`#send` 44/37/44 与 36/31/36）；`random-panel` 的 🎲 32×30、`h1` 1481×30 不变；`wildcard` `h1` 406×33 不变；`setting/online` 的 `edit` 按钮 `offsetHeight` 仍 24（`rect` 20 是全局 body 缩放 0.85 所致，与改前同为 24 逻辑高度）。
- 截图留档在 agent 工作区 `ui-audit\`（`shots\` 子目录按页分深浅两版），仓库内不落任何图片。

### 三、顺带修掉的 3 处预存缺陷

1. **`static/setting/wildcard-settings.html` 内联主题 IIFE 缺闭合 `}`** —— 会话前备份原件 `node --check` 即失败（`catch(e){})();` 少一层）。按兄弟页（`cli-settings` / `mcp-settings`）同款形态补为 `catch(e){}})();`，属语法补全，不改业务分支。
2. **`static/app/generation-workspace.html` 的 `onError: alert`（原 L5081）** —— 接线时直接替换会把 `alert` 的返回值（`undefined`）交给回调调用方。核对 `static/modules/chat-conversations.js` 确认 `onError(error.message)` 传字符串，改为 `onError: msg => UIKit.toast(msg, { type: 'error' }), escapeChat,`，两参语义对齐。
3. **`static/setting/online.html` 三个 `✎` 编辑按钮仍为字符图标** —— 换 12px 内联铅笔 SVG（`aria-hidden="true"`、`vertical-align:middle` 防撑行），按钮 `h-6`(24px) 逻辑高度不变。

### 四、发现但未修（留后续专项）

- **`static/app/poster.html` 2 条既有 console error**：`加载布局失败 / 加载风格失败: Cannot set properties of null (setting 'textContent')`，根因是 JS 引用不存在的 `#layoutCount` / `#styleCount`。已用路由拦截把改前 HTML 在内存里复现，确认**非本轮引入**；属业务 JS 缺陷，本轮未动。
- **`static/app/skill-library.html` L1757** `if (!confirm('删除书桌文件 …')) return;` 仍是原生 `confirm`：同步语义 + 破坏性操作，换 `.ui-modal` 需改销毁流程，留 B4 专项。
- **剩余 `prompt`（业务输入框，按要求保留）**：`tts.html` 4 处、`setting/api-settings.html` 2 处（复制地址 / 设备备注）、`setting/comfyui-settings.html` 1 处（重命名输入名）、`skill-library.html` 1 处（技能名）。
- **`static/app/ui-kit-preview.html` 的 11 处 `confirm`** 为原型页自测按钮，不迁。
- **保留的 emoji（有业务语义，非图标位）**：`tts` 情绪菜单 6 个分区标题、`comfyui-settings` 节点类型表 19 个图标字符（⚙📦⚡✎🖼💾👁 与 ✓✗）、`api-settings` 的 ✓/⚠ 状态前缀、`generation-workspace` 的 ✓/○ 与 📦、`poster` 的 8 个分类 emoji、`wildcard-settings` 的 ✓/⚠ 状态文案、`chat-gen` 的 ⚠/✓ 前缀。

### 五、未接线页面（6/46）与理由

| 页面 | 状态 |
|---|---|
| `static/login.html` | **已回退**：字体永不 load 导致无头截图超时，零 `alert`、独立视觉，挂载无可验证收益反而增加加载项，故撤回 3 行改动与 body 属性（净零变化）。 |
| `static/index.html` | iframe 外壳，明确不迁。 |
| `static/app/ui-kit-preview.html` | 共享层原型页，不迁。 |
| `static/canvas.sync-conflict-20261103-004014-LLY4PON.html` | 同步冲突副本，忽略。 |
| `static/content-preview-demo.html` | 演示页，供预览内嵌，无弹窗、未派单。 |
| `static/test-random-plan.html` | 随机计划调试页，零弹窗、未派单。 |
| `static/app/persona-island.html` | 业务独立、零弹窗，留 B3 轻量簇。 |
| `static/app/zimage.html` | 同上，留 B3。 |

> 注：`static/app/litevideo.html` 属 B5 重页，业务 JS 一行未动，只补 3 行接线，故已列入本批（461546 → 461706）。

### 六、共享层哈希（本批未改，故无重算）

| 文件 | sha256 前 16 位 |
|---|---|
| `static/css/ui-kit.css` | `78afe0a904fba1ad` |
| `static/modules/ui-kit.js` | `fd00e506c2d62f0f` |
| `static/css/studio-ui.css` | `2d5f4ebac05c9798` |
| `static/css/tool-ui.css` | `89995590acfdb8e3` |
| `static/css/image-tools-batch.css` | `c89d28bf1d1df18c` |

所有页面 `?v=` 与实体文件一致，`asset-versions.json` 保持 242 条未变。

### 七、工具侧修正（仓库外的校验脚本）

`verify_inline.py` 对 `static/online.html` 曾长期误报「内联脚本 #1 SyntaxError」：它把内联 JS 写临时文件时用 `open(fp,'w',encoding='utf-8')`，Windows 文本模式把源码里的 CRLF 二次转换成 `\r\r\n`，打断了 `buildCardInner` 模板（L2018–2020）的反斜杠续行。已定位并修正为 `open(fp,'w',encoding='utf-8', newline='')`；修正后 `static/online.html` 与其余 30 页一并 ALL_OK，且未改动仓库内任何字节。同一脚本另补了 `<script type="importmap">` / `application/json` 的排除规则（`angle.html` 的导入映射此前被误当 JS 校验）。

## 批次记录：2026-11-30 第二批 · 遗留缺陷收口 + B3 补页

承接上一批次的三项遗留，本批并行推进，仍**零 git 写操作**、共享层五个文件一字未改（哈希与上一批次完全一致）。

### 一、`static/app/poster.html`：两条既有 console error 关闭

- **现象**：加载时控制台 `加载布局失败: Cannot set properties of null (setting 'textContent')` + 同型 `加载风格失败`。
- **根因**：L359 / L370 对 `document.getElementById('layoutCount')` / `('styleCount')` 直接赋 `textContent`，而**全仓库只有 poster.html 自己引用这两个 id，没有任何元素或模块注入它们**（已全仓 grep 确认）。
- **改法（仅 2 行，零视觉变化）**：改为存在性判断 `const layoutCountEl = document.getElementById('layoutCount'); if (layoutCountEl) layoutCountEl.textContent = LAYOUTS.length;`，`styleCount` 同型。不新增可见计数元素、不重排布局、`renderLayouts()` / `renderStyles()` 保留。
- **验证**：
  - 用改前备份字节经 `route.fulfill` 注入内存复现，两条 error 堆栈分别落在 L359 / L370，确认根因唯一；
  - 改后过滤噪声 `realErrors = []`（原始 error 列表亦为空），分类遍历阶段 `console_errors = []`；
  - 列表渲染对照接口：`/api/poster/layouts` 返回 **100**，8 个分类卡片合计 **100**（12/13/13/13/13/12/12/12），默认分类可见 12 张；`/api/poster/styles` 返回 **0**，风格卡片 **0**（接口本身空数组，是数据状态不是缺陷）；
  - 尺寸成对对照（1277×900 浅色）：`.container-box` offH=1034/offW=1440、`#categoryBar` offH=105、`#inputPrompt` offH=96 改前改后**完全一致**；`#layoutGrid` offH 24→629 是修复后恢复渲染 12 张卡片所致（宽度、x/y 不变，属功能恢复）；
  - 三档 `overflowX=0`，浅色 `body` = `rgb(241, 238, 231)`，`UIKit` object、toast 探针 ok；
  - 静态保全：`UIKit.toast(` 4=4、分类 emoji 9=9、共享层引用各 1=1；
  - 字节 **39168 → 39277（+109）**，改后 sha256 前 16 位 `6db47479a4e57a8e`；`verify_inline.py` `ok:true` + ALL_OK。
- **遗留**：`/api/poster/styles` 空数组属后端/种子数据状态，与本轮无关。

### 二、`static/app/skill-library.html`：删除书桌文件的原生 confirm → 共享弹层

- **口径**：小操作两段式、**只有破坏性操作才确认弹层**。删除书桌文件属破坏性，保留确认，但换共享层 `UIKit.confirm(o) -> Promise<boolean>`（桌面端原生 `<dialog class="ui-modal">`，触屏自动切底部抽屉）。
- **改动（仅 L1757 一行）**：
  - 前：`if (!confirm('删除书桌文件 ' + item.name + '？')) return;`
  - 后：`if (!(await UIKit.confirm({ title: '删除书桌文件', body: item.name + '？', okText: '删除' }))) return;`
  - `remove.onclick` 本就是 `async`；`disabled=true` → `api(DELETE)` → `refreshFiles()` → `catch→showToast` → `finally disabled=false` 流程顺序未动；L2239 创建技能的 `window.prompt` 保持不动。
- **验证（Playwright + 网络层 mock，未删真实数据）**：
  - 点删除 → `<dialog class="ui-modal">` `open=true`，焦点在 `.ui-btn-primary`，标题「删除书桌文件」、正文带文件名；
  - 按 Esc / 点「取消」→ Promise 返回 `false`，弹层从 DOM 移除，**0 次 DELETE**；
  - 点「删除」→ 抓到 `DELETE /api/packs/personas/__audit_p/desk/files/__audit_tmp.txt`（路由 fulfill 200 未触真实接口），随后 `refreshFiles()` 再发 GET（1→2），`finally` 后按钮 `disabled === false`；
  - 尺寸不回归：删除按钮 `42×42`、rect `(180.53, 694.63, 42, 42)`，行内其它按钮高 32、icon-btn 总数 13，改前改后完全一致；
  - 三档 `overflowX=0`、浅色 `rgb(241, 238, 231)`、`realErrors` 前后均 `[]`；
  - 字节 **133223 → 133270（+47）**，行数不变；`verify_inline.py` `ok:true` + ALL_OK，`confirm( ) remaining` 警告归零（该页仅余 `prompt( ) remaining: 1`）。
- **如实说明**：kit 的桌面端 `confirm` 用原生 `<dialog>.showModal()`，**不写显式 `aria-modal` 属性**（模态语义由 `open=true` 与原生 dialog 承担；只有 sheet 分支与 div 型遮罩写该属性），这是共享层既有基线，本批未改 `ui-kit.js`。

### 三、B3 补页：`content-preview-demo.html` 与 `test-random-plan.html` 接线

| 文件 | 改动 | 字节 前→后 |
|---|---|---|
| `static/content-preview-demo.html` | 接线（`content-preview.css` 之后、内联 `<style>` 之前）+ `data-ui-kit="1"` | 3646 → **3804（+158）** |
| `static/test-random-plan.html` | 接线（`studio-ui.css` 之后）+ `data-ui-kit="1"` + `<h1>` 装饰 🎲 → 18px 内联 SVG | 9488 → **10127（+639）** |

- 两页零 `alert`/`confirm`/`prompt`，未凭空加 toast。
- **h1 图标经验**：`vertical-align:middle` 单独用会被 Tailwind preflight 的 `svg{display:block}` 撑成两行（h1 offH 36→54、rect +15.31，已否决）；必须同时写 `display:inline-block;width:18px;height:18px;vertical-align:middle`——3 档宽度 × 深/浅色 6 组实测 `dH=0 / dRect=0 / dW=0`，h1 文本「随机方案测试」不变。**Textarea placeholder 与使用说明正文里的 🎲、→ 属文本内容，保留。**
- 验证：`verify_inline.py` 两文件 `ok:true` + ALL_OK（`?v` 哈希核对通过）；三档 `overflowX=0`；plan 浅色 `rgb(241, 238, 231)`；`UIKit` object、toast 实调后 `.ui-toast` 节点 0→1；`realErrors` 前后均 `[]`；demo `#examples article` 12→12 张全部有内容；plan `#randomPromptContainer` 内 1 个 `.random-prompt-trigger`（带骰子 SVG），`typeof RandomPrompt === 'object'`（**注意它是全局词法绑定，`window.RandomPrompt` 为 undefined，属既有实现，不是缺陷**）；h1 / `.prompt-row` / `#randomPromptContainer` 三档尺寸前后一致。
- demo 的 `body` 背景是它自带的 `#f3f4f6`（`rgb(243,244,246)`），调色板写在内联 `<style>`，按约束未改——`rgb(241,238,231)` 口径只对 `studio-ui` 体系的页面成立。

### 四、`app/persona-island.html`、`app/zimage.html` 结论更正：跳转壳页，不接线

上一批次「留 B3」的判断已更正——这两页**没有 UI**，纯 `location.replace` 壳：

- `static/app/persona-island.html`（166 字节，6 行）：`location.replace('/static/app/skill-library.html')`，标题写作「技能库」；
- `static/app/zimage.html`（333 字节，10 行）：`location.replace('/static/app/generation-workspace.html' + location.search + location.hash)`，另有 `<a>` 兜底链接。

两者都不加载任何样式/脚本，挂 `ui-kit` 既无收益也无法验证（无 UI 可测），因此**归入「不纳入迁移」**。它们指向的目标页本身已完整接线（`skill-library.html`、`generation-workspace.html` 均 `ui-kit.css/js + data-ui-kit`；后者 `body id="zimagePage"`，说明 zimage 业务已合并进生成工作区）。

### 五、全站现状（2026-11-30 第二批收口后）

| 指标 | 数值 |
|---|---|
| HTML 页面总数 | 46 |
| 已接线（`ui-kit.css` + `ui-kit.js` + `data-ui-kit="1"`） | **42** |
| 未接线 | **4**：`index.html`（iframe 外壳，不迁）、`login.html`（已回退，见下）、`app/persona-island.html` 与 `app/zimage.html`（跳转壳，不迁） |
| 原生 `alert` | **0**（全站） |
| 原生 `confirm` | **0**（`skill-library` 已换 `UIKit.confirm`；`ui-kit-preview` 中的 `confirm(` 全是 `UIKit.confirm()` 调用与文档文本，非原生调用） |
| 原生 `prompt` | **8**：`tts.html` 4、`setting/api-settings.html` 2、`setting/comfyui-settings.html` 1、`app/skill-library.html` 1（均为业务输入框，保留） |
| 共享层哈希 | `ui-kit.css 78afe0a904fba1ad`(83875 B)、`ui-kit.js fd00e506c2d62f0f`(51170 B)、`studio-ui.css 2d5f4ebac05c9798`(27618 B)、`tool-ui.css 89995590acfdb8e3`(6712 B)、`image-tools-batch.css c89d28bf1d1df18c`(5313 B)、`asset-versions.json f9cd6dc1a0374b51`(14681 B，242 条) |

### 六、两条口径补充（本轮实测确认，后续批次直接沿用）

1. **浅色主题的测法**：站点默认 dark（`STUDIO_DEFAULT_THEME='dark'`，`html` 与 `body` 各带一份 `studio-theme-dark theme-dark`）。**只移除 class 不会变浅**（body 自己那层还在，实测仍 `rgb(20,22,28)`）；正确做法是注入真实偏好——`localStorage.setItem('studio_theme','light')`（部分页同时看 `canvas_theme`）后重新加载，实测 `body` = `rgb(241, 238, 231)`。
2. **URL 路由**：`/online.html`、`/login.html` 走根路由返回 **404**，正确地址是 `/static/online.html`、`/static/login.html`；设置页目录是 `static/setting/`（**单数**，不是 settings）。此前报告里「`/online.html` 404」均因此产生，**属路由前缀问题，不是页面缺陷，本轮未改任何路由/业务**。

## 批次记录：2026-11-30 第三批 · 控件收敛 + prompt 收口 + 门禁固化 + sidecar 诊断

四个工作包并行推进，文件级互斥；共享层五个文件一字未改（哈希与上批一致），全程零 git 写操作。

### 一、skill-library 第 3 轮控件收敛（`static/app/skill-library.html`）

**先更正一个数字**：本页表单控件实际是 **18 个**（input 7 / textarea 5 / select 6，含 JS 动态创建的），不是此前口头估的「100+」，所以「试点→扩散」按区块做，量级可控。控件分布：`.seg-tab` 3（顶栏 `role="tablist"`）、`.skill-toggle` 2（**都是 JS `createElement('button')`**，L1287 / L1478）、`document.createElement('dialog')` 6（class 均 `skill-rule-editor`，页面无字面 `<dialog>`）。

| 步骤 | 结果 | 关键实测 |
|---|---|---|
| ① `.seg-tab` → `.ui-seg` | **整步回退** | 容器 200 → 143.16、按钮 95×32 → 67.58×34、svg 塌陷、文字换行；根因：共享层 34px 高 / 12px 图标 / 14px 内边距 与旧 32/14/16 不一致，且 `.ui-seg` 内没有 svg 尺寸规则。要达标必须改页面 CSS 或共享层，按禁令回退（与 `threeview` 段控同口径：有底槽不换） |
| ② `.skill-toggle` → `.ui-switch` | **整步回退** | 34×20 → 32×18（超 ±1px），且裸 `button` 形态丢失 track/thumb 皮肤（`theme.js` 注入的 `studio-controls.css` 给 32×18，外观退回 UA 灰面 + 原生边框）。要达标需补 `input + .track + .thumb` 结构或 CSS |
| ③ 6 个 dialog → `.ui-modal` | **7 个迁移 / 1 个单块回退 / 1 个例外** | 迁移 createChar、createSkill、party、upgrade、rosterDetails、roleProfile、imagePreview，功能回归 **19 项 PASS**；`pickerDialog` 回退（id 级 620px + padding/border 致双框）；`skillStudio` 全屏编辑器列为例外未包 card |
| ④ 表单控件试点 + 扩散 | **保留 8 个 / 回退 2 个** | 试点「新建技能」通过（输入 +1px、textarea −3px，均在 ±4px）；扩散保留 createSkill 输入/多行、createChar 输入/多行/两 select、party need、搜索框；组队两枚裸 select 20 → 42px（**+22**，超 ±4px 口径）回退 |
| ⑤ 原生 `prompt` → `askText` | **完成** | 18 项回归 PASS：Esc/取消/遮罩零请求，确定/Enter/空串走创建流程，焦点落输入框并全选 |

**终验**：`verify_inline` ALL_OK、`prompt(` 归零、三档 1277/900/600 `overflowX=0`、浅色 `rgb(241,238,231)`、`realErrors` 前后均 `[]`、干净态 **35 枚按钮**数量/分类/尺寸逐项一致、15 个控件无增删。
**字节**：133270 → **137523**；sha16 `1305d43a6fae29c8` → `95ee7df38bc39938`。

**必须拍板的三件事**（本轮按禁令一律未动 CSS）：① 是否允许改 `static/app/skill-library.css`（**页面自有 CSS，不是共享层**）——只有改了它，段控与开关才能真正收敛；② `pickerDialog` 的 id 级 620px 规则如何让位 `.ui-modal-card`；③ 组队两枚裸 select 是否接受共享层 42px 统一外壳（当前 20px，差 22px）。

### 二、剩余原生 `prompt` 收口（7/7 改，0 保留）

统一配方 `askText(o)`：`Promise<string|null>`，Enter/确定 → 输入值（**空串就返回空串**），取消 / Esc / 点遮罩 → **`null`**（对齐原生 `prompt` 语义，调用方 `if (!name) return` 不用改），打开时焦点落输入框并全选，关闭后焦点归还。配方逐字落入三页，各定义 1 次。

| 页面 | 处数 | 处理 |
|---|---|---|
| `static/app/tts.html` | 4 | 全部改（音色名 ×2、音色库目录、编辑备注） |
| `static/setting/api-settings.html` | 2 | 全部改（复制访问地址 → 预填 `value` 的输入弹层；设备备注 → 空串走清空） |
| `static/setting/comfyui-settings.html` | 1 | 改（**判定理由**：页内无名称合法性正则、无客户端去重，`if(!inputName)` 只挡空，非法/重名由服务端 POST 拒绝；`baseName` 走 `value`，`tr('comfy.namePrompt')` 文案保留） |

**实测**（Playwright + 网络层全 mock，零真实写入）：7 处均验证弹层 open、焦点落 input、Enter 提交写回原位置、Esc/取消 → `null` 且零请求/零列表/零表单改动、关闭后焦点归还；另专测「空串确定」走清空备注（PUT `{"note":""}`），没被当取消。三页三档 `overflowX` 前後均 0，深色 `rgb(20,22,28)` / 浅色 `rgb(241,238,231)` 一致，`realErrors` 前後 `[]`，控件数 81/74/15 不变。

**字节 / sha16**：`tts.html` 288499 → **291570**（`ad7bc29c73adf688` → `2b5f0af2f38d2383`）；`comfyui-settings.html` 124291 → **127293**（`99f631867a1f0c19` → `84210bd5f3a4f65f`）。

**异常记录（重要）**：本轮 `api-settings.html` 在改造期间被**另一个外部进程写入**（改的是凭据清理 / 火山字段 / `saveProviders` 等业务代码，不是本批内容），文件一度反复变动。当前快照 **227695 B / `e05d6c0dd08bbf88`** 已稳定，复核：`askText` 定义 1 次、调用 2 处、原生 `prompt` 0、`verify_inline` ALL_OK。B 包报告里的 227727 / `930e7db58935c6e8` 是那次并发写入之前的中间态，不作为最终数字。

**残留（共享模块，本轮未动）**：`static/modules/settings.js` L2071 仍有一处原生 `window.prompt('设备备注（最多60字）', ...)`。

### 三、门禁脚本固化

新增（仓库内，仅这两个文件，未动 CI / package.json / 任何 HTML 与共享层）：

- `scripts/check-ui-kit.mjs`（Node，纯标准库、不联网、不支持依赖）
- `scripts/ui-kit-whitelist.json`（白名单与脚本分离，便于评审）

四项检查 + 退出码非 0 即违规：① 全站 HTML 无原生 `alert`/`confirm`，`prompt` 走白名单；② emoji 白名单；③ 每个 `?v=` 与实体 sha256 前 16 位一致且在 `static/asset-versions.json` 登记（242 条基线）；④ 共享层五文件哈希与基线一致。

**当前基线实跑**（`node scripts/check-ui-kit.mjs`，退出码 **0**）：

```
[1] 原生弹窗 : 页面 46 · 命中 0（白名单 0）· 白名单条目 0
[2] emoji   : 页面 46 · 字符条目 92（白名单 92）· 白名单条目 92
[3] 引用一致性: css/js 引用 238 · 旧版日期戳引用 24 · 登记表 242 条（基线 242）
[4] 共享层哈希: 5/5 匹配
ALL_OK · 6 条 warning
```

6 条 warning 全是 `canvas-agent.css / canvas-agent.js / canvas-agent-state.js` 的 ref 与登记表 stale（文件被改过但没重跑 `asset-versions.mjs`），按口径只告警不打红。

**实现口径**：弹窗匹配用字符级状态机先遮掉单/双/反引号字符串、行/块注释、HTML 注释，只认调用形态并排除 `UIKit.`/`kit.`/`Studio.` 前缀与业务变量名（`const prompt`、`#prompt`、`prompt.value` 不计）；白名单用 `file + snippet` 匹配（`line` 仅提示、允许漂移），条目失效只报 stale；emoji 用 `\p{Extended_Pictographic}` + 补充 `✓ ✔ ○`，`ui-kit-preview.html` 整页豁免、`*sync-conflict*` 与 `*.pre-*.html` 不扫；检查 3 里「引用未登记」是 FAIL、哈希漂移/缺失/条数变动/旧日期戳版本是 WARN。

**红测自证**：临时目录注入 `alert(1)` + 未登记 🎉 → 退出码 1、两项 FAIL；字符串/注释/`UIKit.`/`kit.`/`Studio.`/`prompt` 变量名诱饵全部不误报；篡改共享层副本 → `[4] 4/5` +退出码 1。临时产物已清。

**声明过的边界**：`static/modules/*.js`、`static/js/*.js` 不在扫描范围，脚本文本头与 `--verbose` 都会打印 `[scope]` 说明，并点名 `modules/settings.js` 那处待办。挂 CI 的建议（本轮未做）：在现有 workflow 加一步 `node scripts/check-ui-kit.mjs`，与 `asset-versions.mjs --check` 并列，FAIL 即阻断。

### 四、sidecar 静态副本陈旧（只诊断，未改一行）

结论：**疑点成立**，副本是打包时的快照，不会随工作区自动更新。

| 对比 | 一致 | 源有副本无 | 副本有源无 | 同名不同哈希 |
|---|---|---|---|---|
| 源 `static/`（632 文件） vs `sidecar-server\app\static`（= `target\debug` 同一份，字节级完全相同） | 421 | 162 | 0 | **49** |
| 同上 vs `target\release\sidecar-server` | 411 | 162 | 0 | **59**（比 debug 再旧 10 个） |

- 49 个不一致经 CRLF/LF + BOM 归一化复测**全部仍是实质内容差异**（不是换行假阳性），且与工作区 `git status` 的 **49 个已修改文件集合一一对应**（双向差集 0）——即「工作区这批 UI 改动一个都没进包」。
- **页面级**：debug/sidecar 侧 **42 个 HTML** 与源不同（`app/` 24、`setting/` 9、根级 9；`app+setting` 33 个）；release 侧 **47 个**（app 27、setting 9、根级 11；app+setting 36 个）。副本没有缺任何正常业务页（162 个「源有副本无」里 100 张图、39 个 .bak、13 个 md、6 张测试图、3 个冲突副本都是打包规则主动剔除）。
- **机制**：`desktop/scripts/build-sidecar.mjs` L151 `copyFileSync` 字节拷贝、L155 先整目录擦除、L157 递归拷贝；入口 `build-installer.cmd:22`；`tauri.conf.json:32` 把 `sidecar-server` 当资源打包；运行时 `main.py:1187` 只服务副本自己的 `app/static`。`tauri build` 链路**不会自动重新装配** sidecar。
- 安装包走 release 快照；本机已装的 `G:\ArtCanvas` 更是**更早一代**（与源共享的 194 个文件里 97 个哈希不同，另含 295 个现行规则已剔除的遗留文件）。
- **唯一实质性遗漏**：未跟踪的 `static/app/skill-library.css`（57163 B，`skill-library.html` L16 引用）**没进副本**——装包后技能库会缺这 57KB 样式。这条与本轮控件收敛直接相关，优先级最高。
- 建议（未落地）：**A（推荐）** 打包前先跑 `asset-versions.mjs` 刷新版本号，装配后做「源 → 副本」哈希自检并挂到 `beforeBuildCommand`；B dev 期用环境变量让 sidecar 指向仓库 `static`；C 长期消除内置副本、统一清单校验加载。风险：镜像前要确认 `static/` 内没有 sidecar 专属补丁（本次未发现）；陈旧不止 static，副本 `main.py` 哈希也与源不同；勿手改 `target/` 产物。

### 五、顺手修掉：`generation-workspace.html` 两条死链

`chat-preset-guide.css` / `chat-preset-guide.js` 在当前分支**已不存在**（git 历史里有、现无），但 `generation-workspace.html` L4155–4156 仍引用，每次加载白打 **2 个 404**。页面代码用的是 `window.ChatPresetGuide?.mount/annotate/missing/showMissing`（可选链，静默降级），删引用不会崩。

- 改动：删掉这两行引用（`generation-workspace.html` 字节 356091 → **355911**，sha16 `b15ff2e184e2aabe`）。
- 实测：4xx 请求 **3 → 1**（只剩 `/api/loras/scan` 的 400，属 ComfyUI 未启动的服务端环境问题）、`realErrors=[]`、三档以外 1277 下 `overflowX=0`、浅色 `rgb(241,238,231)`、`verify_inline` ALL_OK。
- 附带结论：该「预设引导」功能在页面上**一直是静默关闭**（`window.ChatPresetGuide` 始终 undefined）。要恢复，得从 git 历史把这套模块找回来；这条需要拍板。

### 六、本批收口后的全站现状

| 指标 | 数值 |
|---|---|
| HTML 页面 / 已接线 / 未接线 | 46 / **42** / 4（`index`、`login`、`persona-island`、`zimage`，理由见上两批） |
| 原生 `alert` / `confirm` / `prompt`（HTML 页） | **0 / 0 / 0** |
| 门禁 `[1]` 命中 | 0（白名单条目 0） |
| emoji 白名单 | 92 条（全命中） |
| 登记表 | 242 条，与基线一致 |
| 共享层哈希 | `ui-kit.css 78afe0a904fba1ad`(83875)、`ui-kit.js fd00e506c2d62f0f`(51170)、`studio-ui.css 2d5f4ebac05c9798`(27618)、`tool-ui.css 89995590acfdb8e3`(6712)、`image-tools-batch.css c89d28bf1d1df18c`(5313)、`asset-versions.json f9cd6dc1a0374b51`(14681) —— **全部与基线一致** |

> 注：用粗正则扫 `confirm(` 会在 `ui-kit-preview.html` 命中 3 处，但那是 `<code>UIKit.confirm()</code>` 与说明文字里的 `confirm()`；门禁用状态机遮字符串/注释 + 排除前缀，判定为 **0**，以门禁为准。

## 批次记录：2026-11-30 第四批 · 共享层串行 + 打包链路 + 回退事故复盘

本批按「全部放行、依次推进」执行：① skill-library 页 CSS 全收敛 → ② 共享层串行（settings.js 原生 `prompt` 收口、`asset-versions` 全站同步、门禁扫描范围扩到 JS）→ ③ 打包链路（装配侧车副本、哈希自检、挂钩子、ChatPresetGuide 存废）。共享层三件套（`ui-kit.css` / `studio-ui.css` / `tool-ui.css`）全程未改，哈希与基线一致。全程零 git 写操作。

### 一、skill-library 全收敛（`static/app/skill-library.html` + 页面自有 `static/app/skill-library.css`）

页面自有 CSS 获授权修改（内联覆盖，不动共享层），四处此前的「回退」全部做通，实测均 ≤ ±1px：

| 项 | 改动 | 实测 |
|---|---|---|
| `.seg-tab` → `.ui-seg` | 容器 40×200 不变；页面 CSS 把共享层 `.ui-seg` 的 34px 高、12px 图标、14px 内边距覆盖回 32 高 / `padding:0 16px` / svg 15px | 按钮 32×95 前后一致，`aria-pressed` 选中态保留 |
| `.skill-toggle` → `.ui-switch` | 两处是 JS `createElement('button')`（L1287 / L1478），页面 CSS 以 `.skill-slot > .ui-switch` / `.memory-auto > .ui-switch` 补 track/thumb 皮肤（未选中软底 + 1px 边线、选中绿轨 `rgb(59,156,122)`、滑块 14×14） | 34×20 一致；点首枚开关 `aria-checked` `true→false` 触发 1 次 `PUT /api/packs/personas/__audit_p` |
| `pickerDialog` 双框 → 单框 | `#pickerDialog{width:min(620px,calc(100% - 28px));padding:0;border:0;background:transparent}`，内层加 `.ui-modal-card` | dialog `86×620`、卡片 `620×86` 单框，head/body/foot 就位 |
| 6 个 select 统一 42px | 收敛到共享 `.ui-select` 基线 | `savedParty`/`partyMode` 可见 20→42，两个 hidden select 42，另两个不回归；一页无两套高度 |

旧规则退役：`.seg-tabs`、`.seg-tab`（svg / `aria-pressed`）、`.skill-toggle` 系列、`#pickerDialog` 560 宽旧规则全部改名或删除；运行时源码 grep `seg-tabs|seg-tab|skill-toggle` **0 匹配**（仅 `tests/test_detail_tabs.cjs:84` 断言同步改为 `ui-switch`，其余命中在 docs / artifacts / scratch / 侧车副本 / preview 归档串，非运行时）。

终验：`verify_inline` ALL_OK；三档 `overflowX=0`；浅色 `rgb(241,238,231)`；`realErrors` 前后均 `[]`；干净态 35 按钮 / 15 控件逐项一致；8 个弹窗开关焦点 Esc 零副作用。

**字节**：`skill-library.html` 133270 → **137684**（`11b22d275ab386e2`）；`skill-library.css` 57163 → **57340**（`d3d9b1ffb7751934`），HTML L16 的 `?v=` 已对上。

已知既有失败（非本轮引入）：`tests/test_detail_tabs.cjs:57` 断言在内联源码里找已外置的 `.equipment-grid` 规则。

### 二、settings.js 原生 `prompt` 收口（含自包含皮肤）

- 全站唯一引用处 `static/index.html:1360`；目标是设置面板「共享与用户」里设备「备注」按钮，下游 **POST** `/api/lan/clients`（载荷 `{ip, note}`，note ≤60 字，空串即清空；后端 `core/lan_sharing.py:383`）。
- 模块作用域新增 `const askText = function(o){…}`（顶层 const 不挂 window，`window.askText === undefined`）：确定 / Enter → 值（**空串返回空串**），取消 / Esc / 遮罩 → `null`，打开时焦点落 input 并全选，关闭归还焦点，`maxlength` 透传 60。
- 调用点改为 `await askText({title:'设备备注（最多60字）', value:item?.note||'', maxlength:60})`，`if (note === null) return;` 提前返回语义原样保留。
- 第一次交付的弹层「直角黑块、无遮罩」——根因是 `index.html` 外壳未挂 `ui-kit.css`，`.ui-modal` 只有类名没有样式。追加自包含皮肤：`SU_ASK_STYLE_ID='su-ask-text-style'` + `ensureSuAskStyle()` 一次性注入唯一 `<style>`，类名全前缀 `su-ask-*`，遮罩 `::backdrop rgba(12,12,10,.52)` / `z-index 2200`、卡片 `width:min(92vw,420px)`、圆角 14px、内边距 `18px 18px 16px`；复用 `studio-ui.css` 的 `--ui-panel/--ui-text/--ui-line/--ui-soft/--ui-faint/--ui-accent/--ui-shadow-strong` 并带 fallback，深色另挂兜底类。实测深色卡片 `rgb(28,32,42)`、浅色 `rgb(255,253,247)`。
- 交互 7 组通过：打开焦点 / 全选 / 预填 / 标题 / `maxlength`；Enter 提交 `{"ip":"10.0.0.7","note":"新备注乙"}`；Esc / 取消 / 遮罩零新请求；空串提交 `{"ip":"10.0.0.7","note":""}` 未当取消；关闭无残留、body 滚动恢复。

**字节**：155846 → **160597**（`6542911249bc993c`）；文件内 `prompt(` / `confirm(` / `ui-modal` 计数均为 0；7 处既有 `alert(` 属旧壳基线，未动。

### 三、`asset-versions` 全站同步：242 → 244 条

先确认仓库未被改动（14681 B / 242 条 / `f9cd6dc1a0374b51`），再执行 `node scripts/asset-versions.mjs`：输出 `Updated asset versions; 8 file(s) changed`。

- 登记表 **242 → 244 条**，**14559 B / `2f535b3c832df0d6`**，逐条与实体哈希比对 **0 不符**。
- 新增 2 条：`/static/css/chat-preset-guide.css 9c47c18081073496`、`/static/modules/chat-preset-guide.js dcfb049151aec089`。
- 值变化 6 条：`skill-library.css e0a6b0e4484eba2e→d3d9b1ffb7751934`、`canvas-agent.css 1fe69bb29767f163→d9d61d56e1ffe824`、`i18n.js 3ac3bd7bf666f9ad→c535b5800181c871`、`canvas-agent-state.js 29fded8e2bb73e98→e178126b3be17230`、`canvas-agent.js d47b7de15f5dd8e7→853a813cc512bcdb`、`settings.js 4af17b49b03f30fe→6542911249bc993c`。
- 白名单基线 `baselines.registryCount` 242 → 244（`scripts/ui-kit-whitelist.json`）。

### 四、门禁扫描范围扩到 JS（`scripts/check-ui-kit.mjs`）

- 新增 `JS_DIRS = ['static/modules','static/js','static']`，`scriptFilter` 收 `.js`、排除 `sync-conflict` / `*.pre-*.js` / `*.min.js`；扫描对象 = 46 HTML + **169 脚本文本**；检查 1 / 2 复用原字符级状态机（遮字符串 / 模板串 / 行块注释 / HTML 注释，排除 `UIKit.` / `kit.` / `Studio.` 前缀与变量名形态）。
- 新增 `--report-json <path>` 导出 `{stats, dialogHits, emojiHits}`。
- 首扫：`[1]` 命中 **79 处** 原生弹窗、`[2]` 字符条目 **147**（白名单 92）→ FAIL 134（79 dialog + 55 emoji，全部来自 JS）。按报告 JSON 逐条生成白名单条目（`file` + `line` + `snippet` + `reason`，按 alert / confirm / prompt 给不同理由），去重后 `dialog` **78 条**、`emoji` **147 条**（92 旧 + 55 新）；`header.scanScope` 加入三个 JS 通配，`header.uncoveredScope` 改写为「desktop/ 侧车副本、target 构建产物、vendor、JS 内动态拼接地址不覆盖」。
- 复跑：`[1] 命中 79（白名单 79）· 条目 78`、`[2] 147（白名单 147）· 条目 147`、`ALL_OK · 0 条 warning`。
- 红测（临时 TEMP 根 + `--whitelist` 指向改写 baselines 的副本，测完删目录）：注入 `alert(1)` + 🎉 → `EXIT 1`（dialog FAIL 1 / emoji FAIL 1）；字符串 `"alert(1)"`、`// alert(2)`、`/* confirm(3) */`、`UIKit.confirm`、`kit.toast`、`const prompt=1`、`obj.prompt('x')`、`#prompt` 全部**零误报**。

**字节**：`check-ui-kit.mjs` **16273 B**（`01c6774c0513b29b`）；`ui-kit-whitelist.json` **58247 B**（`9273b89bae1d74dd`）。

### 五、ChatPresetGuide：判定可复活并恢复

第三批曾判定该模块「已不存在、静默关闭」并删掉两条引用——本批复核确认**判断有误**：删除提交 `3c14041`（`3c140412bc1b397009f908094b5553fdab4e9277`，"feat: unify creation workflows and harden local data"）的父提交完整存在该模块。

- 删除前形态：`static/css/chat-preset-guide.css` 1992 B、`static/modules/chat-preset-guide.js` 5161 B / 66 行；方法 `mount/annotate/missing/showMissing`（另有 `open`/`close`），挂 `window.ChatPresetGuide`，唯一外部依赖 `window.StudioConfirm.ask`（由页面已加载的 `ui-confirm.js` 提供），4 张案例图在线 200。
- 恢复方式：`git show 3c14041^:<path>` → Python `write_bytes` 原样写回（blob 哈希复核一致），`generation-workspace.html` 恢复 2 行引用（`?v=` 用磁盘 sha256 前 16 位），与备份 diff **仅 +2 行**。
- 实测：`verify_inline` ALL_OK；三档 `overflowX=0`；浅色正确；两资源 200；页面自身加载后 `mount` 调用 1 次、`#presetGuideStatus` 出现（橙色 `rgb(200,120,53)`、12px）；`realErrors=[]`。
- 路由知识：对话逻辑块被 `?chat=1` 守卫（约 L4215），真实入口是 `static/index.html` 的 `#frame-chat-gen` iframe 加载 `generation-workspace.html?chat=1`；裸 URL 下 `window.refreshChatPresetHint` 为 undefined，整块不执行。

**字节**：`generation-workspace.html` **356091 B / `09452ac9e30b3f7b`**；`chat-preset-guide.css` **1992 / `9c47c18081073496`**；`chat-preset-guide.js` **5161 / `dcfb049151aec089`**。

### 六、侧车装配 + 自检脚本 + 打包挂钩

- 备份到 `.backups/concurrency-rollback-20261130/`（两页 HTML、两份 docs、`asset-versions.json`、`ui-kit-whitelist.json`、`check-ui-kit.mjs`）。
- `node desktop/scripts/build-sidecar.mjs`：**exit 0**、约 2.9 s，输出「程序装配完成（自检 77 项就绪，个人数据 0 泄漏）」；stderr 仅提示 `static/images/poster_layouts/thumbnails` 不在工作树（不阻断）。
- 镜像：`target/debug/sidecar-server/app` 与 `target/release/sidecar-server/app` 各 1708 文件（2.6 s / 5.2 s）。
- 逐文件比对（html/css/js，排除 vendor / uploads / assets / images / `.bak` / `.pre-*` / `min.js` / `sync-conflict`，共 **333 个**）：装配产物、target/debug、target/release 三份副本与源 **不一致 0 / 多出 0**；三个点名页在三份副本中均 `alert(=0`、`ui-kit.css=True`、尺寸与源一致。
- 新增 `desktop/scripts/check-sidecar-sync.mjs`（纯 Node 标准库）：先 `syncAssets({check:true})`（过期即 exit 1），再按 html/css/js 逐文件比对源 `static` ↔ `src-tauri/sidecar-server/app/static`，列出 missing / different / extra 并 exit 1。`node --check` 通过，实跑输出「侧车副本自检通过：333 个 html/css/js 与源逐文件一致（版本号已同步）」、exit 0。
- 已挂进 `desktop/build-installer.cmd` 作为 `[2b]` 步骤（`node scripts\build-sidecar.mjs` 之后，失败即 `pause & exit /b 1`），原文件已备份。
- 顺带：`asset-versions.mjs` 同步了 1 个过期冲突副本 `static/canvas.sync-conflict-20261103-004014-LLY4PON.html`（外部同步引擎产物，带旧 `?v=`），同步后门禁仍 244 条。

### 七、回退事故第二次（2026-11-30 09:46–10:40）

**现象**：5 个已修文件在工作区被覆盖为旧版，且都不是本轮之前的状态：

| 文件 | 回退版 | mtime | 回退特征 |
|---|---|---|---|
| `static/app/generation-workspace.html` | 356500 `a09c28fb89be74f6` | 09:46:29 | **14 处原生 `alert` 回来了**，`ui-kit.css` / `ui-kit.js` 引用丢失 |
| `static/app/skill-library.html` | 140655 `61b865e6fc9ed540` | 10:10:13 | `ui-kit` 引用丢失，**6 处原生 `confirm` + 1 处 `prompt`** 回来了，`askText` 消失 |
| `static/smart-canvas.html` | 42977 `d787b473e1fca145` | 09:46:29 | `ui-kit` 接线丢失 |
| `static/modules/settings.js` | 155846 `60d6cba88b745be7` | 10:09:20 | `askText` / `su-ask-*` 皮肤全丢，`prompt(` 回到 1 |
| `static/index.html` | 97938 `c4a159b2dbbd60d2` | 10:07:24 | `app-version` 从 `20261129001` 退回 `20261119007`；**丢 7 个导航项**（Tripo Studio / CG一键细化 / 2D风格细化 / 图像反推 / 文字抠图 / 万物移除 / 组件库 UI Kit）与 **8 个 iframe**、`openPersonaLibrary`；`?v=` 全部指向上一代哈希（`studio-ui.css f4c06ab3913c94fe`、`theme.js 2a226b3401fc7842`、`settings.js 4af17b49b03f30fe`） |

**实测数据**：HEAD `3c14041` 的 `index.html` = 102193 B / `6e4558ff59afc471`（含 8 个 iframe 与 `openPersonaLibrary`）；回退版 97938 B 既非 HEAD、也非我 10:06 同步后的工作版（104174 B），体积接近 `11-29 20:08` 的 staging 快照（97298 B `907586df4fe013bb`）——不是 HEAD 回滚，是**另一份更早快照被覆盖回来**。

**定位**：三份侧车副本（`src-tauri/sidecar-server/app`、`target/debug`、`target/release`）里保存的仍是 5 个**修复版**（356091 / 137684 / 43145 / 160597 / 104174，与备份哈希一致）→ 说明回退发生在装配之后，可逐字节还原。

**疑似原因（结论）**：同一仓库存在**并发外部写入方** —— 一个 Qoder 会话正在 `H:\AI-Tools\islechain` 内工作（`dev-desktop.bat` pid 50912、`tauri dev` pid 46828，以及多个 `.qoder` 下隔离浏览器服务 python 进程）；其同步引擎会生成 `*.sync-conflict-<日期>-<时间>-LLY4PON` 副本（本轮观察到 `canvas.sync-conflict-20261103-004014-LLY4PON.html`、`index.sync-conflict-20261130-102958-LLY4PON.html`），并把较旧快照覆盖回来。此前「文件整体消失又恢复」「`git status` 报 `unable to read 1f1edc2e...`」「`check-ui-kit.mjs` 一会有一会没」同源。仓库内 `scripts/repair_frontend_baseline.py`（`git show HEAD:` 覆盖 4 个文件、把 `?v=` 重置为日期戳、写入 LF）是另一条潜在覆盖路径，本轮未观察到它被执行。

**处置**：① 回退版全部备份到 `.backups/concurrency-rollback-20261130/pre-restore-rollbacked/`（附 `_restored.sha16.txt` 清单）；② 从侧车修复版逐字节恢复 5 个文件，恢复后哈希 = 修复版哈希；③ 按纪律 30 秒后复采：**5 个文件 0 漂移**；46 页 sha16 探测同样 **0 变化**。
**建议**：同一工作树不要并行两套 agent / IDE 会话写 `static/`；若必须并行，先约定文件级互斥，并在每次交付前复采哈希（本轮已把「改前备份 + 改后 30 秒复采」写入口径）。

### 八、本批终验（2026-11-30 10:40 采样）

| 项 | 结果 |
|---|---|
| 门禁 `node scripts/check-ui-kit.mjs` | `[1]` 页面 46 + 脚本 169 · 命中 79（白名单 79）· 条目 78；`[2]` 147（白名单 147）· 条目 147；`[3]` 引用 240 · 旧戳 24 · 登记表 244（基线 244）；`[4]` 5/5；**ALL_OK · 0 条 warning**，退出码 0 |
| 侧车自检 | 通过，333 个 html/css/js 与源逐文件一致（版本号已同步），退出码 0 |
| 46 页复核 | 42/46 已接线；4 个壳页 `index` / `login` / `app/persona-island` / `app/zimage` 为 N/N（既有结论）；原生 `alert/confirm/prompt` 全站 **0/0/0**（`ui-kit-preview.html` 那 1 处 `confirm` 是自身演示，已在白名单） |
| toast 保持 | `tts` 26、`api-settings` 17、`comfyui-settings` 12、`online`（根）8、`setting/online` 4、`app/poster` 4、`angle` 2、`generation-workspace` 15 |
| 三档实测 | `generation-workspace(?chat=1)` / `skill-library` / `smart-canvas` / `tts` / `api-settings`：1277 / 900 / 600 全部 `overflowX=0`，浅色 `rgb(241,238,231)`，`UIKit.toast=True`，`realErrors=[]` |
| 服务 | `127.0.0.1:7000` LISTENING（pid 50036）；18 个 URL 全部 200（含 `/static/css/ui-kit.css` 83875、`/static/modules/ui-kit.js` 51170、`/static/app/skill-library.css` 57340）。注：`/static/setting/poster.html` 404 是地址错——该页实际在 `/static/app/poster.html` |
| 共享层哈希 | `ui-kit.css 78afe0a904fba1ad`(83875)、`ui-kit.js fd00e506c2d62f0f`(51170)、`studio-ui.css 2d5f4ebac05c9798`(27618)、`tool-ui.css 89995590acfdb8e3`(6712) —— 全程未改 |

> 注：46 页审计脚本用简单正则抓 `?v=`，会在三页（`generation-workspace` / `litevideo` / `online`）报一条 `('/static//prompt/static/prompt-module.js','NOFILE')`，那是脚本把拼接字符串当成路径的解析产物，门禁 `[3]`（状态机）判定为 0 不符，以门禁为准。
