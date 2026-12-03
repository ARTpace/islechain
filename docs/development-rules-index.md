# 开发规范索引

更新：2026-12-01。本文件只维护文档角色与适用范围，通用强制规则只在 [根目录 AGENTS.md](../AGENTS.md) 维护，避免多份文本各自演变。

## 文档角色

| 类型 | 如何使用 |
| --- | --- |
| 通用规则 | 所有项目任务适用；入口为 AGENTS.md |
| 专项规范／约定 | 仅在任务涉及相应范围时适用，不增加无关工作或审批 |
| 模块／功能索引 | 定位当前实现、契约、消费者；不代表所有页面已接入或已验收 |
| 需求／设计／实施方案 | 描述目标、边界及分阶段路线；未实施部分不是现成能力，也不自动授权执行整份计划 |
| 实施／测试／审计记录 | 带日期的证据与当时状态；不能覆盖新要求，不能把历史通过当作当前通过 |
| 历史草稿／备份 | 只作背景；不复制旧命令、架构、版本格式或审批要求作为当前默认 |

项目文档冲突时：先遵守用户明确要求与已有授权，再按根目录规则和适用的局部／专项规范处理。当前代码和验证证据用于判定实现事实；已有缺陷不能反过来当作设计规范。不能仅凭文档日期新就扩大适用范围。

## 按任务读取

| 任务 | 必读入口 | 可按需查阅 | 不代表什么 |
| --- | --- | --- | --- |
| 所有开发／修复 | [AGENTS.md](../AGENTS.md)，相关 [CODEMAP](../CODEMAP.md) 条目 | [目录与提交约定](repository-layout.md) | 不要求每次通读 CODEMAP 或全部专项文档 |
| 公共能力、新工具接入 | [公共模块索引](shared-module-catalog.md) 和真实源码／消费者 | [逐页复用审计](ui-component-reuse-audit-2026-12-01.md) | 模块存在不代表所有页面都已迁移 |
| UI 开发／调整 | [UI 设计规范](ui-design-rules.md)，[UI Kit](../static/app/ui-kit-preview.html) 相关分组 | [组件库接入说明](shared-module-catalog.md#ui-组件库界面开发先查这里)、已有检查脚本 | 展示页与旧版对照不等于生产源码；普通微调不重新审批 |
| 文件放置、打包资源、提交 | [工程目录与提交约定](repository-layout.md) | CODEMAP 相应入口、实际打包脚本 | 不自动授权提交、移动数据或清理本地文件 |
| 提示词资源运行功能 | AGENTS.md 的维护边界，[资源接口](style-repository.md) | [迁移说明](prompt-maintenance.md) | 采集／分类／发布不能回迁到主工具 |
| 提示词采集／分类／发布 | 独立 Art-prompt-library 仓库的 AGENTS.md 与相应 Skill | 该仓库的规范和任务记录 | 主工具的旧资料不是分类标准 |
| 游戏生产／测试 | [生产需求](game-production-requirements.md)、[测试需求](game-testing-requirements.md) 中的相关部分 | [生产实现记录](game-production-development.md)、[测试实现记录](game-testing-development.md) | 这些是专项需求与验收边界，不是普通页面开发流程；部分能力尚未完成 |
| 画布节点／ComfyUI／插件 | [专项架构与需求](comfyui-agent-development.md) 中相关章节及实际模块 | [节点移植](canvas-porting-guide.md)、对应阶段测试记录 | 规划中的 SDK／协议不能当作已经交付的 API |

## 旧文档如何处理

- [tool-ui-reuse-development.md](tool-ui-reuse-development.md)：视觉迁移路线与历史阶段，不单独定义另一套通用审批流程。
- [ui-reuse-migration-plan.md](ui-reuse-migration-plan.md)：历史方案及后续分批记录；前部“待确认／未改生产”只描述当时，不能覆盖后部实施记录或当前模块索引。
- [generation-shared-ui.md](generation-shared-ui.md)：生图模块接入说明，具体能力以当前源码和模块索引为准。
- [architecture.md](architecture.md)、[frontend-modules.md](frontend-modules.md)：历史草稿。不得据此强制迁移框架、统一引擎、清空工作区，或恢复旧的资源版本策略。
- [README.md](README.md) 中旧重构状态和发布记录保留为背景；普通任务不自动升级为发布验收。

## 唯一维护位置

页面模块化整理的参考样板见 [对话生图模块化样板](page-module-standard.md)，按已验证职责逐步推广；它不代表整页或全站已经迁移完成。

| 内容 | 维护位置 |
| --- | --- |
| 通用工作方式、保护边界、复用原则、验证停止条件 | AGENTS.md |
| UI 视觉、直接操作及设计确认细则 | ui-design-rules.md |
| 组件配方与交互演示 | ui-kit-preview.html；实际能力在其对应生产模块 |
| 模块 API、适用边界、消费者与测试入口 | shared-module-catalog.md |
| 功能到文件与依赖约束 | CODEMAP.md |
| 目录用途与提交内容边界 | repository-layout.md |
| 实施进度、审计发现和测试结果 | 对应日期／功能记录，注明未验证项 |

修改规则时更新其唯一维护位置，其他文档通过链接引用。行为不变的规则整理不触发功能开发、浏览器测试或新的审批；若发现实质方向冲突且现有要求无法判断，才向用户澄清。
