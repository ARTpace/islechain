# 人设库界面开发记录

> 更新：2026-12-02。范围：人设库字号缩放、人设文案中文化、提示词 Markdown 预览与放大编辑。
> 上位规则：[AGENTS.md](../AGENTS.md)；功能索引：[CODEMAP.md](../CODEMAP.md) 角色详情条目；UI 细则：[ui-design-rules.md](ui-design-rules.md)、[公共模块索引](shared-module-catalog.md)。

## 1. 字号层级统一（2026-12-02）

- 字号缩放实现只在 `static/js/theme.js`（StudioText）。原跳过规则用精确类名，只命中对话生图；其他界面的 `nav-item` / `ui-btn` / `lv-chip` 等自定义类未覆盖，放大档把按钮撑大。
- 改为语义规则 + 前缀匹配：跳过多类 role、可点击 `div/span`（排除弹层容器）、`contenteditable`、`icon/ico` 前缀、`data-lucide`、`chip/-tag/badge`、`ui-*`、log 容器；标签层跳过 `PRE/CODE/KBD/AUDIO`。
- 写死字号：CSS 里 `font-size … !important` 压不过 JS 普通内联声明，改 `applyTextSize` 用 `style.setProperty(..., 'important')`，清除用 `removeProperty`。行高仍用 Range 实测锁 px。
- 两个未加载 theme.js 的独立页 `content-preview-demo.html`、`cutout-approve.html` 补引用；6 个无引用的页面是 `location.replace` 跳转壳，无需处理。
- 验证：`node --check static/js/theme.js`；改脚本后跑 `node scripts/asset-versions.mjs` 重算全站 `?v=`，`--check` 0 stale，`node --test tests/asset-versions.test.mjs` 通过。未做浏览器逐页截图核对。

## 2. 人设文案中文化（2026-12-02）

- 数据文件 `C:/Users/zhengyuliang/AppData/Roaming/islechain/ability-library/personas.json`（用户运行时数据，96 个人设），非仓库资源。备份 `personas.json.bak.20261202-135341`。
- 49 个 `source=studio` 人设的 description / prompt 全英文；已翻 5 个样本（sound-designer、ai-programmer、accessibility-specialist、unity-dots-specialist、godot-csharp-specialist），保留 Markdown 层级、代码块、Godot/Unity API 专有名词；其余 44 个待验收后推进。
- 3 个残留英文名改中文（`prototyper→原型设计师`、`qa-tester→测试工程师`、`world-builder→世界观架构师`），id 不动。全库仅剩 `chat:default` 的 `Anima`（默认助手标识，未改）。
- 验证：JSON 解析通过、代码围栏配对、标题层级完整。修改的是真实用户数据，未触碰接口与生成流程。

## 3. 提示词 Markdown 预览与放大编辑（2026-12-02）

- 用户要求把纯文本 Markdown 变成可读排版，并在文本框右下角提供放大查看/编辑入口。四处目标：人设库详情「怎么做事」、角色详情「角色指令」「角色规则」。
- 渲染复用 `static/js/canvas-agent-markdown.js` 的 `CanvasAgentMarkdown.render`（先转义后渲染，见 CODEMAP 画布 AI 对话条目），没有新写解析器；弹窗外壳复用 `<dialog class="ui-modal">` 与 `.ui-modal-card/head/body/foot`。
- 人设库 rail：`railState.promptPreview` 控制预览/编辑，切换按钮 `data-prompt-toggle`；角色详情：`renderSetup` 内 `mountMdField(card, textarea)` 用 `replaceChild` 互换 box/textarea，保存后 `toPreview()` 回预览。
- 编辑/预览两态锁 200px 等高（`css/persona-library-rails.css` 末尾），避免切换跳动；`resize:none` + 内部滚动。
- 右下角展开按钮用 `ICONS.expand`（并入页面图标常量，遵循统一 Lucide SVG），`.md-field-wrap` 相对定位承载；顶层 `openBigText(title, textarea, afterSave)` 打开 `<dialog id="bigTextDialog">`，提供编辑/预览 tab、字数、保存/取消；Esc／点遮罩关闭、焦点归还按公共弹窗语义。
- **复用取舍**：`StudioTextDialog.ask`（`static/modules/text-dialog.js`）是人设库已有消费者的单字段输入弹窗，但只创建单行 `<input>`，不支持多行 textarea、Markdown 预览与字数，能力不足。按复用顺序评估后保留页面专属弹窗，没有复制该函数，也没有把它改成多用途公共组件。
- **未做**：浏览器交互验收（展开弹窗、保存回写、Esc/遮罩/焦点）尚未在真实页面操作核对；本批只做内联 JS 语法检查与 `node --test tests/asset-versions.test.mjs`。
- 改动后重算版本戳：`node scripts/asset-versions.mjs`，`--check` 0 stale。

## 4. 待办

- 其余 44 个 studio 人设的 description / prompt 翻译，口径按第 2 节样本。
- 在浏览器核对预览/放大弹窗的键盘、遮罩、窄屏与保存回写行为；若要新增交互配方，按 `ui-design-rules.md §2.1` 补 `docs/ui-kit-spec.json` 词条映射与组件库展示。
