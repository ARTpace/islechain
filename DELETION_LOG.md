
## 2026-12-02：对话页「小队与角色」改用人设库，删掉自带的第二套界面

选人 / 编队 / 改模型技能提示词统一走 `PersonaLibraryEmbed`（`skill-library.html?embed=1&mode=pick`），`chat-party-picker.js` 只留队伍状态和入口，两边界面从此只有一份。

- `static/modules/chat-party-picker.js`：删掉小队栏、角色卡网格、右侧设定（模型 / 技能 / 提示词）的自绘与全部 DOM 交互；保留 `state`、`paint`、`chatSyncPartyFromConversation`、`avatarOf`、`nameOf`。736 行 → 158 行
- `static/app/generation-workspace.html`：删掉空的 `#chatCollabMenu` 容器（面板由人设库浮层承担）
- `static/css/chat-party.css`：删掉 `.wb-*` 工作台样式、`.collab-*` 旧面板样式，以及只为旧面板服务的 `.chat-party-menu` 定位规则；951 行 → 476 行。派工卡 / 队员卡 / 成品图样式保留
- `static/modules/persona-library-embed.js`：pick 模式同时接 `persona-library:party`（库里「设为对话用的小队」），不必再点一次「选这个角色」

回归：`tests/test_chat_party_picker.cjs`（新增：选中 / 设队 / 取消 / 被页面拦下 / 会话回填）、`tests/test_workspace_modules.cjs`、`tests/asset-versions.test.mjs`。

## 2026-11-01：移除旧独立抠图工作流

用户确认整合后删除旧文件；所有抠图入口已使用 `workflows/cutout/matting.json`。

- `workflows/一键抠图.json`
- `workflows/一键抠图.config.json`
- `workflows/文字抠图.json`
- `workflows/文字抠图.config.json`
- `workflows/SDmatte-1.json`
- `workflows/SDmatte-1.config.json`
- `workflows/cutout/lucida.json`
- `workflows/cutout/lucida.config.json`
- `workflows/cutout/birefnet-general.json`
- `workflows/cutout/birefnet-general.config.json`
- `workflows/cutout/birefnet-hr-matting.json`
- `workflows/cutout/birefnet-hr-matting.config.json`
- `workflows/cutout/birefnet-toonout.json`
- `workflows/cutout/birefnet-toonout.config.json`
- `workflows/cutout/fey-no-bg.json`
- `workflows/cutout/fey-no-bg.config.json`
- `workflows/cutout/sam3.json`
- `workflows/cutout/sam3.config.json`

同步移除用户工作流目录中内容一致的旧副本；保留内容有修改的副本。相关回归检查见 tests/test_image_cutout.py。


## 2026-11-01 Duplicate model consolidation

- Z-Image-Enhance uses qwen_image_vae.safetensors; removed identical models/vae/ae.safetensors.
- Rembg branch uses BiRefNet-general.safetensors via ComfyUI extra_model_paths.yaml; removed identical models/BiRefNet/General.safetensors.
- Retained canonical weights under models/RMBG/BiRefNet and models/vae. Original workflows backed up at H:\AI-Tools\ComfyUI_TE\model-dedup-backup-20261101-021943.
- Validation: 18 cutout tests passed, full SHA-256 equality and startup path resolution checked. No inference run. Restart ComfyUI to load new search path.

## 2026-11-05 移除旧版 3D 预览节点

- 删除 static/nodes/model3d/index.js 及页面加载、初始化和独立渲染入口，统一使用模型资产节点。
- 旧 model3d 数据打开时原地迁移，保留 ID、坐标、模型文件和连线；迁移失败保留原数据并提供重试。
- 避免迁移项目时自动补出整套游戏工作流节点。
- 备份分支：backup/clean-20261105-legacy-model3d；旧模块工作区备份：.backups/legacy-model3d-20261105/index.js。
- 验证：模型资产及材质复用专项测试通过，三个受影响 JS 文件语法检查通过，独立旧模块引用搜索无残留。未运行全量测试或真实页面视觉验收。


## 2026-11-30 — generation/video source reduction

- Scope: `static/app/generation-workspace.html`, `static/app/litevideo.html`; no UI redesign or dependency removal.
- Unified textarea/contenteditable reference-menu rendering, navigation, selection and dismissal; retained separate caret and insertion adapters.
- Removed duplicate lightbox initialization and unreferenced legacy artist/character helper wrappers and preset prompt cache. Retained live character/preset indexes and the conservative external compatibility helper.
- Production-source reduction from the exact pre-edit snapshot: 161 lines (1.16%), 7,062 UTF-8 bytes with LF-normalized comparisons. Tests and backup artifacts are counted separately; no code was merely relocated.
- Verification: `test_video_ref_mentions.cjs`, five `test_generation_prompt_library.cjs` cases and inline-JavaScript parsing passed. Browser interaction and generation were not run in this batch.
- Recovery: `artifacts/code-reduction/20261130-233831/` holds the exact dirty-file baseline and before/after measurements; `backup/clean-20261130-233831` retains the HEAD reference. Preserve unrelated local changes when restoring.
- Existing trailing blank lines in generation-workspace remain; no unrelated formatting cleanup.


## 2026-12-01 — shared tool workflows and dialogs

- Five tools (2dstyle, cgstyle, kuotu, rmbg, textmatting) now share image-task lifecycle, preview placeholders, output archival/history and race-safe uploads. Tool parameter adapters, custom controls and image-processing branches remain page-owned.
- Shared the identical 2D/CG refinement graph with their distinct defaults. Preserved exact submitted workflows; the differential adapter test also covers both outpaint scale branches.
- Consolidated five single-field dialogs in text-dialog.js; retained the settings-specific classes, maxlength, empty-string/cancel semantics and focus restoration.
- Removed ten overwritten legacy GALLERY_CONFIG declarations; GalleryList owns the initial history load and pagination. Six image tools share shell realtime events; standalone pages retain a reconnecting socket. Generated gallery bundle matches edited sources.
- Measurement (including added shared code and generated bundle): net 731 production lines and 33,790 LF-normalized UTF-8 bytes removed. Authored source excluding the generated bundle: 761 lines / 35,516 bytes. Five image-tool pages shrink from 2,423 to 1,913 lines (21.05%); these page-only figures exclude shared-module growth, which is included in the overall net figures. Tests, synthetic fixtures and snapshots are not production source. Concurrent unrelated avatar changes in skill-library.html are preserved and excluded from attribution.
- Verification: shared image-task/dialog/upload-race/gallery tests, RMBG clear and upload-entry tests, exact workflow comparison with the pre-edit snapshots, shell reconnect/subscriber, workspace loading, page lifecycle/background work and restart readiness checks passed. Syntax checks cover modified modules and affected tool-page scripts.
- Browser-only checks: five image-tool pages initialize; a synthetic image preview is displayed; TTS library opens/closes; the actual ComfyUI import dialog displays the default name and cancels without creating a workflow. Browser session is unauthenticated, so RMBG model discovery is blocked by the existing login requirement; no real generation was submitted. No native desktop interaction.
- Recovery and detailed measurements: artifacts/code-reduction/20261201-000400/ (exact dirty-source snapshots, baseline.json, result.json); HEAD reference backup/clean-20261201-000400. No Git commit or unrelated cleanup.
