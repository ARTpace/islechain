# 抠图多后端（ComfyUI 掉线也能用）

三层后端，按 `cutout-settings.json` 的顺序降级；任一后端报错自动换下一个，结果缓存和落盘位置与原来一致（`output/<账号>/抠图/`）。

| 后端 | 技术 | 依赖 | 适用 |
| --- | --- | --- | --- |
| `comfyui` | ComfyUI + RMBG/BiRefNet/SAM3 节点 | ComfyUI 在线 | 默认，质量与精修分支最全 |
| `onnx` | onnxruntime 本地推理（BiRefNet / IS-Net / U2Net） | `pip install onnxruntime numpy` | ComfyUI 掉线、离线环境 |
| `remote` | 云端 HTTP 抠图接口 | API Key | 本机算力不够时 |
| `browser` | @imgly/background-removal（WASM，前端） | 浏览器联网 | 服务端全挂时最后兜底 |

## 1. 本地 ONNX（推荐先开这个）

```powershell
# 下载权重（默认推荐 birefnet-general-lite，214 MB，MIT）
python tools\fetch_cutout_onnx.py
python tools\fetch_cutout_onnx.py --list        # 看已下载状态
python tools\fetch_cutout_onnx.py --model isnet-general-use u2net   # 轻量备选
```

权重落在 `<用户数据>/models/cutout/`（Windows 为 `%APPDATA%\islechain\models\cutout`）。CPU 单张约 1–3 秒（1024 输入），无需显卡。

模型来源均为 rembg 官方 MIT 发布（GitHub Release v0.0.0），预处理与其 rembg 实现逐行对齐：

- `birefnet-general-lite`：1024，mean(0.485,0.456,0.406)/std(0.229,0.224,0.225)+sigmoid
- `isnet-general-use`：1024，mean(0.5)/std(1.0)，无 sigmoid
- `u2net`：320，同上
- `birefnet-general`：900 MB，质量最好但首次加载慢

不要选 RMBG-2.0 的 ONNX 权重：它是 CC BY-NC 4.0，商用需授权。

## 2. 云端接口（可选）

只要服务能「收一张图、回一张透明 PNG」，就能接：

```json
{
  "order": ["comfyui", "onnx", "remote"],
  "onnx_model": "birefnet-general-lite",
  "remote": {
    "provider": "removebg",
    "api_key": "",
    "key_env": "REMOVE_BG_API_KEY"
  }
}
```

- `provider` 取 `removebg` / `photoroom` / `custom`
- 密钥可以写在配置的 `api_key`，也可以写进 `<用户数据>/api.env`，用 `key_env` 指向变量名
- `custom` 需要补 `url`、`header`、`prefix`（如 `Bearer `）、`field`（表单字段名）、`data`；返回二进制图或 `{"image": base64}` / `{"url": ...}` 都能解析

阿里云智能抠图（`/rest/ai/image/matting`）需要 ACS 签名，用 `custom` 先挂一个自建转发（转发服务里做签名）更省事。

## 3. 浏览器兜底

服务端三路都不可用时，`image-cutout-client.js` 会动态加载 `static/js/cutout-local.js`，从 jsDelivr 拉 `@imgly/background-removal`（WASM，模型约 30 MB，首次需联网），抠完把 PNG POST 回 `/api/image-cutout/save` 落盘成正式资源。

要关闭这一层：调用时传 `options.local = false`。

## 4. 状态自查

```powershell
curl http://127.0.0.1:7000/api/image-cutout/backends
```

返回每个后端的 `ready`/`detail`，ComfyUI 探测超时 2 秒，不会卡住页面。
