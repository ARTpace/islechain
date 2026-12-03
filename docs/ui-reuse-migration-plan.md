# UI 复用落地方案（抽取组件 + 统一容器 + 门禁）

> 文档类型：历史方案与后续分批实施记录。前部的范围和状态属于编写时背景，不能视为当前全站状态；当前规则见 [AGENTS.md](../AGENTS.md)，入口见 [规范索引](development-rules-index.md)，接入事实见 [公共模块索引](shared-module-catalog.md)。本文件不自动授权执行全部计划。
> 日期：2026-11-29
> 关联：`docs/ui-design-rules.md`（规范原文）、`docs/tool-ui-pilot-progress.md`（2026-11-19 试点记录）
> 目标读者：后续接手前端改造的人或 AI 代理

---

## 0. 一句话结论

不迁 SPA，也不重写页面；在现有 iframe 架构上**把被抄了多份的 UI 抽成共享层**，再用「模板 + 契约测试」把复用变成默认路径。存量页面按批次接入，每批独立可回滚。预估轻量统一口径 **65–90 人天**，MVP（10 页）**约 20 人天**。

---

## 1. 现状（已实测，可复现）

### 1.1 规模

| 项 | 数量 | 备注 |
| --- | --- | --- |
| HTML 页面 | 46 个 / 48,857 行 | `static/` 下全部 html |
| `static/app/*.html` | 25 个 / 21,000+ 行 | 15 个 <1,000 行；7 个 1,000–4,000；3 个 ≥4,000（generation-workspace 5,497 / litevideo 7,867 / tts 4,146） |
| CSS | 63 个 / 19,862 行 | `smart-canvas.css` 220KB、`canvas.css` 190KB、`asset-manager.css` 116KB 为大头 |
| JS | 223 个 / 162,774 行 | `texture-repaint-engine.js` 49,342、`smart-canvas.js` 19,508、`canvas.js` 14,580 |
| 外壳 `static/index.html` | 1,828 行 | 30 个 `<iframe>`、31 个 `nav-item` |
| 后端 | `main.py` 8,568 行 + 71 个 router | 本次不动 |

### 1.2 组件重复（108 个 html/css 文件扫描）

| 候选组件 | 命中文件数 | 典型重复 |
| --- | --- | --- |
| 顶栏 / 工具条（`toolbar`/`top-bar`/`page-header`） | 34 | 每页自定高度与内边距 |
| 卡片（`.ui-card` 与本地 `.card`） | 26 | 圆角、边框、内距各不相同 |
| 进度条 | 20 | 工具簇 7 页几乎同一套结构 |
| 上传区 `.upload-zone` | 16 | `rmbg`/`kuotu`/`2dstyle`/`cgstyle`/`gaoqingxiufu`/`promptgen`/`textmatting`/`watermark-removal` 各定义两份 |
| Toast / 提示条 | 11 | `litevideo`、`skill-library` 自带 `showToast` |
| 模态 `<dialog>`/`modal` | 7 | 原生 `<dialog>` 用法已趋同 |
| 空态 | 4 | `asset-manager`、`comfyui-settings` 等 |
| 分段 Tab | 2 | `skill-library` 的 `seg-tabs` 与 `studio-ui.css` 原型 |

### 1.3 单页构成（决定"能减多少"）

| 页面 | 总大小 | 内联 CSS 占比 | 内联 JS 占比 | 抽取后预估 |
| --- | --- | --- | --- | --- |
| rmbg | 38KB | 30.7% | 45.1% | −25%~30% |
| kuotu | 29KB | 21.1% | 50.2% | −20%~25% |
| 2dstyle | 24KB | 21.3% | 51.8% | −20%~25% |
| gaoqingxiufu | 81KB | 17.9% | 57.0% | −15%~20% |
| klein | 77KB | 21.1% | 64.7% | −15%~20% |
| tts | 271KB | 27.2% | 47.4% | −12%~15% |
| litevideo | 406KB | 17.9% | 74.9% | −8%~12% |
| generation-workspace | 327KB | 1.0% | 89.9% | −8%~12% |
| skill-library | 148KB | 32.2% | 62.4% | −25%~30% |

**读法**：减的是内联 CSS 与被抄的模板标记；内联 JS 里是工作流参数、模型能力判断、上传校验、轮询等真实业务，抽组件动不到。因此"每页代码大幅减少"只在 CSS 重的页成立，真正的大收益是**新页开发量**（约 1,000+ 行 → 300~400 行）。

### 1.4 为什么以前做了没生效

- `static/css/tool-ui.css`、`static/modules/tool-ui.js`、`docs/ui-design-rules.md`、`docs/tool-ui-pilot-progress.md` 等**全部是未跟踪文件**（`git status` 为 `??`），从未进版本。
- 生产页面**一个共享类都没挂**：`rmbg`/`gaoqingxiufu`/`kuotu`/`klein`/`angle`/`threeview`/`watermark-removal`/`textmatting`/`yichuwuti`/`poster`/`tts`/`litevideo` 均搜不到 `tool-workspace`/`tool-columns`/`tool-field`/`tool-generate`，也没 `tool-ui.css` 的 link。文档里写的「正式页面迁移（2026-11-19）」在文件系统里已无对应痕迹。
- `rmbg.html` 在 `218a8aa`（−467 行）与 `057b75d` 两次提交被大幅改写，共享布局很可能就是在这两波里被冲掉的。
- 验收层没有约束：`tests/test_frontend_static.py` 只做「内联脚本 `node --check` + 外部脚本路径存在」，`APP_PAGES` 只覆盖 2 个页面，**没有任何断言检查页面是否挂共享层**。自造 UI 永远不会让测试变红。

---

## 2. 目标与非目标

### 2.1 目标

1. 同一类界面元素只保留一份实现，页面通过类名 / `data-*` / JS API 使用。
2. 新建页面成本从「复制千行兄弟页」降到「模板 + 本次参数区」。
3. 复用成为默认路径：违规会被门禁拦下，而不是靠自觉。
4. 存量页面按批次迁移，每批可独立验收、独立回滚。

### 2.2 非目标

- 不迁 Vue/React/SPA，不重写画布引擎（`docs/frontend-modules.md` 记录 2026-10-22 统一抽取失败回滚，避免二次踩坑）。
- 不改后端接口与业务语义（工作流参数、模型能力判断、账号隔离、历史加载一律保留）。
- 不追求"全仓行数下降"：共享文件会变大，总量可能先升后降，衡量指标是**单页行数、新页成本、改一处的影响面**。

---

## 3. 架构决策

### 3.1 保留 iframe 外壳

外壳 `index.html` 继续作为唯一容器，页面仍是 iframe 子页。理由：

- 隔离性好：单页崩溃不拖垮外壳；`static/modules/page-lifecycle.js` 负责只保留 8 帧，避免内存堆积。
- 迁移风险低：不触碰跨页状态、iframe 间 postMessage 契约（theme / auth-token / studio-lang）。
- 现状即已验证路径：文生图、3D、素材库、画布全部这么跑。

代价（已在 `docs/frontend-modules.md` 4.2 记录）：跨 iframe 需手工同步主题/鉴权/语言。本次不改这套契约，只统一页面内部 UI。

### 3.2 分层

```
① token 层   static/css/studio-ui.css     颜色/圆角/间距/字号变量（--ui-*），已有
② 原语层     static/css/ui-kit.css        由既有重复样式收敛而来，新增
             static/modules/ui-kit.js     渲染/绑定函数，新增
③ 骨架层     static/app/_template.html    新页面唯一合法起点，新增
             scripts/new-page.mjs         脚手架，新增
④ 页面层     static/app/*.html            只写本次业务
```

**不新建第三套"设计系统"**：`ui-kit.css` 只允许引用 `--ui-*` 变量，不得自造颜色/圆角常量；与 `studio-ui.css` 冲突时以 `studio-ui.css` 为准。

---

## 4. 第一批组件（7 个）

按"被抄次数 × 视觉影响 × 抽取难度"排序，第一批只做这 7 个，其余等这批验收完再议。

| # | 组件 | 类名前缀 | JS API | 抽取来源 |
| --- | --- | --- | --- | --- |
| 1 | 工具条 / 页头 | `.ui-toolbar` `.ui-toolbar-title` `.ui-toolbar-actions` | `UIKit.toolbar(el, {title, actions})` | 34 个文件的 toolbar 写法 |
| 2 | 卡片 | `.ui-card` `.ui-card-head` `.ui-card-body` `.ui-card-foot` | `UIKit.card({head, body, foot})` | 26 个文件的 card 写法 |
| 3 | Toast | `.ui-toast` `.ui-toast-host` | `UIKit.toast(msg, {type, timeout})` | 11 个文件的 `showToast` |
| 4 | 上传区 | `.ui-dropzone` | `UIKit.dropzone(el, {accept, onFile, onClear})` | 16 个文件的 `.upload-zone` |
| 5 | 进度 / 状态区 | `.ui-progress` `.ui-progress-track` `.ui-progress-bar` | `UIKit.progress(el, {state, percent, label})` | 20 个文件 |
| 6 | 模态 | `.ui-modal`（基于原生 `<dialog>`） | `UIKit.confirm({title, body, ok, cancel}) → Promise<boolean>` | 7 个文件 |
| 7 | 空态 | `.ui-empty` `.ui-empty-icon` `.ui-empty-hint` | `UIKit.empty(el, {icon, title, hint})` | 4 个文件 |

### 4.1 使用约定

- 页面只引用：`studio-ui.css` → `ui-kit.css` → `ui-kit.js` → 页面自身脚本。
- 一个页面**允许**保留的自定义样式只限「本页独有的布局与业务控件」，集中在**一个** `<style>` 块内，行数上限 200。
- 禁止在页面里重新定义 `.ui-card` / `.ui-toolbar` / `.ui-dropzone` / `.ui-progress` / `.ui-toast` / `.ui-modal` / `.ui-empty` 及其子选择器。
- 共享层改动必须同步 `asset-versions.json` 与所有引用页的 `?v=` 哈希（见 §7）。

### 4.2 骨架示例（`_template.html` 的内容基线）

```html
<link rel="stylesheet" href="/static/css/studio-ui.css?v=...">
<link rel="stylesheet" href="/static/css/ui-kit.css?v=...">
<script src="/static/modules/ui-kit.js?v=..." defer></script>

<main class="ui-page" data-ui-kit="1">
  <header class="ui-toolbar">
    <h1 class="ui-toolbar-title">工具名</h1>
    <div class="ui-toolbar-actions"><!-- 页面级操作 --></div>
  </header>

  <section class="ui-card">
    <div class="ui-card-body"><!-- 业务内容 --></div>
  </section>
</main>
```

---

## 5. 门禁：让复用成为默认路径

两件事同时做，缺一不可 —— 只有组件没有门禁，会重演 tool-ui；只有门禁没有组件，页面无处可去。

### 5.1 新增 `scripts/check-ui-kit.mjs`（Node，不依赖 pytest）

断言：

1. `static/app/*.html` 中，凡是**不在存量豁免名单**里的页面，必须同时包含 `ui-kit.css` 与 `ui-kit.js` 引用且带 `?v=`。
2. 必须有 `data-ui-kit="1"`（或 `class="ui-page"`）。
3. 单页内联 `<style>` 总行数 ≤ 200。
4. 不得出现被禁选择器的重定义（正则匹配 `.ui-card{`、`.ui-progress-track{` 等）。
5. 引用路径必须真实存在（沿用现有 `test_frontend_static.py` 的检查方式）。

输出：`OK <file>` / `FAIL <file> <reason>`，任一 FAIL 退出码 1。

### 5.2 接入现有测试

- `tests/test_frontend_static.py`：`APP_PAGES` 从 2 个扩到"已迁移页面"，另加一条 `test_ui_kit_contract()` 调 `scripts/check-ui-kit.mjs`（无 Node 时 skip）。
- 由于本机 **未安装 pytest**，门禁的日常入口用 `node scripts/check-ui-kit.mjs`，pytest 只做 CI 兜底。

### 5.3 存量豁免名单

豁免名单写在 `scripts/check-ui-kit.whitelist.json`，初始内容＝尚未迁移的全部页面。**每迁移一页，从名单里删一页**。名单只减不增，新增页面不得加入名单。

---

## 6. 迁移批次

> 逐页清单（每页行数 / 内联 / 控件构成 / 迁移重点 / 档位）见 `docs/ui-migration-batch-plan.md`；迁前体检与风险见 `docs/ui-preflight-2026-11-29.md`。

| 批次 | 范围 | 内容 | 人天（单人） |
| --- | --- | --- | --- |
| B0 冻结基线 | 全仓 | 把当前 145 条未提交改动提交干净；开分支 `feature/ui-kit`；打 tag 作回滚点 | 2 |
| B1 设计层 | 新增文件 | `ui-kit.css` / `ui-kit.js` / `_template.html` / `new-page.mjs` / `check-ui-kit.mjs`；7 个组件 API 定稿 | 6–8 |
| B2 试点 | `skill-library` + `rmbg` + `kuotu` | 三页接入，肉眼对照确认稿，跑门禁 | 4–6 |
| B3 图片工具簇 | 7 个轻页（<1,000 行，合计 5,240 行） | 批量接顶栏/卡片/上传区/进度/Toast | 5–7 |
| B4 中页 | 7 个（1,000–4,000 行，合计 11,029 行） | 同上，逐页业务核对 | 10–14 |
| B5 重页 | `generation-workspace` / `litevideo` / `tts` | 只换外壳与共享控件，业务 JS 不动 | 12–18 |
| B6 画布族 | `canvas` / `smart-canvas` / `asset-manager` / `canvas-list` | 引擎逻辑不动，换容器与样式；画布类样式单独评估 | 15–20 |
| B7 收尾 | 全仓 | 删重复 CSS、门禁拉满、`asset-versions` 全量校准、回归 | 10–15 |
| **合计** | | | **65–90** |

**MVP 口径**（只想立刻"像个 App"）：B0 + B1 + B2 + B3 + `generation-workspace` ≈ **20 人天**，覆盖日常 80% 使用。

### 6.1 每批固定动作

1. 只改一个页面，改完立刻跑 `node scripts/check-ui-kit.mjs <file>`。
2. 三档外观各看一遍：深色 / 浅色 / 760px 窄窗。
3. 控制台无 error，关键交互（上传、开始、进度、结果、清空）走一遍。
4. 同步 `asset-versions.json` 与 `?v=`。
5. 该页从豁免名单删除，提交一次（一次提交一页，便于回滚）。

---

## 7. 验收标准（每页 checklist）

- [ ] 引用 `studio-ui.css` + `ui-kit.css` + `ui-kit.js`，均带正确 `?v=`
- [ ] 有 `data-ui-kit="1"` / `class="ui-page"` 骨架
- [ ] 内联 `<style>` ≤ 200 行，且不含被禁选择器重定义
- [ ] 顶栏、卡片、进度、Toast、弹窗均来自共享层，视觉与确认稿一致
- [ ] 深色 / 浅色 / 760px 三档无溢出、无错位
- [ ] 控制台无 error；上传 → 执行 → 进度 → 结果 → 清空 全链路可走
- [ ] 业务逻辑未改：工作流参数、模型能力禁用条件、账号隔离、历史加载保持原样
- [ ] `asset-versions.json` 与页面 `?v=` 一致
- [ ] 该页已从 `check-ui-kit.whitelist.json` 移除

> `scripts/asset-versions.mjs` 会一次性重写所有 HTML 的 `?v=`，blast radius 大；日常建议手工只改涉及文件，全量校准放在 B7。

---

## 8. 风险与回滚

| 风险 | 说明 | 处置 |
| --- | --- | --- |
| 未落盘的改动 | 当前 145 条未提交改动是事实基线 | B0 必须先提交并打 tag，禁止在不干净工作区动架构 |
| 历史失败重演 | 2026-10-22 统一抽取曾改坏页面状态/加载/删除语义 | 本次只抽 UI、不碰状态机与加载顺序；一次一页提交 |
| 视觉回归无自动化 | 无截图对比、无 pytest | 每页人工三档检查 + checklist 签字；后续可选接入截图基线 |
| 画布族体量大 | `canvas.js` 14,580 + `smart-canvas.js` 19,508 行，样式 220KB/190KB | 放最后一批，只换容器；样式收敛单独立项 |
| 版本哈希漏更 | `?v=` 为手工维护 | 门禁增加"引用的 css/js 必须存在于 asset-versions"检查 |
| iframe 契约 | 主题/鉴权/语言靠 postMessage | 本次不改契约；若必须改，先写契约测试 |

回滚单位：**单页提交**。任一批出问题，`git revert` 该页提交即可，外壳与共享层不受影响。

---

## 9. 执行顺序（建议）

1. **B0**：提交现有改动 → 分支 `feature/ui-kit` → tag。
2. **B1**：先写 3 个组件（顶栏、卡片、Toast）而不是 7 个，够试点用即可；`ui-kit.css` 从现有重复样式收敛，不重新设计。
3. **B2**：`rmbg` 先接（它在 2026-11-19 就迁移过，是验证"成果是否还在"的最佳样本），再 `kuotu`，最后 `skill-library`（页面结构最不同，能暴露问题）。
4. **B3 起**：按"页小、依赖少"的顺序铺开；每页一提交。
5. **B7**：全量 `asset-versions` 校准 + 门禁拉满 + 更新 `CODEMAP.md` 与 `docs/ui-design-rules.md` 的"实现位置"章节。

---

## 10. 附：现状扫描命令（可复现）

```powershell
# 页面规模
Get-ChildItem static -Recurse -Filter *.html | ForEach-Object {
  "$($_.Name) $((Get-Content $_.FullName | Measure-Object -Line).Lines)"
} | Sort-Object

# 单页 CSS/JS 占比
$raw = Get-Content static\app\rmbg.html -Raw -Encoding utf8
$css = ([regex]::Matches($raw,'(?s)<style[^>]*>(.*?)</style>') | ForEach-Object { $_.Groups[1].Value.Length } | Measure-Object -Sum).Sum
$js  = ([regex]::Matches($raw,'(?s)<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>') | ForEach-Object { $_.Groups[1].Value.Length } | Measure-Object -Sum).Sum

# 组件重复度
Select-String -Path static\app\*.html -Pattern '\.upload-zone\s*\{'
```

---

## 11. 待确认项

1. 是否接受"保留 iframe、只统一页面内部 UI"这一架构前提（而不是彻底改容器）。
2. 第一批组件是否就这 7 个（顶栏/卡片/Toast/上传区/进度/模态/空态）。
3. 门禁是否**强制**（违规即红、名单只减不增），还是先只告警。
4. 先做 MVP 10 页，还是一次排到 B7 全量。

---

## 12. 实施记录（2026-11-29）

已落地的 B1 部分（不改任何存量页面）：

| 文件 | 作用 | 版本哈希 |
| --- | --- | --- |
| `static/css/ui-kit.css` | 7 个原语：工具条 / 卡片子结构 / 表单行 / 上传区 / 进度 / Toast / 模态 / 空态，只引用 `--ui-*` | `fceedb9cc6472bf3` |
| `static/modules/ui-kit.js` | `window.UIKit`：`toolbar` / `card` / `toast` / `confirm` / `progress` / `dropzone` / `empty`，无依赖 | `2f7ecd5467e6bdf2` |
| `static/app/ui-kit-preview.html` | 组件原型展示页：索引、变体、可点交互（Toast / 确认框 / 进度 / 上传区 / 空态）、代码复制、深浅切换、1280/1000/760 宽度模拟 | — |
| `static/index.html` | 新增 `#frame-ui-kit` iframe 与「应用」菜单末尾「组件库 UI Kit」入口（`switchUI(this,'ui-kit','comfy')`） | — |
| `static/asset-versions.json` | 登记 `ui-kit.css` / `ui-kit.js` | — |

已确认：`node --check` 通过（`ui-kit.js`、原型页内联脚本）；`ui-kit.css` 引用的 17 个 `--ui-*` 变量全部在 `studio-ui.css` / `theme.css` 中存在；浏览器实测深色渲染正常，Toast、确认框、进度、空态可交互，无 console error。

未开始：`static/app/_template.html`、`scripts/new-page.mjs`、`scripts/check-ui-kit.mjs` 与豁免名单（B1 剩余项）；以及 B2 起的存量页面接入。首个试点页仍建议 `rmbg.html`。

原型页的代码块默认收起，每段下方是一个「查看代码」按钮（展开后变「收起代码」，右侧常驻「复制」）：页面只呈现 UI 与交互，代码按需展开给后续开发/AI 参照，不会挡住演示区。

---

## 13. 第二批落地（2026-11-29 同日）

按"同一功能的变体归到一组 + 标注现存代码位置"的要求，把原型页扩成三层 28 组，并补齐 L1/L2 原语。

| 新增/变更 | 内容 |
| --- | --- |
| `static/css/ui-kit.css` | +15 组：`.ui-select` `.ui-check` `.ui-radio` `.ui-stepper` `.ui-range` `.ui-search` `.ui-banner(--ok/--warn/--error)` `.ui-log` `.ui-grid-wall` `.ui-tile` `.ui-file-item` `.ui-steps` `.ui-compare` `.ui-ctxmenu` `.ui-spinner`；徽标/状态点语义变体；按钮补齐 `.ui-btn-danger` `.ui-btn-sm` `.is-loading`；输入校验态 `[aria-invalid]` |
| `static/modules/ui-kit.js` | +5 API：`range` / `stepper` / `compare` / `ctxmenu` / `log`（`window.UIKit`，无依赖） |
| `static/app/ui-kit-preview.html` | 28 组 = A 基础控件 10 + B 结构原语 15 + C 业务组合 3；每组标注「现存 N 种写法 · 合计 M 处 · 建议统一到 X」+ 变体 chip + 「现状位置」表格（写法 / 文件数 / `文件:行号` / 建议映射），路径可点击复制 |
| `docs/ui-kit-inventory.json` | 全量扫描产物（47 个 HTML，逐行记录 token → 文件数 / 次数 / 样例位置），原型页数据即由此人工清洗而来 |

实测口径（2026-11-29）：`node --check` 通过；浏览器加载 29 个 section / 29 段代码默认收起 / 24 个「现状位置」面板 / 0 console error；步进 +1、滑杆 `--p`、对比 `--split`、上下文菜单开合与选中、日志追加、折叠开合、画廊空态切换均已点过。

下一步仍是存量接入：建议以 `rmbg.html` 为试点，先按「现状位置」表把按钮与参数控件替换掉，再逐页推进。

### 13.1 变体并排对比（回答“4 种写法只展示 1 个，怎么判断哪个最完善”）

每组把**所有**现存写法各画一张结构图，不再只给一个推荐版：

1. 从 `docs/ui-kit-inventory.json` 的 token → `文件:行号` 定位代表元素；
2. 按 HTML 标签配平抽出该元素的子树（`docs/ui-kit-variants.json`，含 `nodes / depth / flags / wire`）；
3. 把子树折成结构图：方框＝元素、标签＝首个非 tailwind 类名、斜纹＝图片、蓝底＝按钮；
4. 每组给一句「建议基准 + 理由」（依据＝结构节点／嵌套深度／覆盖页数／语义），卡片按基准优先排序，基准卡描边高亮并打「建议基准」徽标；另有「覆盖最广」「结构最多」两个数据徽标。

口径与实测（2026-11-29）：24 组共 100 张结构卡；3 处（原生 `input`、原生 `select`、`showToast()` 函数）没有外层结构，卡片直接写明“这正是要统一的原因”；0 console error；点卡片复制 `文件:行号`，与「现状位置」表同一份数据。

结构图生成要点（可复用）：

- 配平取子树：从 `<` 起扫描标签栈，`script/style` 直接跳到闭合，深度归零即返回；
- 类名降噪：丢掉 `text-/mb-/w-/h-/flex/grid/gap-/bg-/rounded/…` 与含 `:` 的 tailwind token，只留语义类；
- 子节点上限 6，超出显示 `+N`，避免大业务模态把卡片撑爆（`image-edit-modal` 140 节点即受此限）；
- 布局方向要还原真实排版：按钮／头部／工具条／操作区／分段／表单项 横排，卡片／列表／面板／日志 竖排（按标签与类名推断，不按“一律横排”）；否则卡片类和侧栏会被拉成一排假象。
- 卡片改「一写法一行」：左列 208px 放 名字／文件数／节点深度／源码位置，右列结构图占满余宽（约 950px），横向控件才不会被挤成多行；<900px 时自动上下堆叠。
- 图标按叶子处理（`svg` 含 `path/use/circle` 一律折成一个「图标」块），空的装饰元素在 ≥3 层直接丢弃，避免“块/空”占行。
- 判断“最完善”看三项而非单一指标：槽位是否齐（标题／副标题／操作／媒体／输入）、是否只在自己页面用（广度）、是否带交互态（hover/禁用/details 语义）。三者都占优才标「建议基准」，否则在理由里写清“基准取谁、另一个的哪个槽值得并进来”。

---

## 14. 第三批：按功能重分类 + 画布节点壳（2026-11-29）

### 14.1 分类从「按抽象度」改为「按功能」

原来的 A 基础控件 / B 结构原语 / C 业务组合是**按抽象程度**分的，越加组件越找不到东西（`.ui-banner` 归「结构原语」、`.ui-log` 也归「结构原语」，但一个提示条、一个日志区根本不是一类东西）。改为按**用户要做什么**分六类：

| 类 | 组数 | 内容 |
| --- | --- | --- |
| 01 表单与输入 | 7 | 按钮 / 输入搜索 / 下拉 / 复选开关 / 步进滑杆 / 分段标签 / 上传区 |
| 02 容器与布局 | 5 | 卡片 / 工具条 / 表单行 / 折叠抽屉 / 表格分隔 |
| 03 反馈与状态 | 7 | 徽标 / 进度 / Toast / 模态 / 空态 / 提示条 / 骨架加载 |
| 04 数据与内容 | 6 | 图片网格 / 文件队列 / 日志 / 对比滑块 / 步骤条 / 上下文菜单 |
| 05 工具页组合 | 3 | 参数区 / 任务队列 / 画廊 |
| 06 画布节点 | 1 | 节点壳 |

实现方式：抽出每个 `<section class="kit-section">` 原块 → 按类重排 → 插 `.kit-cat` 分类头 → 标题重编号为 `1.1` 形式 → 重建侧边索引。section id 与 `data-kit-group` 全部保持不变（JS 的 `KIT_SRC` / `KIT_CMP` 依赖它们）。
踩坑记录：改写脚本一开始用 `<section class="kit-section" id="X">` 严格匹配，漏掉了带 `data-kit-group` 的属性导致抽到 0 个 section 并写坏文件——已改为 `[^>]*` 匹配 + `assert len(blocks) == 28` + 分组覆盖断言（`missing`），写盘前必须过断言。

### 14.2 画布节点壳

节点分两层，只有壳该统一：

- **壳** `.ui-node`：head（拖拽区）/ title（图标+文字）/ actions（状态、操作）/ port（in/out）/ body / resize。两个变体：`--media`（预览贴边、无内距）、`--group`（虚线、无端口）。
- **体** `.ui-node-body`：放第 01/03/04 类的控件，节点类型只决定体内塞什么。

`UIKit.node({title, icon, status, actions, ports, resize, variant, body, foot})` 返回元素，并挂 `el.select(bool)` / `el.setStatus(text, state)`。

关键设计点：

- 端口视觉 10px、命中区靠 `::after` 撑到 22px —— 连线/点击不用瞄准；
- 壳**不用任何 `position: fixed`**：画布世界是 `transform: scale()`，fixed 会被缩放带偏（`canvas.js` 6 处、`smart-canvas.js` 11 处 `scale(`）；视口级浮层（Toast / 模态）仍由 `UIKit.toast/confirm` append 到 `document.body`，不受影响；
- `.ui-node-act` 是 22×22 的轻操作按钮（原来的 `.ui-btn-sm` 会把删除键撑成大粉块）。

待替换的存量（已在页面「现状位置」与「并排看 4 种写法」里列出）：

| 写法 | 位置 |
| --- | --- |
| `node-head` | `static/js/canvas.js:6537` |
| `prompt-node-card` | `static/js/smart-canvas.js:7183` |
| `node-head`（第二套） | `static/js/smart-canvas.js:7926`、`:7994` |
| `node-port` | `static/js/smart-canvas.js:7934` |
| `node-resize-handle` | `static/js/smart-canvas.js:7933` |

**前置改动**：`static/js/canvas-color-tags.js:34` 现在用 `element.querySelector('.node-head > div')` 往第一个 div 里塞颜色标记。抽壳前必须改成 `UIKit.node(el)` 暴露的接口（如 `el.actions` / `el.headActions`），否则 canvas.js 一换壳结构，颜色标记就静默失效。

### 14.3 实测

六类 29 组 30 个 section（含使用约定）、侧栏 30 条；节点组 4 种形态渲染正常（图片/参数/循环/分组），端口 6 个，`.ui-node-act` 2 个，滑杆行 `强度 | 滑杆 | 7.0` 单行显示；`node --check` 通过；浏览器 0 console error。顺带修掉 `.ui-range-row` 用两列网格却塞三个子元素（值被挤到第二行）的老问题 —— 改成 flex + `.ui-range` 自适应。

**顺手修掉的两个老问题**

1. `.ui-range-row` 原来用 `grid-template-columns: 1fr auto` 却塞了三个子元素（标签/滑杆/值），值总被挤到第二行；改成 flex + `.ui-range { flex: 1 1 auto }`，两子元素与三子元素都成立（`sec-stepper` 的滑杆实测从 142px 变回 986px）。
2. 原型页右上角「切到浅色」原本是死按钮：应用外壳 `theme.js` 把深色令牌写成了 `html` / `body` 的 **行内** `--ui-*`，行内优先级最高，只切类名切不动（实测点完仍是 `--ui-bg: #14161c`）。现在浅色 = 摘掉行内令牌回落到 `studio-ui.css` 的 `:root` 浅色，深色 = 原样写回开页时的 `style`；`html` 底色另有 `!important` 规则压着，改为跟随 `body` 的纸面色。浅色下六类 29 组已实测：卡片 `#fffdf7`、页面底 `#f1eee7`、正文 `#302e29`，节点壳/端口/滑杆均正常。

### 14.4 对比卡改成「真实外观」，侧栏改为固定

用户的原话是「为啥对比的效果图看不出是 UI 界面的效果，都是结构的界面样式，这样我怎么区分」。结构图只能证明「它由几个 div 组成」，看不出一个徽标是绿底还是描边、一条工具栏是 44px 还是 28px。所以对比卡改为**上下两段**：

1. **真实外观（默认可见）** —— 把从各页面抽到的 HTML 片段塞进一个同源 `iframe`，并在它的 `<head>` 里：
   - `link` 上**该页面自己加载的样式表**（`page_sheets()`，从页面 `<link rel=stylesheet>` 解析并补成绝对路径）；
   - 内联上**该页面的 `<style>` 块**（`page_inline_css()`，只挑提到该控件类名的那几块，≤6KB）；
   - 内联上当前主题的 `--ui-*` 计算值（`kitTokenBlock()`）。
   用 iframe 而不是 Shadow DOM 的原因：很多规则写成 `body.studio-theme-dark .node-head{…}`、`html.studio-theme-dark`，Shadow DOM 里没有 body/html，这些规则全部落空，外观会假；iframe 里有真的 body，`body` 类名也能照挂。iframe 高度在 `load` 后按内容 `scrollHeight` 撑开（上限 292px，超出内部滚动）。
2. **结构图（折叠）** —— 原来的线框图挪进 `<details>`，需要判断「由哪些标签/类名组成」时再展开。

配套改动：

- 卡片从「左信息 + 右结构图」改成单列，外层 `.kit-cmp-grid` 变 `repeat(auto-fit, minmax(320px,1fr))`，于是 4~6 种写法真正**并排**在一屏里；
- 内联样式按页面去重成 `KIT_CSS`（21 个页面），items 只存 `cp` 键，避免同一段 CSS 复制几十份（页面从 725KB 降回 374KB）；
- 切主题时把所有已展开面板里的 iframe 重挂一次（色板是烘进 srcdoc 的）。

对比区**固定按深色皮渲染**：色板在页面加载（深色）时算一次就缓存住，切换主题不跟着变 —— 横向比较的前提是同一套底色，否则「同一个徽标在深色下描边、在浅色下实心」会让人误判成两种写法。

已知失真，页面上也写明了：图标是运行时 lucide 装上去的，静态片段里会缺；动态填充的图片没有 `src`，用演示图代替；`.js` 里的模板字符串（`${…}`、`' + idx + '`）静态求不了值 —— 落在正文里换成「示例」，落在标签内部就截到那个标签为止。

另外，抽出来几乎是空盒子的写法（网格墙、只做定位的包裹层）会在卡里补一句说明——它们的内容由 JS 填进去，静态片段里只能看到盒模型和背景，差异在尺寸/间距/圆角，要看效果得对照上面的演示。

### 14.5 侧栏不再跟着滚

原来 `.kit-index` 用 `position: sticky`，但 `html` 上被 `appearance.css` 挂了 `overflow: hidden auto`，Chrome 下 sticky 直接失效（实测滚 3000px 后侧栏 top 跑到 -219）。改成应用式布局：`.kit-shell { height:100vh; overflow:hidden }`，侧栏与主区各自 `overflow:auto`，主区滚动时侧栏 top 恒定（实测 before=17 / after=17）。≤900px 时退回普通文档流。

### 14.6 顺手修掉的一个抽取 bug

`balanced()` 里 `selfclose = tok.rstrip().endswith('/')` 永远是 False —— token 是含 `>` 的（`<path d="…"/>`），`rstrip()` 去不掉 `>`。结果每个自闭合标签都被当成开标签，深度只增不减，于是子树一路抽到文件末尾再被 2.2KB 截断：`progress-bar-status` 抽出来是 `<div …>准备中...<`（少了 `</div>`），按钮的卡里混进了整个工具栏。改为 `tok[:-1].rstrip().endswith('/')` 后，103 个写法里 101 个能抽到干净且闭合的片段。

### 14.7 画布节点壳改成接口，`canvas-color-tags.js` 不再耦合 DOM

用户点名的那处耦合已处理：`static/js/canvas-color-tags.js` 原来直接摸 `.node-head > div`（往节点头尾部塞按钮）和 `.node-head`（塞调色板），画布一换壳就断。

新增 `UIKit.nodeShell(el)`：把任意节点 DOM 包成稳定接口 —— `shell.actions`（尾部动作容器，缺则新建）/ `addAction(el, prepend?)` / `addOverlay(el)`（挂到头部的浮层，定位不受行高影响）/ `titleText()` / `status(text, state)` / `head` / `title` / `isUIKit`，结果缓存在 `el.__uiNodeShell`。它对两套壳都成立：新壳读 `.ui-node-head / .ui-node-title / .ui-node-actions`；老壳读 `.node-head / .node-title /` 尾部 flex 容器。**老壳只打 `data-node-actions="1"` 属性，不加 `.ui-node-actions` 类**，免得把行内写死的版式改掉。

`canvas-color-tags.js` 侧新增 `colorTagShell(element)`：有 UIKit 走 `UIKit.nodeShell`，没加载则退回一个最小实现，任何情况下都不再直接读 `.node-head > div`。`mountImageColorTag` 改用 `shell.actions`、调色板改 `shell.addOverlay()`、导航标题改 `colorTagShell(nodeEl).titleText()`。`canvas.html` 补了 `ui-kit.js`（在 `canvas-color-tags.js` 之前）。

双壳实测：legacy 标题读回「测试节点 v2」、标记落在 actions 里、调色板在头部、老壳容器 `display:flex` 未被改、`UIKit.node()` 的 `isUIKit=true`、`setStatus('完成')` 后文字正确、`nodeShell` 结果有缓存。三个文件 `node --check` 通过，`asset-versions.json` 同步。

### 14.8 全局复查：8 万条类名里漏掉的 4 组

按用户要求做了一次全库普查（`static/**/*.html` + `**/*.js`，269 文件 / 3799 个类名，扣掉 `ui-kit.css` 的 `.ui-*` 和页面已登记的写法，过滤 tailwind 工具类与状态类）→ 795 条仍在重复写、且组件库里没有的类名。挑出成组的补进原型页：

| 新增组 | 现存写法 | 规模 | 建议基准 | 落点 |
|---|---|---|---|---|
| 1.8 图标按钮 | `menu-btn` / `icon-btn` / `btn-icon` / `preview-icon-btn` | 4 套 112 处 | `menu-btn` | `.ui-icon-btn` + `--sm/--lg/--boxed/is-danger` |
| 1.9 设置行 | `setting-input` / `setting-title` / `gen-settings-row` / `setting-check` | 4 套 249 处 | `gen-settings-row` | `.ui-setting-row`（三列：标签 84 / 控件自适应 / 右侧附加） |
| 1.10 下拉菜单 | `anima-ctrl` / `anima-ctrl-menu` / `anima-ctrl-menu-item` / `prompt-filter-bar` | 4 套 174 处 | `anima-ctrl-menu` | `.ui-menu` + `UIKit.menu()`（含 `head/sep/check/is-active/is-danger`） |
| 4.7 对话气泡 | `bubble` / `bubble-row`（`.user/.assistant` 两套类名切换） | 2 套 8 处 | `bubble` | `.ui-bubble` + `--me/--code`，归属交给 `.ui-bubble-row--me` |

另外 4 条是现有组的补充变体，已并入对应组：`asset-btn`（5/89）→ 按钮；`prompt-chip`（5/21）→ 分段标签；`progress-bar-track`（10/10）+ `progress-bar-wrap`（9/9）→ 进度；`masonry-item`（16/23）→ 图片网格。

顺带补了两件影响「能不能看出真实外观」的事：

1. **图标补齐**：预览 iframe 里 `<i data-lucide="zap">` 原本是空的（lucide 是运行时装的），122 张卡看着像空白。改成父页面加载一次 `lucide.js`，iframe 里用父实例把 `[data-lucide]` 换成 SVG（kebab-case → PascalCase 查找，`stroke-width:1.7`）。全页 iframe 里的 SVG 从 13 个涨到 115 个。
2. **JS 里拼出来的写法**：`setting-title` / `setting-input` / `setting-check` / `bubble` 这几条只存在于 `className=` 或带 `${}` 的模板串里，静态抽不到片段。抽取脚本加了 `MANUAL` 覆盖表，按原代码的元素与类名手工还原一份，仍然 link 该页面自己的样式表渲染 —— 看到的是真实外观，不是示意图。

### 14.9 交互层：把「五态」变成共享层的硬约束

参考 firework studio 的设计词典做法（一次只改一个变量、前后同屏、结论能复制带走），把交互从「各页自己写」收进共享层：

- **五态定义**：常态 / 悬停 / 按下 / 聚焦 / 禁用。真实页面只靠原生伪类；`.is-hover / .is-pressed / .is-focus / .is-disabled` 是**同效状态类**，只给文档页、触屏模拟和自动化测试用。
- **`ui-kit.css §18`**：统一 `140ms` 过渡（background / color / border / box-shadow / transform）；`:focus-visible` 2px 强调色聚焦环（鼠标点不出现）；按下按控件类型分级（按钮 1px 下压、图标按钮 scale .9、复选 .97、开关钮变宽跟手）；24px 图标按钮用 `::after` 把命中区补到 32px；`@media (hover:none)` 关掉悬停高亮；`prefers-reduced-motion` 一律关位移。
- **悬停反差**：深色皮下只换背景几乎看不出来，所以 `:where(.ui-btn):hover` 同时把边框提到 `--ui-line-strong`、文字提到 `--ui-text`（用 `:where()` 压低特异性，danger / ghost 等变体仍能覆盖）。
- **`UIKit.menu()` 键盘**：打开时焦点落在当前项，↑↓ 换项、Home/End 首尾、Enter 触发、Esc 关闭并把焦点还给触发器、Tab 关闭、禁用项跳过、点外面关闭。实测：首项 A → ↓ 到 B → End 到 D（跳过 disabled C）→ Esc 关闭且焦点回到触发器。
- **每组「复制修改指令」按钮**：把这一组的 `现状写法 + 规模 + 位置 + 基准 + 五态要求` 拼成一段话复制走，可以直接交给 AI 或人照着改——对应参考站点的「修改指令」。

### 14.10 双视图：给人看「效果」，给 AI 看「现状」

用户反馈原页面「信息太密、大部分是 AI 才需要的」。改成两个视图，右上角一键切，选择记在 localStorage：

- **看效果（默认）**：只留 `组名 + 5 个数字 + 可点的统一后演示 + 1.4 的改前改后卡 + 五态表`。隐藏：写法清单 chips、现状位置、源码、结构图、对比卡、`文件:行号`、类名清单。
- **看现状 / 给 AI**：原有全部内容（29 组变体对比 + 代码 + 位置 + 复制指令）。

每组数字固定四格，另加一格该组真正的变化点：`写法 7 → 1`、`重复处数 242 → 1`、`交互状态 1–2 → 5`、`过渡 各异 → 140ms`，再加如 `24 → 32px 点击区`（图标按钮）/ `18 → 24px 勾选框` / `开 → 可键盘`（菜单）/ `hover 才显 → 常显`（画布节点）。

### 14.11 「整合后长这样」铺到每一组

原来只有 1.4 有这张面板，用户要求「每一项都要有」。做法是数据驱动，不再手写 29 段 HTML：

- 页面 JS 里一个 `KIT_AFTER` 对象：`{ 组名: { sub: 一句话结论, cards: [{ t, c, h, f }] } }`（`t` 卡片标题、`c` 类名、`h` 实例 HTML、`f` 替代的旧写法；节点组用 `node: {…}` 交给 `UIKit.node()` 生成）。
- 渲染器按 `data-kit-group` 找 section，插到该组 `.kit-demo` 之后；已有 `.kit-after`（1.4 静态版）就跳过。当前 33 个 section 全部有面板，共 58 张卡。
- 卡片里的示例是真控件：`[data-kit-toast]` 点出 toast，`#kitAfterConfirm` 打开 `UIKit.confirm()`。
- 新增 4 组面板：`2.5 表格与分隔`、`5.1 组合·参数区`（同一参数区换到视频页只换字段）、`5.2 组合·任务队列`、`5.3 组合·结果画廊`。
- `.kit-after-card > header` 的类名串改为单行省略，长类名不再把标题挤断。

### 14.12 组件层收口（先组件、后排版）

用户要求"先把组件做扎实，排版以后再说"。这一轮只动共享层，不动任何页面版式。

**发现的根因**：项目里有三张都会命中 .ui-* 的样式表，各定一套尺寸——
studio-ui.css（按钮 44 / 输入 42 / 图标按钮 40）、studio-controls.css（用 `html body .ui-switch` 把开关强改成 32×18）、ui-kit.css（只补变体）。同一行里按钮比输入高 2px、开关忽大忽小，就是因为三处各说一套。

**做法**：在 ui-kit.css 末尾加 §19，只做覆盖，不删旧规则（整段可删即回退）。

- 尺寸标尺：`--ui-ctl-h: 42px`（按钮 / 输入 / 下拉 / 图标按钮同一行必须齐）、`--ui-ctl-h-sm: 34px`、`--ui-ctl-hit: 32px`。实测：按钮 42 = 输入 42 = 图标按钮 42，tab 40，分段 34，勾选行 32。
- 命中区：勾选/单选行高 32，开关 ::after 外扩到 40×32，图标按钮 28 号也够 32。
- 三态补齐：输入/下拉 禁用与只读、分段/标签页 禁用、开关 禁用，统一透明度且不再响应 hover。
- 开关不再自造尺寸：生产值 32×18 由 studio-controls.css 决定，`--sm` 才定 28×16；删掉了会让滑块冲出轨道的 `aria-checked → translateX(20px)`。
- 新增两个 API：`UIKit.tabs(el)`（`.ui-tabs` / `.ui-seg`：←→ ↑↓ Home/End 切换、aria-selected、罗浮 tabindex）、`UIKit.switch(el)`（role=switch、空格/回车切换、aria-checked 同步、禁用自动 tabIndex -1）。实测：ArrowRight 切到第二项并聚焦；空格把 aria-checked true→false 且 input.checked 同步；点轨道只切换一次（不双触发）。

**还没做**（组件层的下一步）：自定义下拉面板、表格的空/加载/横向滚动、toast 带动作按钮、浅色主题下的对比度复核。

### 14.13 对照 Firework Studio 设计词典补齐 4 条规范

用户问「有没有参考那个设计网站」。诚实回答：之前只借了它的**方法**（一次只改一个变量、前后同屏、可复制指令），**尺寸数值不是它的**，而是项目三张样式表 + 触摸尺寸下限。这一轮把它四条「修改指令」原文调出来逐条对齐（`ui-kit.css §21`）：

| 词条 | 它的原文要求 | 之前 | 现在 |
|---|---|---|---|
| 悬停显现 hover-reveal | `:hover` 与 `:focus-within` 都显现，无悬停设备常显，空间预留不推文字 | 只有 hover；键盘用户看不见操作 | 补 `:focus-within`（实测聚焦后 opacity 0→1）+ `(hover:none)` 常显 |
| 禁用态 disabled-state | 不能只降透明度，要真正停止响应；`aria-disabled` 与原生同效 | 只有 `:disabled`，`aria-disabled` 不生效 | `aria-disabled` 也 0.45 + `pointer-events:none` + not-allowed（需 `html body` 提权并 `!important`，否则被 appearance.css 覆盖） |
| 加载态按钮 loading-button | 立即 pending、**固定原宽度**、`aria-busy`、阻止重复提交 | 改文字为「生成中」，宽度 54→90 抖动 | 文字留位透明 + 绝对定位转圈，实测 54→54 不变；`aria-busy` + `disabled` + `aria-label` 播报，结束后复原 |
| 弹窗与抽屉 modal-vs-drawer | 明确关闭入口 + 关闭后焦点返回 | 抽屉只能点遮罩/Esc，焦点丢失 | 头部加 ✕（触摸端 44px）；关闭后 `activeElement` 回到触发按钮（实测回到 `#kitAfterSheet`） |

另外两条只落成文案建议，不改代码：按钮主次（一屏一个实心主按钮）、开关与复选框（立即生效用开关、统一提交用复选框）。新增 API：`UIKit.busy(btn, on, label)`。

### 14.14 把「规范」写进页面：每组先查词典再动手

用户要求「不要一开始就完全自己设计，规范要写进页面，我和其他 AI 优化时都能看到」。落地三处：

1. **每组一行 `.kit-spec`**（`ui-kit.css §22`，两个视图都常驻、不参与显隐）：`规范 → 词条（可点开原站）→ 原文要求 → → 我方：已对齐/部分/未做`。
2. **「0 · 使用约定」里的总索引表**：33 组 × 词条 × 原文 × 落地，一眼能查到「这个组件该按什么做、我们差在哪」。效果模式下也强制显示（`body.kit-effect-mode #sec-usage .kit-spec-index`）。
3. **`docs/ui-kit-spec.json`**：机器可读版，给别的 AI 直接读；`ui-kit.css` 头部约定第 5 条指向它。

映射只写真实读到的词条与原文，读不到原文的（等宽数字 / 语义色 / 行内对比 / 弱化文字）只放词条链接不编引文。当前状态统计（33 组）：**已对齐 21 组、部分 10 组、未做 1 组（下拉 combobox）、词典无专属词条 1 组（步进，按 §19/§20 标尺）**。

顺带纠正一处：词典「点击热区」示例是 **20px 图标 / 48px 热区**，我们触摸端取 44px，差 4px —— 已在按钮组 fit 里标注。

### 14.15 按词典做完三件「部分」：同心圆角 / 中间截断 / 表格空态

三组 spec 状态从「部分」翻成「已对齐」，都按词条要求做，不是凭感觉调数值。

1. **同心圆角（radius）** — `ui-kit.css §23.1`
   - 外层仍是 `--ui-r`（默认 16），内层改为 `--ui-r-nest = max(4px, 16 − 8)` = **8**；贴边内容 `--ui-r-flush = max(2px, 16 − 1px 边框)` = **15**。
   - 生效对象：`.ui-card .ui-card`（卡片套卡片，自动生效，不用改页面）、`.ui-card--nest`、`.ui-card-body--flush > :first-child/:last-child`（贴边图片、贴边表头）。小控件（tile 12px）不参与，否则会被压成直角。
   - 踩坑：`appearance.css` 用 `html[data-appearance-radius] body :is(.ui-card) { border-radius: var(--ui-r) !important }` 统一刷圆角，普通覆盖全部失效；必须 `html body .ui-card .ui-card[class]` + `!important` 才拿回优先级（`[class]` 是提权用的，别删）。
   - 夹下限是为了外观系统切到 crisp（`--ui-r:6px`）时不会算出负圆角。

2. **文件名中间截断（middle-truncation）** — `UIKit.middleName(text)`
   - 返回两个 span：`.ui-fn-a`（可缩、末尾省略号）+ `.ui-fn-b`（不缩、保住扩展名）。
   - 名字短于 `keep+6` 时原样返回纯文本，不加多余省略号；没有扩展名时保最后 6 个字。
   - 触屏/键盘：整行 hover / focus-within 时尾段提亮，配合 `title` 给全名。

3. **表格空态 / 加载态（empty-state + skeleton）** — `UIKit.tableState(tbody, { state })`
   - `loading`：生成 3 行 `.ui-table-sk` + `.ui-sk` 骨架，`tbody[aria-busy=true]`；触摸端不动画（省电），`prefers-reduced-motion` 同样静态。
   - `empty`：一行 `colspan` 空态，图标（CSS 画的虚线框，不用 emoji）+ 标题 + 一句「这里会有什么 / 下一步」+ 一个主按钮。
   - `rows`：第一次调用时把原 innerHTML 存进 `tbody.__kitRows`，还原用。
   - 顺手补 `.ui-table-wrap`（窄屏横向滚动，≤720px 时表格 `min-width:520px`）。

验证（内置浏览器实测）：改前 媒体 0/内卡 16 → 改后 媒体 15/内卡 8；文件名 258px 内容挤进 212px 后出现「头省略 + .png」；表格三态切换行数 3→3 骨架→1 空态→3，`aria-busy` 同步。

### 14.16 交互反馈：悬停 / 按下 / 图标过渡 / 两段式代替弹窗

用户要求「按键加点悬停、图标加动态转换、点击切换有转换效果、能用两段式就别弹窗」。词典里没有 press / easing 词条，所以只用真实存在的两条做依据：**spring**（轻微回弹可以表达弹性，过强则会让界面显得不稳定）与 **directional-motion**（进入与返回使用相互呼应的方向），确认类用 **approval-gate**（在对外执行之前停下来，让人看清范围并决定继续或拒绝）。

1. **悬停 / 按下**（`ui-kit.css §24.1`，只在 `(hover:hover) and (pointer:fine)` 生效）
   - 悬停 `translateY(-1px)` + `0 6px 16px -6px` 阴影；按下 `scale(.98)` + 80ms 硬回位；图标按钮不位移，只让图标抬 1px。
   - 触摸端不加 hover，沿用既有 `scale(.985)`。

2. **图标过渡**（`§24.2` + `UIKit.swapIcon(btn, html)`）
   - 旧图标 `rotate(-90deg) scale(.55)` 缩退 → 新图标 `rotate(90deg)` 起手转进来，进出方向呼应（directional-motion）。
   - 只动 `.ui-ico` 盒子，按钮宽度不变；连点时 `__swapping` 锁住，不叠加动画。
   - `UIKit.iconToggle(btn, { onHtml, offHtml })` 负责两套图标 + `aria-pressed` 往返；句柄 `.set(bool)` 可外部驱动。
   - `prefers-reduced-motion` 下全部静态。

3. **切换类控件的过渡**（`§24.1b`）：seg / tab / menu-item / switch 的 background、color、transform 统一走 `--ui-t-fast`，不再硬跳。

4. **两段式确认**（`§24.3` + `UIKit.twoStep(btn, o)`）
   - 第一次点：进入 `.is-armed`（红底 + 2px 倒计时条 + 文案换「确认」），不执行任何事；第二次点才执行；3 秒不动、按 Esc 或失焦自动取消。
   - 按宽度锁定 `min-width`，armed 前后按钮尺寸不变，整排不跳。
   - 用于：任务删除、清空历史、文件队列的移除键（✕ → ✓）。弹窗只留给「有后果、要看清范围」的对外操作；3.4 组说明里已写明这条边界。

验证：`删除` 点击后 `is-armed`、`uiArmedCountdown` 动画在跑、宽 60→60 不变；再点执行并复原 + toast；文件行移除键 26px 不变、✕→✓、再点淡出移除。

### 14.17 交互反馈不许改盒子：宽高锁死，禁止错位/重叠

用户要求「按键和界面交互不要导致按键宽度高度变化，导致错位、重叠」。逐条排查后按三种手段修掉：

1. **两态文案叠格子**（`ui-kit.css §24.2b` + `UIKit.swapLabel(el, a, b)`）
   - `收藏 / 已收藏` 这类会变字的按钮，两个标签都渲染进 `.ui-swap-label`（`inline-grid` + `grid-area:1/1`），可见性切换，宽度 = 两者最宽值。
   - 效果：`收藏 ⇄ 已收藏` 按钮恒为 97px，旁边按钮位置不动（实测 left 不变）。

2. **两段式锁盒子**（`UIKit.twoStep`）
   - 进场时记录 `offsetWidth/offsetHeight`，arm 与复原全程用内联 `width/height` 钉死，并把 `padding-left/right` 归零、`overflow:hidden`、`flex:0 0 auto`、`white-space:nowrap`。
   - 原来用 `min-width` 只能防缩不能防涨；现在 `删除 60×42`、`清空历史 86×42`、文件移除键 `26×26` 在待确认前后完全一致。
   - 文案比按钮宽时用省略号截断，不撑开。

3. **加载态不插元素**（`§24.2b`）
   - `is-loading` 时不再往按钮里插 spinner：有静态 spinner 就用静态的；没有就用 `::before` 绝对定位的转圈，文字 `color: transparent` 保持占位，宽高不变。
   - 用 `:has(> .ui-spinner)` 区分两种情况，避免「静态 spinner + 伪元素」双圈。

4. **附带修掉的坑**：`UIKit.swapIcon` 原来在动画 130ms 内连点会直接丢弃第二次，导致「图标停在旧态、文字已切换」。改为 `__pending` 队列：动画跑完接着换到最新目标，状态与图标始终一致。

5. **本来就不改布局的**：hover 抬 1px / active 缩 2% 走 `transform`；开关的滑块拉宽是绝对定位；图标切换只换 `.ui-ico` 内部，盒子固定 16px。

实测（内置浏览器，点击前后 getBoundingClientRect 对比）：star 97×42、play 84×42、chevron 42×42、motion 97×42、删除 60×42、清空历史 86×42、文件移除 26×26、动态加载态 1144×42 —— 全部 `w/h/left` 不变，相邻元素 `left` 不动。

### 14.18 图标化 / 二元控件收编 / 内容卡四态

三条诉求：文字按钮补图标、只剩两个固定选项的下拉改成开关、图片卡（游戏角色/场景/道具）的悬浮与选中要各自有反馈。

**1. 图标槽（`ui-kit.css §25.1`，`.ui-btn--ico` + `.ui-btn-text`）**
- 文字按钮加图标时，图标占固定 16px，不参与文字宽度变化；`gap:7px`。
- 并排「下载 / 重命名 / 复制 / 删除」图标中线对齐，不再用 emoji 手调字号。
- 按下动效分主次：主按钮 `inset` 阴影沉入，次要按钮只回弹，图标按钮额外缩 0.86 并转 -6°；都走 `transform / box-shadow`，不改盒子。
- 演示：1.1 组新增两排同题对照（有图标 / 纯文字），另补「静音 / 锁定」两个纯图标切换，验证状态图标配合 `aria-pressed` 与 `aria-label` 一起换。

**2. 两个固定选项不做下拉（`§26`，`.ui-toggle-row` / `.ui-seg--pair`）**
- 判据（switch-vs-checkbox / tabs-vs-segmented）：布尔立刻生效 → 开关；两个有名字的模式 → 2 段分段；三项以上或会继续加 → 才用下拉。
- 1.3 组加了「改前 / 改后」并排：左列两个原生 2 项 select，右列 `开关 + 2 段`，标出存量 `game-workbench.html:114`、`setting/api-settings.html:1058`、`app/skill-library.html:1688`。
- `.ui-seg--pair` 两段等宽（`min-width:84px`），切换只换底色，宽度不变。

**3. 内容卡 / 游戏卡（`§25`，`.ui-media-card`）**
- 四套状态各给不同反馈，全部只动 `transform / opacity / box-shadow / filter`：
  - 悬浮：抬 2px + 柔影 + 缩略图 `scale(1.045)` + 底部浮层操作淡入（`hover-reveal`，`focus-within` 与触摸端常显）；
  - 按下：`translateY(0) scale(.992)`，90ms，立刻有回落感；
  - 选中：`inset 0 0 0 2px accent` 内环 + 右上角勾填实 + 缩略图 `brightness(.94)`；
  - 锁定：`opacity .45` + `pointer-events:none`；加载：媒体区扫光。
- **关键**：选中不用 `border` 从 1px 变 2px —— 那会把卡片撑大 2px、整排错位；一律用 `inset` 阴影。实测选中前后 147×156 / 124×156 完全一致。
- 状态点收成 6px 圆点（`status-dot`），不再用整块彩标压文字；卡片底部两行固定，`card-bottom-alignment` 保证并排时操作行不乱。
- `UIKit.cardGroup(root,{multi})`：点击切换、单选互斥（再点取消）、多选叠加、Enter/Space、←/→ 移焦点；`selected()/pick()/set()` 三个方法。
- 存量对照：`asset-manager.css:220-224`（素材卡悬停抬 1px / 选中 1px 外扩阴影）、`453-463`（提示词卡只有阴影 + 图片放大）、`library-gallery-ui.css:18`（LoRA 卡选中 1px border）——三处三种说法，统一到 `.ui-media-card`。
- `KIT_AFTER.card` 补第 4 张卡「④ 内容卡三态」；`KIT_SPEC.card` 词条从 3 条扩到 6 条（加 card-bottom-alignment / hover-reveal / status-dot）；`KIT_SPEC.select` 加 switch-vs-checkbox / tabs-vs-segmented，fit 改成「判据已对齐、存量尚未替换」。

**仍待办**：3 处两项下拉只在原型页演示了改法，真实页面未改；`.ui-select` 的 combobox（选项多可搜）仍未做。

### 14.19 滑条 + 参数框（双向同步组合控件）

连续参数除了「滑条 + 只读数字」的 `.ui-range-row`，新增可直接敲数字的组合控件 `.ui-slider-field`。

**结构（`ui-kit.css §1.5`）**
- `.ui-slider-field`（列：标签头 + 主体）→ `.ui-slider-head`（`.ui-slider-label`）+ `.ui-slider-body`（`.ui-range` 滑条 + `.ui-slider-value` 数字盒）。
- 数字盒 = `.ui-slider-value` 内放 `.ui-slider-input`（`type=number`，去原生 spin 按钮）+ 可选 `.ui-slider-unit`。
- 滑条 `flex:1 1 auto; min-width:0` 优先收缩；数字盒 `flex:0 0 auto; min-width:62px` 不被挤窄；窄宽（≤480px）盒收到 56px；节点体内紧凑档 48px / 30px 高 / 11px 字。

**行为（`UIKit.sliderField(root, opts)`）**
- 双向同步：滑条 input → 数字框；数字框 change / Enter → 滑条；边界钳制到 min/max，按 step 取整，小数精度随 step（`.01` → 两位）。
- `--p` 由组件自己写，轨道填充不再每页算 gradient；`onInput(v)` 回调；返回 `{ el, set(v) }`。
- 动效只动 `transform`：悬停拇指 `scale(1.14)`、按压 `scale(1.05)`、过渡 `--ui-t-fast`；聚焦 `:focus-visible` 2px 主色环；交互前后盒宽高不变（实测 1055.4 / 78.5 / 32.6 完全一致）。
- 演示：1.5 节两例（0–100 整数带 `%` 单位、0–1 两位小数）；`KIT_AFTER.stepper` 补第 ③ 张卡；after 卡片里的实例由 `.kit-after .ui-slider-field` 批量接线。

**待办**：存量页面滑条旁只读数字 / 滑条与输入框各写一套不同步的写法，迁移时换成 `.ui-slider-field`。
