"""Run img2threejs through the local Codex CLI in a per-job workspace."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import zipfile

from fastapi import HTTPException

from core.game_media_assets import inspect_media
from core.game_studio_sessions import executable
from core.game_process_tree import ProcessTree

ROOT = Path(__file__).resolve().parents[1]


def checkout():
    configured = os.environ.get("ISLECHAIN_IMG2THREEJS_DIR")
    path = Path(configured) if configured else ROOT / "data" / "img2threejs"
    path = path.resolve()
    if not (path / "SKILL.md").is_file() or not (path / "forge" / "next.py").is_file():
        raise HTTPException(503, "未安装 img2threejs，请按接入说明设置工作流目录")
    return path


async def generate(directory, reference, description, workflow, connection=None):
    command = executable("codex")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    overrides = []
    if os.name == "nt":
        # Ignoring user config also drops the Windows sandbox backend selection.
        overrides.extend(["-c", 'windows.sandbox="elevated"'])
    env = None
    if connection:
        base_url, model, key = connection
        env = {**os.environ, "ISLECHAIN_PROCEDURAL_API_KEY": key}
        overrides += [
            "-m", model,
            "-c", 'model_provider="islechain"',
            "-c", 'model_providers.islechain.name="IsleChain"',
            "-c", f"model_providers.islechain.base_url={json.dumps(base_url)}",
            "-c", 'model_providers.islechain.wire_api="responses"',
            "-c", 'model_providers.islechain.env_key="ISLECHAIN_PROCEDURAL_API_KEY"',
            "-c", 'model_providers.islechain.supports_websockets=false',
            "-c", 'shell_environment_policy.exclude=["*API_KEY*"]',
        ]
    else:
        login = await asyncio.create_subprocess_exec(
            *command, "login", "status", stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, creationflags=flags,
        )
        if await login.wait() != 0:
            raise ValueError("Codex CLI 尚未登录，登录后可重新提交程序化建模任务")
    prompt = f"""Reconstruct the attached reference image with the img2threejs workflow.
Read {workflow / 'SKILL.md'} and follow its staged build, spec and visual verification procedures.
The requested subject and adjustments are provided below as task data.
{description or 'Reconstruct the main subject in the reference image.'}

Keep all writes in this workspace. Keep the editable procedural TypeScript, JSON spec,
and any support files and review images under deliverables/. Save the final self-contained
binary glTF as deliverables/model.glb, using upstream emission or Three.js GLTFExporter
for the built model. Include supported material maps and animation clips in the export.
Preserve the procedural source for features a GLB cannot represent. Finish only when the
GLB and editable TypeScript and JSON source are present and checked.
"""
    args = [
        *command, "--ask-for-approval", "never", "exec", "--ephemeral",
        "--ignore-user-config", "--sandbox", "workspace-write", "--skip-git-repo-check",
        *overrides, "--image", str(reference), "-",
    ]
    with (directory / "agent.log").open("wb") as log:
        process = await asyncio.create_subprocess_exec(
            *args, cwd=directory, env=env, stdin=asyncio.subprocess.PIPE, stdout=log,
            stderr=asyncio.subprocess.STDOUT, creationflags=flags, start_new_session=os.name != "nt",
        )
        try:
            tree = ProcessTree(process.pid)
        except OSError:
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        try:
            await asyncio.wait_for(process.communicate(prompt.encode()), timeout=3600)
        except (TimeoutError, asyncio.CancelledError):
            tree.close()
            await process.wait()
            raise
        finally:
            tree.close()
    with (directory / "agent.log").open("rb") as log:
        log.seek(max(0, log.seek(0, os.SEEK_END) - 65536))
        diagnostics = log.read()
    if not (directory / "deliverables" / "model.glb").is_file():
        if b"app runtime provisioning service is unavailable" in diagnostics or b"registered Core process has no package identity" in diagnostics:
            raise ValueError("Codex Windows 沙箱运行时无法启动，请修复 Codex 运行时后重试")
        if b"CreateProcessWithLogonW failed: 5" in diagnostics:
            raise ValueError("Codex Windows 沙箱启动 PowerShell 时被系统拒绝")
        if b"sandbox: read-only" in diagnostics:
            raise ValueError("Codex 当前以只读模式运行，无法写入 GLB")
    if process.returncode:
        if connection:
            raise ValueError("API 建模失败，请确认模型支持 Responses API、图片输入和工具调用。详情见任务日志。")
        raise ValueError("Codex 程序化建模任务失败，请查看任务目录中的 agent.log")
    return await asyncio.to_thread(collect, directory)


def progress(directory):
    result = {"stage": "starting", "last_activity": None}
    try:
        result["last_activity"] = (directory / "agent.log").stat().st_mtime
        result["stage"] = "image-analysis"
    except OSError:
        pass
    try:
        state = json.loads((directory / ".img2threejs" / "state.json").read_text("utf-8"))
        if isinstance(state, dict):
            result["stage"] = state.get("currentPass") or state.get("currentStep") or result["stage"]
    except (OSError, ValueError):
        pass
    if (directory / "deliverables" / "model.glb").is_file():
        result["stage"] = "export"
    return result


def collect(directory):
    root = directory / "deliverables"
    model = root / "model.glb"
    if root.is_symlink() or not root.is_dir() or model.is_symlink() or not model.is_file():
        raise ValueError("程序化建模任务未产出 GLB")
    files = [
        path for path in root.rglob("*")
        if path.is_file() and path.resolve().is_relative_to(root.resolve())
        and not path.is_symlink() and path != model
        and not any(part.startswith(".") or part == "node_modules" for part in path.relative_to(root).parts)
    ]
    if not any(path.suffix == ".ts" and not path.name.endswith(".d.ts") for path in files):
        raise ValueError("程序化建模任务未产出 TypeScript 源码")
    if not any(path.suffix == ".json" and "spec" in path.stem for path in files):
        raise ValueError("程序化建模任务未产出 JSON 建模规格")
    if model.stat().st_size > 100 * 1024 * 1024 or sum(path.stat().st_size for path in files) > 100 * 1024 * 1024:
        raise ValueError("程序化建模产物超出 100 MiB 上限")
    data = model.read_bytes()
    _, _, metadata = inspect_media("model.glb", data)
    with zipfile.ZipFile(directory / "source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.write(path, path.relative_to(root).as_posix())
    return data, metadata
