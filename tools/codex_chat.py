"""Text and image-input chat through the local Codex login."""
import asyncio
import base64
import json
from pathlib import Path
import tempfile

from core.game_studio_sessions import executable


async def reply(messages, model):
    with tempfile.TemporaryDirectory(prefix="art-codex-chat-") as work:
        argv = [*executable("codex"), "--ask-for-approval", "never", "exec",
                "--ignore-user-config", "--json", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "unified_exec",
                "-C", work]
        if model != "auto":
            argv.extend(["-m", model])
        transcript = []
        image_count = 0
        for message in messages:
            content = message["content"]
            if isinstance(content, list):
                lines = []
                for part in content:
                    if part.get("type") == "text":
                        lines.append(part["text"])
                    elif part.get("type") == "image_url":
                        url = part["image_url"]["url"]
                        header, sep, encoded = url.partition(",")
                        extensions = {"data:image/png;base64": ".png", "data:image/jpeg;base64": ".jpg",
                                      "data:image/webp;base64": ".webp"}
                        if not sep or header not in extensions:
                            raise ValueError("Codex CLI 对话仅接受内嵌 PNG、JPEG 或 WebP")
                        image_count += 1
                        image = Path(work) / f"image-{image_count}{extensions[header]}"
                        image.write_bytes(base64.b64decode(encoded, validate=True))
                        argv.extend(["--image", str(image)])
                        lines.append(f"[Attached image {image_count}]")
                content = "\n".join(lines)
            transcript.append({"role": message["role"], "content": content})
        prompt = ("Answer the latest user turn using the conversation below. Follow the system entry. "
                  "Return text only. Leave image generation to the host application.\n"
                  + json.dumps(transcript, ensure_ascii=False))
        proc = await asyncio.create_subprocess_exec(
            *argv, "-", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            raw, _ = await asyncio.wait_for(proc.communicate(prompt.encode()), 180)
        except (TimeoutError, asyncio.CancelledError):
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
    answers, usage = [], None
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            answers.append(item.get("text", ""))
        elif event.get("type") == "turn.completed":
            usage = event.get("usage")
    if proc.returncode or not answers:
        raise ValueError("Codex CLI 对话失败，请检查 CLI 登录、模型和额度")
    return "\n".join(answers).strip(), usage
