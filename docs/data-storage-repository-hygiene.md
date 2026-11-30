# IsleChain 数据存储与仓库卫生优化方案

- 日期：2026-11-29
- 状态：核心路径迁移与打包防护已实施；NSIS 构建及安装载荷验收通过；系统实装、Git 索引与历史仍待专项处理
- 适用范围：`H:\AI-Tools\islechain` 源码仓库、Windows 桌面安装包、本地运行与开发工具

> 本轮已修改代码、忽略规则和自动化测试，并使用临时 `ART_CANVAS_HOME` 验证迁移与覆盖层；未删除旧数据、未变更 Git 索引、未重写历史、未轮换凭据、未提交或推送。文中出现的凭据均只描述类型和位置，不记录任何密钥、token、口令或用户内容。

## 1. 背景与目标

IsleChain 已经建立了统一的用户数据目录机制：默认使用 `%APPDATA%\art-canvas`，并支持通过 `ART_CANVAS_HOME` 覆盖。当前真实用户目录约为 0.6 GB，生成图、上传素材、会话、画布、账号、API 配置、SQLite 账本和日志等核心数据已经迁出项目。

但审计同时发现两类问题：

1. 少数模块仍通过 `__file__`、`ROOT`、`BASE_DIR` 或项目相对路径写入可变数据，导致源码目录被污染，桌面安装到 Program Files 后可能写入失败。
2. Git 历史、本地实验目录和桌面打包暂存区中残留凭据材料或用户内容。忽略规则只能防止新文件进入索引，不能清除已经跟踪的文件和历史 blob。

本方案的目标是：

- 将所有用户可变数据统一写入用户数据目录。
- 将可重建缓存和临时文件移出源码仓库。
- 保证安装包只包含源码、运行依赖和可公开分发的基线资源。
- 清除当前索引中的误跟踪文件，并补齐 `.gitignore`。
- 对 Git 历史中的凭据先失效，再在获得明确授权后清理所有引用。
- 提供可验证、可回滚的实施步骤，避免用破坏性 Git 命令处理混有用户工作的目录。

### 1.1 本轮实施状态

| 范围 | 状态 | 落地内容 |
| --- | --- | --- |
| 统一路径底座 | 已完成 | `user_data_dir()`、`user_cache_dir()`、`temp_dir()` 与 `ability_path()` 统一定义数据层级 |
| 旧数据迁移 | 已完成 | 复制、SHA-256 校验、冲突不覆盖、源副本保留、迁移清单；源指纹结合目标存在性与冲突状态幂等，并处理并发创建竞争 |
| 备份 / 恢复 / 冲突入口 | 已通过 | `core/user_backups.py` 提供带清单与哈希的 ZIP 备份、恢复预览和安全合并；`routers/user_data.py` 仅允许本机管理员调用。迁移冲突可查看并按原来源重试，默认不覆盖现有数据 |
| Rodin / Tripo | 已完成 | 配置、任务、统计、重做与 Tripo 私有状态改用户目录；启动时安全合并旧副本 |
| 智能提示词 | 已完成 | 内置预设只读，用户覆盖层优先；重排和替换导入不再复制或删除内置基线 |
| 知识 / 模板 / 通配符 | 已完成 | 用户内容写入 `ability-library` 或 `wildcards/imported`；通配符支持覆盖、删除后回退内置，并拒绝路径穿越及逃逸符号链接 |
| CLI / ComfyUI / 部署日志 | 已完成 | 三平台 CLI 脚本统一用户目录；`api.env` 保留其他键；ComfyUI 与部署日志分流 |
| Provider 配置 | 已完成 | `prompt` 与 `providers` 共用 `<USER_DATA_DIR>/api_providers.json`，旧配置走安全迁移；目标删除可恢复，迁移失败不会写入空配置阻断下次恢复 |
| 桌面只读运行 | 已完成 | sidecar Python 设置 `PYTHONDONTWRITEBYTECODE=1`，不向安装目录写字节码 |
| 仓库忽略规则 | 已完成 | 补齐备份、环境文件、数据库、会话、模型、上传与私有凭据目录规则 |
| sidecar 防护 | 已完成 | 精准排除、递归反向安检、备份变体与环境文件识别；保留 `static/assets/` 与技能包内置资源，排除根目录运行期 `assets/` 及共享配置；正式装配与安装包载荷均零泄漏 |
| 自动化回归 | 已通过 | 用户路径、覆盖层、智能提示词、Tripo、Rodin 节点、资源版本、sidecar 安检与生成记录路由测试 |
| Git 当前索引 / 历史 | 未执行 | 6 张测试图仍在索引；历史清理必须先轮换凭据并获得明确授权 |
| NSIS 构建 / 安装载荷 | 已通过 | 构建 73.31 MiB 安装包；解压后 1,691 个程序文件、49,439,642 字节，私有命中 0、必需文件缺失 0；内置 Python 导入及隔离 HTTP 冒烟通过 |
| 系统实装 / 升级 | 环境阻塞 | 安装器为 `perMachine` 且要求管理员；当前账户非管理员，7000 端口由 PID 43120 的既有服务占用。未触发 UAC、未停止服务、未覆盖安装 |

验证结果：Python 编译检查、源码与内置 Python 生成记录测试、Bash/PowerShell/Node 语法检查及 Tauri `cargo check` 通过；最新源码 sidecar 装配自检 76 项就绪、私有内容 0 泄漏。安装包解压载荷通过 556 个 OpenAPI 路径检查、9 条生成记录包装路由检查、认证 401、MCP 未登录 401、OpenAPI/静态资源 200，且未向安装目录写字节码或生成账本。真实 socket 冒烟使用 17000 临时端口，并仅在测试进程内把局域网本机端口白名单同步改为 17000；未修改产品或占用现有 7000 服务。完整 Program Files 安装、覆盖升级和卸载恢复验证仍需在管理员且可释放 7000 端口的环境执行。

安装包实际使用 FastAPI 0.162.0 / Starlette 1.10.0，源码环境为 FastAPI 0.136.3 / Starlette 1.2.1。新版 FastAPI 会把子路由延迟展开为 `_IncludedRouter`，因此不能再用 `len(app.routes)` 或直接遍历 `app.routes` 判断子路由是否注册。`core/generation_data.py` 已通过兼容遍历同时处理旧版物理路由和新版有效路由上下文，避免安装包内 `/generate`、`/api/online-video` 等纳入路由失去生成记录；OpenAPI 和真实 HTTP 响应才是路由验收依据。

附加既有检查发现路由测试基线漂移：当前认证模块比基线多 `GET /api/auth/recover/info` 与 `POST /api/auth/recover`；引用契约检查还报告 `desktop_overlay` 未接入 `main.py`，以及 `desktop_overlay`、`model_availability`、`persona_system`、`persona_visual` 未在 `routers/__init__.py` 声明。这些文件不属于本轮数据路径改动，本轮未擅自更新基线或补接线；启动入口本身已在临时用户目录通过验证。

Tripo 测试首次以脚本方式运行时触发了一次真实旧数据安全复制：`data/tripo-studio/` 被复制到 `%APPDATA%\art-canvas\tripo-studio/`，源副本保留、已有目标不覆盖。发现后已将同一测试改为临时 `ART_CANVAS_HOME` 并重新通过，后续验证未再操作真实用户目录。

## 2. 审计范围与方法

审计覆盖：

- Git 当前索引、工作树、忽略规则、本地分支和远端跟踪引用。
- `main.py`、`core/`、`routers/`、`prompt/`、`CLI/`、`desktop/`、`tools/`、`scripts/` 中的写入点。
- `data/`、`logs/`、`artifacts/`、`scratch/`、`.workbuddy/`、`.backups/`、构建目录和用户数据目录。
- 文本配置的键名、文件类型、体积和目录结构；未输出任何秘密值。
- 桌面 sidecar 暂存区与项目私有数据的哈希一致性。

关键基线：

| 项目 | 审计结果 |
| --- | --- |
| Git 跟踪文件 | 1,456 个 |
| 未跟踪且未被忽略 | 878 个，其中 793 个位于 `packs/game-studios/` |
| 当前跟踪的测试生成图 | `static/app/` 下 6 张 `_*.png` |
| 真实用户数据目录 | `%APPDATA%\art-canvas`，约 0.6 GB |
| 桌面构建目录 | `desktop/src-tauri/target/` 约 18.4 GiB |
| sidecar 暂存区 | 约 232 MiB，夹带 Tripo 私有数据和凭据密文 |
| CLI 虚拟环境 | `CLI/.venv-comfy/` 约 230 MiB |
| Rodin 任务目录 | `data/rodin3d-tasks/` 约 194 MiB |
| 实验目录 | `scratch/` 约 352 MiB |

## 3. 当前风险分级

### 3.1 P0：凭据与隐私泄露风险

| 位置 | 问题 | 处理要求 |
| --- | --- | --- |
| Git 提交 `d227a14b8e50` 的 `data/translate-config.json` | 含非空 `baidu_secret_key` | 先吊销/轮换，再清理所有分支历史 |
| Git 提交 `c30559c90967` 的 `data/users.tmp.json` | 含密码哈希和 36 字符登录 token | 按凭据泄露处理，清理历史、使 token 失效并重置受影响账号密码 |
| `scratch/` 下 7 个脚本 | 重复同一个 36 字符疑似认证 token | 按已泄露处理；确认有效性并吊销 |
| `logs/`、`artifacts/` | 含真实提示词、会话请求和测试媒体 | 不提交、不打包；迁入用户日志或清理 |
| `data/tripo-studio/secrets/` | 含 Windows DPAPI 凭据密文 | 即使用户级密文也按敏感凭据处理 |
| `desktop/src-tauri/sidecar-server/app/data/tripo-studio/` | 与项目私有状态、凭据文件字节一致 | 立即暂停打包并清除暂存区私有副本 |
| `%APPDATA%\art-canvas\api.env` | 含实际 API Key | 位置正确，严禁入库、入包或写入日志 |
| `%APPDATA%\art-canvas\users.json` | 含密码哈希和登录 token | 位置正确，严禁入库、入包或对外共享 |
| `%APPDATA%\art-canvas\recovery-code.txt` | 账号恢复信息 | 位置正确，按敏感凭据保护，严禁入库、入包或写入日志 |

上述两个历史凭据提交共存在于 9 个本地/远端跟踪引用中，包括 `main`、当前分支、4 个备份分支以及 `origin/main`、`origin/refactor/project-modularization`。仅删除当前文件无效。

### 3.2 P1：运行时仍写入项目目录

| 模块 | 当前写入位置 | 主要问题 |
| --- | --- | --- |
| Rodin 3D | `data/rodin3d.json`、`data/rodin3d-tasks/`、统计和重做 JSON | 配置含 API Key；任务含参考图、日志和源码产物 |
| Tripo Studio | `data/tripo-studio/` | 含用户项目、资产、任务和凭据 |
| 智能提示词预设 | `prompt/presets/` | 与受 Git 跟踪的内置预设共用可写目录 |
| CLI 管理 | 项目 `logs/cli_*` | 状态、缓存和任务日志污染源码目录 |
| CLI 安装/登录脚本 | 项目 `API/.env`、项目 `logs/` | 后端实际读取用户 `api.env`，脚本写入位置不一致 |
| ComfyUI | `routers/logs/` | 与 `main.py` 中项目根 `logs/` 的查找路径不一致 |
| 通配符导入 | `data/wildcards/imported/`、项目 `temp/` | 用户内容和下载临时文件进入安装目录 |
| 用户知识/模板 | `data/user-knowledge.json`、`prompt/templates/custom/` | 用户自定义内容写入源码目录 |
| Provider 配置残留 | 项目根 `api_providers.json` | 与用户目录副本重复，智能提示词仍读项目根文件 |
| 独立设置参考实现 | `static/setting/output/`、`assets/`、`history.json`、`API/.env`、`data/conversations/`、`data/canvases/` | `static/setting/main-1.py` 不是主入口，但直接启动会重新产生项目内数据 |
| 图像模型部署脚本 | 项目 `logs/image-model-deployment/` | 开发脚本产生本机日志和状态 |

### 3.3 P2：仓库与打包卫生问题

- `static/app/_overlap_test.png`、`_test_a.png` ～ `_test_e.png` 已被跟踪，且无代码引用。
- `data/img2threejs/` 是嵌套 Git 仓库；当前 `.gitignore` 的排除规则尚未提交。
- `packs/game-studios/` 有 793 个未忽略文件，主要是 Markdown 和脚本，未发现敏感文件名，但需要明确是否作为正式资源入库。
- `prompt/presets/` 中已有 23 个跟踪文件，不能简单整体忽略；必须先拆分内置基线与用户覆盖层。
- 模型、上传目录、SQLite、会话、缓存、备份和压缩包缺少统一忽略规则。
- `workflows/cutout/matting.json` 含本机绝对模型路径，不属于隐私数据，但影响可移植性，应参数化或移入本机配置。

## 4. 目标数据布局

继续使用 `core.user_paths.user_data_dir()` 作为唯一入口，不新增第二套路径规则。本文中的 `<USER_DATA_DIR>` 表示该函数在当前平台返回的目录，不是名为 `USER_DATA_DIR` 的环境变量；Windows 默认是 `%APPDATA%\art-canvas`，并可由 `ART_CANVAS_HOME` 覆盖。`ability_path(root, key)` 的第一个参数必须是已解析的用户数据根目录。

### 4.1 用户数据目录

```text
%APPDATA%\art-canvas\                 # ART_CANVAS_HOME 可覆盖
├── output\                           # 生成结果
├── input\                            # 上传素材
├── conversations\                    # 会话
├── canvases\                         # 画布
├── game-projects\                    # 游戏项目
├── accounts\                         # 账号数据
├── users.json
├── history.json
├── generation-data.sqlite3
├── api.env
├── api_providers.json
├── recovery-code.txt
├── logs\
│   ├── cli\
│   ├── comfyui\
│   └── image-model-deployment\
├── backups\
├── ability-library\
│   ├── smart-prompt\
│   │   ├── config.json
│   │   └── presets\                  # 用户智能提示词预设
│   ├── knowledge\                    # 用户知识
│   └── prompt-templates\custom\      # 用户模板
├── rodin3d\
│   ├── config.json
│   └── tasks\
├── tripo-studio\
└── wildcards\imported\
```

目标布局中的智能提示词配置和预设已有 `ABILITY_LAYOUT` 键。用户知识和模板需要先新增对应键，再由 `ability_path()` 生成路径；不要在业务模块中重复拼接字符串。现有 `artist-thumbs/`、`software-detection/` 等缓存已经位于用户目录且不会污染仓库，可与本次迁移分开处理，不要求一次性搬移。

### 4.2 缓存与临时目录

```text
%LOCALAPPDATA%\art-canvas\cache\      # 可删除、可重建的缓存
%TEMP%\islechain\                     # 单次下载、转换和打包临时文件
```

### 4.3 项目目录只保留

- 源码、测试、文档和构建脚本。
- 内置工作流、提示词模板、公共预设和种子配置。
- 第三方运行依赖、许可证和可公开分发的技能源码。
- 只读基线资源；运行时不得直接修改。

## 5. 详细迁移方案

### 5.1 通用迁移原则

1. 所有可变路径必须来自 `user_data_dir()`、`ability_path()` 或明确的缓存/临时目录函数。
2. 禁止使用 `__file__`、`ROOT`、`BASE_DIR` 拼接用户可写路径。
3. 迁移必须幂等：重复启动不重复复制、不覆盖用户已有新数据。
4. 优先“复制 → 校验 → 记录清单 → 确认后清理旧副本”，不直接移动唯一副本。
5. 服务运行期间不迁移活动任务目录；先停止服务或等待任务结束。
6. 损坏文件保留原样并记录，不静默删除。
7. 不在日志中输出密钥、token、完整提示词或用户内容。

迁移前不移动唯一副本；源目录原样保留，作为回滚基线。迁移清单写入 `<USER_DATA_DIR>/logs/migrations/`，包含模块名、源/目标路径、执行时间和结果；实际复制的文件额外记录大小与 SHA-256，冲突项记录不覆盖原因。清单不记录文件正文或秘密值。状态文件同时保存源目录树的大小与修改时间指纹、已迁移目标的存在性与类型，以及冲突目标的状态：源未变化且目标仍符合预期时跳过重复哈希；目标文件或目录被删除、冲突目标发生变化时重新迁移。用户主动修改已迁移文件不会被覆盖，也不会仅因内容变化而反复搬运。并发排他创建失败时不得删除另一进程已创建的目标。只有清单中的文件全部校验通过后，才允许清理源副本；清理前再单独备份。

### 5.2 Rodin 3D

涉及：

- `routers/rodin3d.py`
- `core/procedural_model3d.py`
- `data/rodin3d.json`
- `data/rodin3d-tasks/`
- `data/rodin3d-stats.json`
- `data/rodin3d-redo.json`

实施：

1. 配置改为 `<USER_DATA_DIR>/rodin3d/config.json`。
2. 任务、统计、重做记录统一放入 `<USER_DATA_DIR>/rodin3d/`。
3. 参考图、`agent.log`、`source.zip` 和任务 JSON 随任务目录迁移。
4. 可重建的 Node/npm 缓存移入 `%LOCALAPPDATA%\art-canvas\cache\rodin3d\`。
5. 启动时扫描旧 `data/rodin3d*`，复制到用户目录并生成迁移清单。
6. 旧配置含 API Key，迁移期间不得写入普通日志。

验收：

- 新任务不再在项目 `data/` 下创建文件。
- 旧任务可查询、可恢复，统计与重做次数不丢失。
- 配置保存后只出现在用户目录。

### 5.3 Tripo Studio

涉及：

- `routers/tripo_studio.py`
- `tools/tripo-studio/art-canvas-server.mjs`
- `data/tripo-studio/`
- `desktop/src-tauri/sidecar-server/app/data/tripo-studio/`

实施：

1. 将 `TRIPO_STUDIO_DATA_DIR` 指向 `<USER_DATA_DIR>/tripo-studio`。
2. 启动时迁移旧项目、资产、任务和 `secrets/`。
3. DPAPI 密文按当前 Windows 用户绑定，不跨用户直接复制使用；跨机器迁移要求重新登录。
4. 构建 sidecar 前按第 7.1 节的安全条件清除暂存区私有副本。
5. 在 `build-sidecar.mjs` 中显式排除 `data/tripo-studio`，并增加打包前敏感路径检查。

验收：

- 项目目录和 sidecar 中不再出现 Tripo 用户状态或凭据。
- 新建项目、上传素材、生成任务均写入用户目录。
- 安装包升级和卸载不会影响用户 Tripo 数据。

### 5.4 智能提示词预设与 Provider 配置

涉及：

- `prompt/preset.py`
- `prompt/config.py`
- `core/smart_prompt.py`
- `prompt/presets/`
- 项目根 `api_providers.json`

实施：

1. 保留 `prompt/presets/` 作为只读内置基线。
2. 用户预设写入 `<USER_DATA_DIR>/ability-library/smart-prompt/presets/`，读取时按文件名覆盖同名基线。
3. 建立内置文件清单；随机 ID 或无法确认来源的预设先移入用户层，不直接删除。
4. `prompt/config.py` 和 `core/smart_prompt.py` 改为读取用户目录 `api_providers.json`。
5. 比较项目根与用户目录副本的 SHA-256、文件大小和提供商 ID 清单，确认用户副本完整后删除项目根副本；`ProviderStore` 仅保留一次性旧版迁移职责。

验收：

- 修改用户预设不产生 Git 工作树变更。
- 删除项目根 `api_providers.json` 后智能提示词仍能读取用户配置。
- 内置预设升级不会覆盖用户 preset。

### 5.5 CLI 与 ComfyUI 日志

涉及：

- `routers/cli_manager.py`
- `CLI/windows/`、`CLI/macos/`、`tools/jimeng/`
- `routers/comfyui.py`
- `main.py` 的 ComfyUI 日志查找器

实施：

1. CLI 状态、缓存和任务日志写入 `<USER_DATA_DIR>/logs/cli/`。
2. Windows、macOS、Linux 安装/登录脚本统一解析 `ART_CANVAS_HOME`；未设置时使用与 Python 相同的平台默认目录。
3. 脚本不再写项目 `API/.env`，统一写 `<USER_DATA_DIR>/api.env`。
4. ComfyUI 日志写入 `<USER_DATA_DIR>/logs/comfyui/`，启动、查看、清空使用同一路径。
5. 图像模型部署脚本日志写入 `<USER_DATA_DIR>/logs/image-model-deployment/`。
6. `static/setting/main-1.py` 是历史参考实现，不是当前主入口。要么明确标注为不可独立运行，要么将其输出、历史、账号、会话、画布和 API 配置全部改为同一用户目录；不得保留“参考代码仍可写项目目录”的入口。

验收：

- 安装、登录、探测、运行 CLI 后项目目录无新增日志或配置。
- ComfyUI 启动、查看和清空操作命中同一文件。
- 前端日志路径不暴露安装目录绝对路径。

### 5.6 通配符、知识与模板

涉及：

- `core/wildcard_engine.py`
- `prompt/knowledge.py`
- `prompt/builder.py`

实施：

5. 内置通配符保持只读；导入文件写入 `<USER_DATA_DIR>/wildcards/imported/`。
6. 用户通配符可覆盖内置同名项；删除用户覆盖后恢复内置基线，内置自身不可删除。
7. 所有读取、删除与导出入口统一校验名称，拒绝 `..`、反斜杠和目录穿越。
8. URL 导入临时文件写入 `%TEMP%\islechain\wildcards\`，完成后清理。
9. 用户知识写入 `<USER_DATA_DIR>/ability-library/knowledge/`。
10. 用户模板写入 `<USER_DATA_DIR>/ability-library/prompt-templates/custom/`。
11. 内置知识和模板继续随包发布。

验收：

- 导入、删除通配符不修改项目 `data/`。
- 自定义知识和模板在升级、重装后保留。
- 临时下载文件在成功和失败路径均能清理。

### 5.7 用户数据备份、恢复与迁移冲突

涉及：

- `core/user_backups.py`
- `core/user_paths.py`
- `routers/user_data.py`
- `tests/test_user_backups.py`
- `tests/test_migration_conflicts.py`
- `tests/test_user_data_routes.py`

实施：

12. 备份写到 `<USER_DATA_DIR>/backups/islechain-<时间戳>-<随机号>.zip`，排除 `backups`、`cache`、`temp`、普通运行日志、字节码、符号链接和 Windows 目录联接；迁移清单随备份保留。
13. 每个文件记录大小与 SHA-256，压缩包带格式版本和应用标识；拒绝路径穿越、大小写重复、加密、链接、特殊文件、超限条目和清单哈希不一致。备份目录自身为链接时拒绝读写，避免把含凭据的压缩包写到用户根之外。
14. 恢复先在系统临时目录完整校验并解压，再在目标父目录写入临时文件并 `fsync`，最后以不覆盖的原子链接发布；应用不会读到半截配置。按“只补缺失、相同跳过、冲突保留”合并，异常时仅回滚本次创建且内容未被并发修改的文件。
15. 备份包含 `users.json`、`api.env` 等敏感配置，API 响应明确提示不得外传；当前未提供压缩包加密，不能替代文件系统权限和离线介质保护。
16. `/api/user-data/backups*` 与 `/api/migrations/*` 仅允许本机、同源、管理员访问，并加入局域网主机专属路径拦截；同源校验同时比较协议、主机和有效端口，拒绝同主机异口请求。
17. 迁移清单和状态文件保存原始来源/目标对；冲突目标被用户移走或修改后可重试，目标仍不同则继续保留，不提供静默覆盖。重试只接受当前工程根或当前用户数据根内的来源，目标不得包含链接或越界。

验收：

- 新建、列表、详情、下载、恢复预览、合并恢复和迁移冲突重试接口通过隔离 `ART_CANVAS_HOME` 测试。
- 损坏或恶意压缩包在写入用户目录前失败；恢复中途失败不留下半成品。
- 现有文件内容不因恢复或并发竞争被覆盖；源迁移副本始终保留。
- 2026-11-29 验证：备份/迁移/接口/布局/认证共 19 项，18 项通过、1 项因当前 Windows 账户无符号链接权限跳过（对应目录联接用例已通过）；资源版本测试通过，历史 `.pre-*.html` 快照不再阻塞发布清单；sidecar 安检 3 项通过；内置 Python 实际识别 8 个新路由，并在临时用户目录完成备份校验与合并恢复。sidecar 重新装配自检 76 项就绪、个人数据 0 泄漏。
- 设置页可视化入口尚未实现；若新增界面，须先按 `docs/ui-design-rules.md` 制作静态展示稿并确认，再接入上述 API。本轮未重新生成 NSIS 安装包，现有安装包不含这些新接口。

### 5.8 数据生命周期与安全清理

涉及：

- `core/data_lifecycle.py`
- `routers/data_lifecycle.py`
- `main.data_lifecycle_protected_paths()`
- `tests/test_data_lifecycle.py`
- `tests/test_data_lifecycle_routes.py`

实施：

18. 只读 `GET /api/data-lifecycle/plan` 只扫描应用自有的普通 `*.log`、`logs/cli/cli-*.log`、`logs/comfyui/comfyui-*.log` 和 `media_previews/` 下最终 `.png` / `.webp` 派生文件；不接受调用方自定义路径。临时目录、CLI 状态缓存和通用缓存不纳入自动删除，待写入者清单与协调机制完整后再单独开放。
19. 默认保留策略：普通日志 14 天，并在未被保护时限制为 200 MiB / 20 个；派生预览 7 天或 2 GiB。容量超限时优先选择最旧文件。
20. `POST /api/data-lifecycle/cleanup` 未带确认信息时只返回新计划；执行必须同时提供 `confirm: "CLEAN"` 和该计划的 `planId`。计划变化、文件大小/时间/设备/inode 变化、路径出现链接或文件已成为活动任务的一部分时跳过删除。
21. 预览删除前读取历史、画布、会话、项目和游戏项目中的 JSON 媒体引用，按文件名与相对路径保守保护；引用目录含链接、文件损坏、过大或扫描超限时禁用整类预览删除。
22. 生成物、输入、历史、会话、画布、项目、游戏项目、生成账本、角色与能力库、用户工作流、备份、配置、凭据、迁移清单、CLI 状态和外部 ComfyUI 目录永不在自动清理范围内。`logs/migrations/`、`logs/lifecycle/`、`logs/image-model-deployment/` 也不参与普通日志清理。
23. 两个接口都要求本机、精确同源和管理员权限，并加入局域网主机专属路径拦截。执行前先写 `logs/lifecycle/` 审计开始记录，完成后原子更新结果；审计失败不会回滚已经确认删除的文件。
24. `main.data_lifecycle_protected_paths()` 只检查已加载模块中的真实活动注册表，不导入可能产生副作用的模块。画布、生图、ComfyUI、CLI、素材、3D、Blender、游戏开发、原生运行、节点 worker、浏览器会话和 MCP 连接存在活动时，暂停普通日志与派生预览清理；CLI 安装必须完成验证和日志落盘后才解除保护。注册表缺失、格式损坏、进程状态查询失败或任务状态未知时拒绝生成计划和执行删除，不再异常放行。
25. 自动删除只覆盖可重建预览和有明确命名规则的日志；新任务使用新的日志文件名，预览写入采用独立临时文件或可在删除后重建。共享 OS 临时目录、运行期暂存文件和外部进程目录仍不参与清理。本轮只提供后端 API，没有新增设置页或定时自动删除任务。

验收：

- 2026-11-29 安全复审后：生命周期核心与生产路由共 12 项，11 项通过、1 项因当前 Windows 账户无符号链接权限跳过；Windows 联接用例通过。覆盖未知类别拒绝、活动检测失败拒绝、计划后任务启动重新确认、CLI 验证期间保护、损坏注册表拒绝和受管 ComfyUI 进程保护。
- 此前 sidecar 装配自检 77 项就绪、个人数据 0 泄漏；源码与装配副本的 6 个关键安全模块 SHA-256 一致。本次收窄删除范围后重新装配仍为 77 项就绪、个人数据 0 泄漏，`main.py`、`core/data_lifecycle.py` 和 `routers/cli_manager.py` 的源码与装配副本 SHA-256 一致；内置 Python 实际识别 2 个生命周期路由，并在临时用户目录完成计划预览与确认删除的内容验证。未重新生成 NSIS 安装包。

## 6. Git 当前索引与忽略规则

### 6.1 当前索引清理

对以下 6 个文件执行 `git rm --cached`，保留本地副本但不再跟踪：

- `static/app/_overlap_test.png`
- `static/app/_test_a.png`
- `static/app/_test_b.png`
- `static/app/_test_c.png`
- `static/app/_test_d.png`
- `static/app/_test_e.png`

执行前确认这些文件没有新增业务引用；不得使用 `git clean -f` 或 `git reset --hard`。

2026-11-29 对全部 1,456 个跟踪路径的分类复核显示：当前索引中仅上述 6 个明确误跟踪文件；未发现被跟踪的 `.env`、日志、SQLite/DB、虚拟环境、`node_modules`、sidecar、构建输出、模型权重或用户媒体。文件名包含 `credentials` 的命中是凭据管理源码和测试，不是凭据本体，不能按名称批量删除。每次执行仍须重新运行全量索引分类；若出现新增命中，先暂停并人工确认用途，不得自动删除。

### 6.2 建议补充的忽略规则

```gitignore
# 用户可变数据（已有规则不重复添加）
/data/rodin3d.json
/data/user-knowledge.json
/data/wildcards/imported/
/temp/
/prompt/templates/custom/

# 上传、模型、数据库与缓存
/models/
/static/uploads/
/data/*.sqlite*
/data/*.db
/data/*.db-wal
/data/*.db-shm
/data/sessions/
/cache/
/credentials.json
*.backup
*.backup.*

# CLI 与桌面本机依赖
node_modules/
/CLI/dist/
/desktop/models/

# 本地测试生成图
/static/app/_overlap_test.png
/static/app/_test_a.png
/static/app/_test_b.png
/static/app/_test_c.png
/static/app/_test_d.png
/static/app/_test_e.png
```

补充说明：

- 不整体忽略 `prompt/presets/`，因为其中包含内置基线；用户预设迁移到项目外后无需在该目录增加用户文件规则。
- `data/img2threejs/` 的忽略规则已经出现在当前工作树，但尚未提交，应纳入下一次正常提交。
- 通配符 `*.zip` 可能误伤未来正式资源包，优先按目录和用途添加规则。
- 忽略规则对已跟踪文件无效，必须配合 `git rm --cached`。
- 不使用 `git add .`；按文件或明确目录暂存。

### 6.3 `packs/game-studios/` 决策

该目录约 7 MiB，793 个未忽略文件，主要为 Markdown、Shell、JSON 和 TypeScript，未发现敏感文件名。

处理选项：

1. 作为正式可分发技能包：审查许可证、机器路径和凭据后有意入库。
2. 作为本机实验包：加入 `.gitignore`，不进入仓库和安装包。
3. 作为独立仓库：移出主仓库，通过文档说明获取方式。

在决策前不批量暂存该目录。

## 7. 桌面打包安全

### 7.1 短期止血

- 暂停桌面正式打包，直到 sidecar 私有副本清理完毕。
- 删除前先与项目目录及用户目录迁移结果逐文件比较 SHA-256；若 sidecar 是唯一副本，先备份到 `<USER_DATA_DIR>/backups/sidecar-<时间戳>/`。sidecar 暂存区可重建，不能当作唯一备份。
- 确认副本安全后再删除 `desktop/src-tauri/sidecar-server/app/data/tripo-studio/`。
- 检查 sidecar 中是否存在 `rodin3d*`、`api.env`、`users.json`、`history.json`、会话和媒体目录。
- 构建前扫描暂存区，发现敏感路径直接失败，不继续生成安装包。

### 7.2 中长期方案

- 将“复制整个项目后排除”改为允许列表装配。
- 构建暂存目录优先放入 `%TEMP%\islechain\build\`，完成后清理。
- 安装包只包含运行必需的源码、静态资源、工作流基线、Python sidecar 和许可证。
- 用户数据、缓存、日志、模型、账号和凭据一律通过用户目录读取。
- 在 CI 中增加安装包内容扫描，防止回归。

## 8. Git 历史清理方案

> 本节只定义流程，不表示已获授权执行。历史重写会影响所有协作者和远端引用，必须单独确认。

### 8.1 前置条件

1. 确认所有相关密钥、token 和口令已轮换或失效。
2. 确认仓库可见性、协作者、fork、CI、发布标签和备份分支。
3. 创建完整仓库备份，包括所有本地分支和标签。
4. 通知协作者暂停推送和基于旧历史创建分支。
5. 选定工具：优先 `git filter-repo`；体量适合时也可评估 BFG。

### 8.2 清理范围

至少包括：

- `data/translate-config.json`
- `data/users.tmp.json`
- `api_providers.json` 的历史 blob
- 已确认的凭据文件和包含凭据的实验脚本
- 已删除但仍可从历史恢复的用户会话、画布、资产和生成产物

清理时按路径和已知秘密指纹处理，不做无差别的全历史文本替换。

### 8.3 执行与验证

1. 在隔离副本中重写，不直接操作唯一工作副本。
2. 用 `git show-ref` 导出重写后的全部分支、标签和备份引用，保存为验收附件。
3. 用 `git rev-list --all --objects` 导出全历史对象清单，再交给离线秘密指纹扫描器处理；报告必须脱敏，并记录扫描器名称、版本、参数、退出码和报告 SHA-256。已知密钥或 token 指纹任何一次命中都判定失败，不能只在当前分支抽查。
4. 验证代码 checkout、构建和测试不受影响，保存命令与退出码。
5. 获得明确授权后更新远端引用。
6. 通知协作者重新 clone；旧 clone 不应继续合并。
7. 记录无法清除的远端缓存、fork 或发布产物，并保留凭据已失效这一最终防线。

### 8.4 回滚

- 重写前保留备份 bundle 和旧引用映射。
- 若重写结果不完整，从备份引用恢复，不覆盖当前未提交工作。
- 已推送的历史无法真正“收回”；回滚 Git 引用不能使已经暴露的凭据重新安全。
- 因此凭据轮换必须先于历史重写，且不能因回滚而撤销。

## 9. 分阶段实施顺序

| 阶段 | 优先级 | 内容 | 依赖与完成条件 |
| --- | --- | --- | --- |
| A：凭据止血 | P0 | 轮换历史密钥、账号 token 和 scratch token；暂停打包 | 凭据已失效，暂存区私有副本已清除 |
| B：路径统一 | P1 | Rodin、Tripo、CLI、ComfyUI、通配符、知识模板、Provider 配置改用户目录 | 新写入不再落项目目录 |
| C：旧数据迁移 | P1 | 幂等复制、校验、清单、损坏文件保留 | 旧数据可访问，不覆盖新数据 |
| D：索引与忽略 | P2 | 移除 6 张测试图，补齐 `.gitignore`，提交 `img2threejs` 规则 | `git ls-files` 和 `git check-ignore` 验证通过 |
| Packs 决策 | P2 | 决定 `packs/game-studios/` 和 `data/img2threejs/` 的归属 | 文档明确，不再出现批量误暂存 |
| E：打包防护 | P2 | sidecar 排除、敏感路径预检、构建目录外置 | 安装包不含用户数据和凭据 |
| F：历史重写 | P2，须在 A 完成且获授权后 | 在独立副本重写并清理所有引用 | 凭据已轮换，协作者和远端方案已确认 |
| G：验收与文档 | P2 | 自动化测试、干净副本验证、安装包扫描、更新运行说明 | 所有验收项有命令和结果 |

凭据止血和路径迁移可以并行准备，但**任何历史重写必须等凭据轮换完成后进行**。

## 10. 验收标准

### 10.1 运行时写入

在隔离副本中设置临时 `ART_CANVAS_HOME`，并禁用 Python 字节码写入：

1. 启动服务。
2. 分别触发 Rodin、Tripo、智能提示词预设、CLI、ComfyUI 日志、通配符导入、知识和模板保存。
3. 对比启动前后项目文件树。
4. 除测试明确生成的文件外，项目目录不得新增用户数据、日志、配置或缓存。
5. 所有新增数据必须出现在临时用户目录或临时缓存目录。

### 10.2 数据迁移

- 连续执行两次迁移，第二次不得产生重复副本。
- 用户目录已有新数据时，旧数据不得覆盖。
- 已迁移目标被删除后应重新复制；冲突目标被删除或修改后应重新判定。
- 并发迁移竞争不得删除另一进程已创建或正在写入的目标。
- 损坏 JSON 保留原文件并生成可读错误记录。
- 活动任务在服务运行期间不被迁移。
- 迁移后 URL、历史记录、画布引用和任务查询保持可用。

### 10.3 Git 当前状态

- `git ls-files` 中不存在 6 张测试生成图。
- `git ls-files` 中不存在 `.env`、凭据、SQLite、日志、模型、虚拟环境、构建输出或用户媒体。
- `git check-ignore` 能正确忽略第 6.2 节代表路径。
- `packs/game-studios/` 和 `data/img2threejs/` 已有明确归属。
- 不使用宽泛的 `git add .` 作为验收方式。

### 10.4 Git 历史

- 已知密钥、token 和口令哈希指纹不再出现在任何本地分支和标签。
- `origin` 跟踪引用已按授权方案更新。
- 协作者已收到重新 clone 通知。
- 远端缓存和 fork 的残留风险已记录。
- 凭据轮换记录独立留存，作为历史清理不完整时的最终保障。

### 10.5 桌面安装包

- sidecar 和安装包中不存在 `data/tripo-studio/`、`data/rodin3d*`、`api.env`、`users.json`、`shared_folders.json`、`runninghub_workflows.json`、会话、画布、生成图和日志。
- sidecar 保留 `static/assets/` 登录背景、Logo、游戏图标及技能包内置 `assets/`；根目录运行期 `assets/` 必须排除。
- 安装到 Program Files 后能正常启动并保存配置。
- 升级和卸载不删除用户数据。
- 安装包内容扫描纳入 CI 或发布前检查。

### 10.6 建议验证命令

本轮已执行以下隔离回归，均通过：

```bash
cd H:/AI-Tools/islechain
python tests/test_user_paths.py
python tests/test_data_layout.py
python tests/test_smart_prompt_config.py
python -m unittest tests.test_user_backups tests.test_migration_conflicts tests.test_user_data_routes -v
tmp=$(mktemp -d)
ART_CANVAS_HOME="$tmp" python -m unittest tests.test_tripo_studio
ART_CANVAS_HOME="$tmp" python tests/test_startup_entrypoints.py
rm -rf "$tmp"
python -m compileall -q core prompt routers providers scripts tests
node --test tests/build-sidecar-security.test.mjs tests/rodin3d-image-tools.test.mjs tests/rodin3d-reference-history.test.mjs tests/model-picker.test.mjs
node tests/asset-versions.test.mjs
node --check desktop/scripts/build-sidecar.mjs
cargo check --manifest-path desktop/src-tauri/Cargo.toml --locked
```

以下 Git Bash 命令均为只读检查；执行后应保存 stdout、stderr、退出码和 Git HEAD。`git grep` 退出码 1 只表示未命中，需结合人工复核判断。

```bash
git -C H:/AI-Tools/islechain status --short
git -C H:/AI-Tools/islechain rev-parse HEAD

# 预期无输出：测试生成图已移出索引
git -C H:/AI-Tools/islechain ls-files -- \
  static/app/_overlap_test.png 'static/app/_test_*.png'

# 预期无输出：当前索引没有环境、凭据、日志、数据库、依赖、构建或用户媒体
git -C H:/AI-Tools/islechain ls-files -- \
  '.env' ':(glob)**/.env' ':(glob)**/*.log' ':(glob)**/logs/**' \
  ':(glob)**/*.sqlite*' ':(glob)**/*.db' \
  ':(glob)**/node_modules/**' ':(glob)**/.venv*/**' \
  ':(glob)desktop/src-tauri/target/**' ':(glob)desktop/src-tauri/sidecar-server/**' \
  ':(glob)data/conversations/**' ':(glob)data/canvases/**' ':(glob)data/sessions/**' \
  ':(glob)**/users.json' ':(glob)api_providers.json' \
  ':(glob)output/**' ':(glob)input/**' ':(glob)static/uploads/**'

# 预期全部被忽略；逐项记录命中的规则
git -C H:/AI-Tools/islechain check-ignore -v -- \
  api_providers.json data/rodin3d.json data/user-knowledge.json \
  data/wildcards/imported/example.txt temp/example.tmp \
  prompt/templates/custom/example.md models/example.gguf \
  static/uploads/example.png data/example.sqlite3 data/sessions/example.json \
  cache/example.bin credentials.json example.backup api.env \
  data/tripo-studio/example.json node-plugins/credentials/example.bin \
  CLI/node_modules/example CLI/dist/example desktop/models/example

# 仅用于发现残留写入点，命中项必须人工确认，不直接判定失败
git -C H:/AI-Tools/islechain grep -n -E \
  'Path\(__file__\).*data|ROOT.*data|BASE_DIR.*API|Join-Path \$root "(API|logs)"' -- \
  core routers prompt CLI tools desktop scripts static/setting/main-1.py
```

sidecar 装配完成后，再扫描其输出目录，预期没有匹配文件：

```bash
find H:/AI-Tools/islechain/desktop/src-tauri/sidecar-server/app -type f \( \
  -name 'api.env' -o -name '.env' -o -name 'users.json' \
  -o -name 'history.json' -o -name 'generation-data.sqlite3' \
  -o -name 'connection-international.json' \
\) -print
```

同时检查 `data/tripo-studio/`、`data/rodin3d-tasks/`、`logs/`、`conversations/`、`canvases/` 是否存在于 sidecar 中。构建脚本自身的敏感路径预检必须退出码为 0，不能只依赖人工扫描。

本轮已使用正式规则重新装配 `desktop/src-tauri/sidecar-server/app/`，必需文件缺失 0 项、私有内容命中 0 项；旧的源码 app、release/debug sidecar 与旧 NSIS 安装包已整体移动到 `.backups/sidecar-staging-20261129-200854/` 保留，未删除可能唯一的私有副本。新装配确认包含 `static/assets/login/islechain-logo.webp`、登录背景和 `static/assets/game-icons/image.svg`。

`npm run build` 已生成新的 `IsleChain_1.0.0_x64-setup.exe`（76,870,870 字节，73.31 MiB，SHA-256 `d5d20045795d62f61c527e12e44e9d98582f72b75ef90fa67f8911146f8e8044`）。对安装器解压后的实际载荷再次扫描：1,691 个程序文件、49,439,642 字节，私有内容命中 0、必需文件缺失 0；从该载荷的内置 Python 完成导入、OpenAPI、认证、MCP、静态资源与生成记录包装验证。系统级安装与覆盖升级尚未执行，原因和补验条件见 1.1；不能把载荷验收等同于 Program Files 实装验收。

## 11. 回滚策略

### 11.1 代码回滚

- 使用独立提交或 revert 撤销本轮路径修改。
- 不直接修改正在运行的安装目录。
- 不混用路径重构、API 变更和 Git 历史重写；三者分开提交和验证。

### 11.2 数据回滚

- 迁移阶段保留旧副本，直到新路径验证通过。
- 记录迁移清单和源/目标路径。
- 需要回滚时优先把用户目录数据复制回隔离环境验证，不直接覆盖项目旧数据。
- 凭据文件不通过普通日志或补丁文件回滚。

### 11.3 打包回滚

- 保留上一个已验证安装包。
- 回滚安装程序不恢复任何私有数据到安装目录。
- sidecar 暂存区可随时删除重建，但重建前必须重新执行敏感路径扫描。

## 12. 待确认决策

1. 仓库是否已经公开，或是否有外部 fork、CI 和发布标签依赖旧历史？
2. `packs/game-studios/` 是否作为正式技能包入库？
3. `prompt/presets/` 中随机 ID 预设哪些属于公共基线，哪些属于用户预设？
4. `data/img2threejs/` 采用外置依赖、submodule 还是有意 vendor？
5. `logs/`、`artifacts/`、`scratch/` 的保留期限是多久，哪些内容需要长期留存？
6. Git 历史重写是否获得明确授权，以及由谁执行远端更新？

## 13. 参考文件

- `core/user_paths.py`
- `core/generation_data.py`
- `routers/rodin3d.py`
- `routers/tripo_studio.py`
- `prompt/preset.py`
- `prompt/config.py`
- `core/smart_prompt.py`
- `routers/cli_manager.py`
- `routers/comfyui.py`
- `core/wildcard_engine.py`
- `prompt/knowledge.py`
- `prompt/builder.py`
- `static/setting/main-1.py`
- `CLI/windows/`
- `tools/jimeng/`
- `desktop/scripts/build-sidecar.mjs`
- `.gitignore`
- `providers/config.py`
- `routers/wildcards.py`
- `desktop/src-tauri/src/main.rs`
- `tests/test_user_paths.py`
- `tests/test_generation_data.py`
- `tests/test_data_layout.py`
- `tests/build-sidecar-security.test.mjs`
- `docs/repository-layout.md`
- `docs/project-optimization-plan.md`
