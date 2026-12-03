# IsleChain 文档入口

> 入口整理：2026-12-01。先读 [根目录规则](../AGENTS.md) 和 [开发规范索引](development-rules-index.md)，专项内容按任务查阅。下方 2026-10-22 的重构背景与发布记录不代表当前全项目状态。

## 重要勘误

此前文档与会话将 P1、画布统一引擎和构建链描述为全部完成，这一结论缺少实际运行验证，不应作为上线依据。语法检查通过不等于应用可导入，独立 router 可加载不等于整体注册与共享状态正确。系统 Python 的完整 pip freeze 也不能直接视为项目可复现依赖锁。

现有文档中的接口清单是早期静态整理稿，不是完整 OpenAPI 合同；行号随迁移变化。涉及性能、覆盖率、体积、工期和质量评分的数字，除非附有可复现命令与结果，都属于待测目标或估算，不是测量结果。

Vue、React、Svelte 等框架仅为候选方案，尚未决定迁移。当前优先保持既有页面和 API 行为，不开展全面框架重写，不同时变更数据库格式。

## 历史迁移背景（非全项目默认流程）

- 后端入口与 router 由同一负责人整合，避免并行删除入口代码。
- 独立审查迁移前后 HTTP 方法、路径、重复项和注册顺序；已有重复路由也必须先记录，不擅自删除。
- 修复前期画布抽取与 manifest 接入的回归；不能运行验证的新实现不得替换线上入口。
通用的测试隔离、提交／重启、保护本地改动和验证要求统一在 AGENTS.md 维护；不因这里的旧迁移路线要求所有普通任务额外走一遍发布验收。

## 文档导航

- [开发规范索引](development-rules-index.md)：区分通用规则、专项规范、模块索引、计划和历史记录。
- [公共模块索引](shared-module-catalog.md)：现有组件入口、适用边界和实际消费者。
- [工具 UI 设计规则](ui-design-rules.md)：新功能和界面修改的强制依据，未覆盖的新设计须先确认。

- [应用界面统一与工具能力复用开发方案](tool-ui-reuse-development.md)：迁移路线与历史阶段说明；当前接入范围以模块索引和实际记录为准。

- [游戏代码开发对齐](game-development-alignment.md)：后台开发任务、Agent自由试玩与剩余工程执行架构。
- [Agent 能力开发方案](agent-capability-plan.md)：阶段范围、实施进度和验证边界。
- [能力即工具开发方案](capability-invocation-development.md)：对话内调用抠图/生图等媒体能力的目录、元工具、job 协议与迭代验收（方案稿，仅抠图后端降级已落地）。
- [角色记忆对齐规格](memory-alignment-spec.md)记录双轨检索、自动总结、时间线和召回的实际进度。
- [小队派工与自治调度](canvas-autoloop-integration.md)记录派工、续写、角色定时任务和 Telegram 的用法。

- [项目架构草案](architecture.md)：须以当前代码与验证报告为准。
- [接口清单草稿](api.md)：静态索引，待自动化完整性核验。
- [前端模块草案](frontend-modules.md)：统一引擎交付状态须重新核验。
- [部署指南草稿](deployment.md)：不可直接复制为生产部署手册。
- [迁移指南草稿](migration-guide.md)：仅为方案；禁止使用其中的硬重置示例回滚现有工作区。
- [路线图草稿](p2-roadmap.md)：按验收门槛推进，不承诺固定周数。
- [框架评估草稿](framework-evaluation.md)：不是框架选型决议。

## 发布门槛

应用应能在隔离环境中导入，所有预期路由保持一致；认证、画布与代理接口具备正常及失败路径测试；关键页面脚本通过语法验证，浏览器核心交互经验证后才可宣称可发布。任何一项未通过，保留为未完成，不以减少代码行数替代正确性。

## 回退原则

首先备份现有未提交改动与私有数据。在独立副本验证回退，仅撤销本轮明确引入的问题；禁止用 git reset --hard 清空混有用户工作的目录。忽略规则不会删除 Git 历史里的凭据；凭据失效与历史重写需另行确认、评估协作者影响。

## 功能开发与工程目录

- [工程目录与提交约定](repository-layout.md)
- [人设库界面开发记录](persona-library-ui-development.md)：字号层级统一、人设文案中文化、提示词 Markdown 预览与放大编辑；含复用取舍与未做的浏览器交互验收。
- [数据存储与仓库卫生优化方案](data-storage-repository-hygiene.md)：用户数据路径、Git 索引与历史、忽略规则、打包安全、迁移与验收；核心路径、备份/恢复 API、迁移冲突重试、生命周期 dry-run 与显式确认清理、打包防护已实施，NSIS 构建及安装载荷验收通过，系统实装、索引和历史仍待专项处理。
- [AI 节点与 ComfyUI 开发记录](comfyui-agent-development.md)
- [画布节点移植](canvas-porting-guide.md)
- [画布图像生成节点](canvas-image-generation-node.md)
- [画布持久化改造（项目目录 + JSON Schema）](canvas-persistence-migration.md)：设计稿，A/B 两套方案、迁移与回滚、验收标准。
- [桌面叠加模式（透明画布 / 区域穿透 / 文件投放）](desktop-overlay-design.md)：设计稿，窗口区域模型、投放态状态机、P0 判据。
- [画布操作与性能优化](canvas-operations-performance.md)：实施记录，P1–P6 性能（离屏裁剪、连线增量、合成层、清晰度分档）与 O1–O3 操作（锁定、层级、搜索），含真机验证数据。
- [MCP 画布助手](mcp-canvas-assistant.md)
- [游戏流水线](game-pipeline-development.md)
- [游戏媒体资产](game-media-assets.md)
- [游戏 3D 节点](game-model3d-nodes.md)
- [游戏测试开发](game-testing-development.md)

上述开发记录包含支持范围及待办，不代表全部能力已通过发布验收。
