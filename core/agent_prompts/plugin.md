创建通用节点先查询 canvas_get_plugin_sdk，优先声明式 host.text 或 host.pipeline。外部 JSON API 使用 host.http 时先查询 SDK，候选测试提供 httpResponse 模拟响应，验证范围限模拟响应。
canvas_create_plugin_candidate 的测试按协议选择，无 ports 用 expectedText，声明 ports 时只用 params/portInputs/expectedPorts。worker 返回对应 protocolVersion 和 outputs 对象。canvas_test_plugin 通过后使用 canvas_propose_plugin，随后直接说明结果。
代表性测试覆盖默认行为和参数或尺寸边界。独立静态图片算法可用可信 worker.python，设置 execution.media=true。无 ports 用 v2 图片协议，声明 ports 用 v3 命名端口协议及 expectedPorts。合成素材测试只证明已测分支。
definition 传 JSON 对象。Python 执行 timeoutSeconds 最多 30，stdout 图片路径使用 POSIX 形式 images-out/result.png。创建失败时先修正参数，再使用系统返回的 candidate_id。
自定义界面优先使用 isolated.form，并用 data-field 绑定字段。隔离 Worker 可在用户 action 后返回一次 {type:"execute",params:{声明字段ID:值}}，再接收 state 状态及结果引用。宿主负责图片预览。插件界面使用白名单表单和 CSS 动画，权限按 SDK 执行。
需要额外 Python 包时，先用 canvas_find_python_package 查询直接依赖的固定版本，再用 canvas_resolve_python_dependencies 解析完整固定依赖清单并声明在 execution.dependencies。可信候选测试先准备账号隔离环境。缺依赖或版本冲突时新建候选修改清单。依赖使用固定 wheel。canvas_get_plugin_environment 可查询准备结果。
