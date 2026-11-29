"""路由模块（自 main.py 拆出，2026-10-22 P1-3 继续拆分）

前缀: /api/smart-prompt
"""
from fastapi import HTTPException
import json, os, urllib.error, urllib.request, uuid
from fastapi import APIRouter

import main as _main

router = APIRouter()


def _config_file():
    """配置文件路径统一走 main 的账号目录，避免与 core/smart_prompt.py 读写两份配置。"""
    return _main.smart_prompt_config_path()


@router.get("/api/smart-prompt/config")
async def get_smart_prompt_config():
    """获取智能提示词的 provider 选择"""
    config_file = _config_file()
    try:
        if os.path.exists(config_file):
            with open(config_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # [2026-07-28] 返回 channel + provider_id + comfyui 工作流/模型
                return {
                    "provider_id": data.get("provider_id", ""),
                    "channel": data.get("channel", "api"),
                    "comfyui_workflow": data.get("comfyui_workflow", "提示词/文生提示词.json"),
                    "comfyui_model": data.get("comfyui_model", ""),
                }
    except Exception:
        pass
    return {"provider_id": "", "channel": "api", "comfyui_workflow": "提示词/文生提示词.json", "comfyui_model": ""}

@router.post("/api/smart-prompt/config")
async def save_smart_prompt_config(payload: dict):
    """保存智能提示词的 provider 选择"""
    config_file = _config_file()
    os.makedirs(os.path.dirname(config_file), exist_ok=True)
    data = {}
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            pass
    # [2026-07-28] 存 channel + provider_id + comfyui 工作流/模型
    data["provider_id"] = payload.get("provider_id", "")
    channel = payload.get("channel", "api")
    if channel not in ("api", "comfyui"):
        channel = "api"
    data["channel"] = channel
    data["comfyui_workflow"] = payload.get("comfyui_workflow", "提示词/文生提示词.json") or "提示词/文生提示词.json"
    data["comfyui_model"] = payload.get("comfyui_model", "") or ""
    _main.atomic_write_json(config_file, data, ensure_ascii=False, indent=2)
    return {"success": True, "channel": channel, "provider_id": data["provider_id"], "comfyui_workflow": data["comfyui_workflow"], "comfyui_model": data["comfyui_model"]}

@router.post("/api/smart-prompt/test")
async def smart_prompt_test(req: _main.SmartPromptRequest):
    """测试当前选中的模型/工作流是否可用 (轻量探针，不跑完整生成)

    - API 通道: 直接对选中 provider 发一次最小推理调用 (不走 provider 降级 fallback)，
      能真实发现过期 key / 地址错误 / 模型不存在等问题。
    - 本地 ComfyUI 通道: 校验 ComfyUI 连通性 + 工作流文件存在 + (若指定) llama 模型在可用列表。
      不实际跑工作流 (本地 LLM 推理约 18s，过重)。
    """
    if (req.channel or "api") == "comfyui":
        return await _smart_prompt_comfyui_test(req)

    # === API 通道: 直接测试选中 provider (无 fallback) ===
    provider_id = req.provider_id or ""
    try:
        from prompt.core import config as _sp_config
    except Exception:
        _sp_config = None
    try:
        if _sp_config is not None:
            config = dict(_sp_config.resolve(provider_id))
        else:
            config = dict(_main.load_config())
        config["max_tokens"] = 256
        config["temperature"] = 0.1
        raw = _main._sp_call_llm("ping", "你是提示词扩写助手，请只回复 ok。", config)
        if isinstance(raw, str) and raw.startswith("ERROR:"):
            return {"success": False, "channel": "api", "provider_id": provider_id,
                    "detail": raw[len("ERROR:"):].strip()}
        return {"success": True, "channel": "api", "provider_id": provider_id, "detail": "模型可用"}
    except Exception as e:
        return {"success": False, "channel": "api", "provider_id": provider_id,
                "detail": f"测试异常: {e}"}


async def _smart_prompt_comfyui_test(req: _main.SmartPromptRequest):
    """本地 ComfyUI 通道可用性探针 (不实际跑工作流)"""
    wf_rel = req.comfyui_workflow or "提示词/文生提示词.json"
    # 1) 连通性
    try:
        urllib.request.urlopen(f"http://{_main.COMFYUI_ADDRESS}/system_stats", timeout=8).read()
    except Exception as e:
        return {"success": False, "channel": "comfyui",
                "detail": f"ComfyUI 不可达 ({_main.COMFYUI_ADDRESS}): {e}"}
    # 2) 工作流文件存在 + 名称合法
    if not _main.WORKFLOW_NAME_RE.match(wf_rel):
        return {"success": False, "channel": "comfyui", "detail": f"工作流名称非法: {wf_rel}"}
    wf_path = os.path.join(_main.WORKFLOW_DIR, *wf_rel.split("/"))
    if not os.path.exists(wf_path):
        return {"success": False, "channel": "comfyui", "detail": f"工作流文件不存在: {wf_rel}"}
    # 3) (可选) llama 模型在 ComfyUI 可用列表
    if req.comfyui_model:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"http://{_main.COMFYUI_ADDRESS}/object_info/llama_cpp_model_loader")
                resp.raise_for_status()
                info = resp.json() or {}
            node_info = info.get("llama_cpp_model_loader", {}) or {}
            inputs = node_info.get("input", {}) or node_info.get("input_required", {}) or {}
            required = inputs.get("required", {}) if isinstance(inputs, dict) else {}
            model_input = required.get("model") or []
            avail = model_input[0] if (isinstance(model_input, (list, tuple)) and len(model_input) > 0 and isinstance(model_input[0], list)) else []
            avail = [str(m) for m in avail]
            if req.comfyui_model not in avail:
                return {"success": False, "channel": "comfyui",
                        "detail": f"模型不在 ComfyUI 可用列表: {req.comfyui_model}"}
        except Exception as e:
            return {"success": False, "channel": "comfyui", "detail": f"无法获取 ComfyUI 模型列表: {e}"}
    suffix = f"，模型[{req.comfyui_model}]可用" if req.comfyui_model else ""
    return {"success": True, "channel": "comfyui",
            "detail": f"ComfyUI 可达，工作流[{wf_rel}]可用{suffix}"}

# === 提示词预设 CRUD ===
@router.post("/api/smart-prompt")
async def smart_prompt(req: _main.SmartPromptRequest):
    """智能提示词生成: 中文描述 → 扩写后 prompt (支持 LLM 平台或本地 ComfyUI 工作流)"""
    # === Local ComfyUI workflow channel (added 2026-07-28) ===
    if (req.channel or "api") == "comfyui":
        try:
            return await _main._smart_prompt_comfyui(req)
        except HTTPException:
            raise
        except Exception as e:
            import traceback
            return {"success": False, "prompt": "", "negative": "", "raw": "", "error": str(e), "traceback": traceback.format_exc()[-1500:]}
    try:
        return _main.generate_smart_prompt(
            req.prompt,
            preset_id=req.preset_id,
            config_override=req.config,
            provider_id_override=req.provider_id,
        )
    except Exception as e:
        return {"success": False, "prompt": "", "negative": "", "raw": "", "error": str(e), "traceback": traceback.format_exc()[-1500:]}
