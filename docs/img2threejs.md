# 程序化建模

在本机打开 IsleChain 的 **3D 生成**，上传参考图，选择 **程序化建模**，点击 **立即生成**。任务沿用 3D 预览和历史记录，完成后可以下载 GLB 或源码 ZIP。源码 ZIP 包含上游流程生成的 TypeScript、JSON 建模规格及交付目录中的辅助文件。动画和材质以实际导出的文件为准。

在 **建模模型** 下拉框可选择 IsleChain API 设置中已启用、已配置密钥的聊天模型。模型需要支持 OpenAI Responses API、图片输入和工具调用。选择 API 模型后可直接使用已保存的密钥。选择 **本机 Codex 登录** 时使用 Codex 登录会话。

后台使用 Codex CLI，在每个任务的独立工作目录运行 img2threejs。需要 Node.js、Git、Python 和支持 Codex 工作区沙箱的运行环境。

从 IsleChain 根目录安装工作流：

```powershell
git clone https://github.com/img2threejs/img2threejs.git data/img2threejs
git -C data/img2threejs checkout --detach 0c0c49bc168e648dbaf9c8c080474de0b3a941b6
```

已有独立的上游检出目录时，可为 IsleChain 设置 `ISLECHAIN_IMG2THREEJS_DIR`。MCP 客户端可以调用 `generate_rodin_model`，在 `body` 中设置 `provider: "img2threejs"` 和 `dry_run: false`。使用 `rodin_status` 查询任务，再用 `download_rodin_model` 下载 GLB 或指定 `fmt: "source"` 下载源码。

通过 MCP 选择 API 模型时，在同一个 `body` 中传入 API 设置里的 `provider_id` 和 `model`。

当前入口调用上游 Agent 流程。上游额外插件及专用导出格式尚无独立的 IsleChain 界面入口。
