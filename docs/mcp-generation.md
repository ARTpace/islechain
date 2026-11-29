# 通过 MCP 调用 IsleChain 生成工具

启动并登录本机 IsleChain，在 **MCP 工具 → 复制 IsleChain MCP 配置** 一键复制，然后粘贴到支持 stdio 的 MCP 客户端。配置包含当前登录令牌。同一账号重新登录或退出登录后，需要用新令牌重新复制。

也可以手动添加下列配置。客户端需要能在同一台电脑上运行安装了项目依赖的 Python。

```json
{
  "mcpServers": {
    "islechain": {
      "command": "py",
      "args": ["-3.13", "H:/AI-Tools/islechain/tools/islechain_mcp.py"],
      "env": {
        "ISLECHAIN_URL": "http://127.0.0.1:7000",
        "ISLECHAIN_TOKEN": "<IsleChain 登录令牌>"
      }
    }
  }
}
```

令牌来自 IsleChain 登录会话，用于访问当前账号的任务和资产。通过客户端的私有环境变量保存。更新后重启 IsleChain，使游戏项目的 GLB 下载生效。

- 生图和颜色贴图用 `generate_image`，再用 `image_status` 查询。已有 ComfyUI 工作流可用 `list_image_workflows`、`get_image_workflow` 和 `run_image_workflow` 调用。
- PBR 用 `generate_pbr`，输入画布中已保存的颜色图 URL，可选法线图。用 `pbr_status` 取各贴图 URL，再用 `download_asset` 保存到本地。可用 `export_material_to_designer` 发送到 Substance 3D Designer。
- 3D 用 `generate_model` 或 `generate_rodin_model`。游戏项目中的 3D 任务支持文生模型、图生模型、重新贴材质、重拓扑和动画。模型生成后可下载到本地，也可通过 `adopt_model` 加入游戏项目。
- 视频用 `list_video_models`、`generate_video` 和 `video_status`。
- 调用参数由当前 IsleChain 的 OpenAPI 提供。请求体放在 `body`，路径和查询参数放在外层。生成类调用可能消耗已配置供应商的额度。

模型贴图重绘使用 `repaint_model_texture`。它通过 Playwright 启动本机 Edge 运行重绘引擎。也可设置 `ISLECHAIN_REPAINT_BROWSER=chrome` 使用 Chrome。模型、图片、遮罩及输出目录使用本机绝对路径。

1. 传入 `model`、`destination`，再指定 `batch`（4、6 或 9）或 `poses`（自定义相机坐标），获取编号从 0 开始的视角 PNG。
2. 用现有生图或工作流工具重绘视角 PNG。需要局部重绘时，将同一视角的遮罩传给所用的图像编辑工作流。
3. 用相同视角参数再次调用，指定新的 `destination`，并在 `layers` 中提供 `view` 编号、重绘图 `image` 和可选的 `mask`。视角遮罩会投射到 UV，也可用 `mask_space: "uv"` 导入 UV 遮罩。结果包括烘焙贴图、覆盖指标和静态 GLB。
