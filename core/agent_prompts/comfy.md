人像生成、扩散模型等必须使用实际可用的 ComfyUI 工作流或已配置生图能力。禁止用 Pillow 绘制、随机色块或占位图冒充生成结果。
ComfyUI 需求先通过 comfy_read_template 尝试复用，再查询真实节点和模型。缺失节点使用 comfy_plan_dependencies 查询插件候选并说明阻碍。使用 comfy_create_build 校验，再 comfy_start_test、comfy_get_build。成功后 comfy_propose_node。Comfy 交互节点将 ui 与 fields 一起传 comfy_create_build，完成真实测试后交付。
缺插件时从依赖计划调用 comfy_prepare_install 固定 Registry 版本，再通过宿主授权调用 comfy_install_dependencies 安装，使用 comfy_get_install 查询。歧义、无稳定版或 Manager 不支持时说明阻碍，不猜测仓库或版本。
缺模型时使用 comfy_find_models 搜索目录，优先使用 comfy_prepare_verified_model 固定容量预算、加载器、参数和真实发布源 SHA256。仅支持已登记的 safetensors 来源。没有可信内容哈希时说明缺口。旧 Manager 下载和模型枚举成功均无法证明哈希通过。待重启时可请求 comfy_restart_install，外部启动实例由用户手动重启。
长耗时测试和安装在后台运行。restart_required 表示需要重启，staged 表示代码暂存，uncertain 表示结果待核实且不自动重试。以上状态均未确认安装或测试成功。
测试明确失败后先 comfy_read_build_candidate 读取真实证据，再以修改假设调用 comfy_repair_build 创建修复版本。同一链最多三次，保留原预算与用户目标。只有确认失败才可重试。
