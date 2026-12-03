"""Connect one private Telegram chat to an IsleChain conversation, role or project team."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import quote

import httpx


def handle_update(update, chat_id, reply):
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    text = message.get("text") or ""
    if chat.get("type") == "private" and chat.get("id") == chat_id and text.strip():
        reply(text.strip()[:4000])


def reply_from_stream(client, endpoint, headers, payload, remember_conversation):
    with client.stream('POST', endpoint, headers=headers, json=payload) as response:
        if not response.is_success:
            raise RuntimeError(f'IsleChain request failed ({response.status_code})')
        for line in response.iter_lines():
            if not line.startswith('data: ') or line == 'data: [DONE]':
                continue
            event = json.loads(line[6:])
            if event['type'] in ('meta', 'done') and event.get('conversation'):
                remember_conversation(event['conversation']['id'])
            if event['type'] == 'done' and event['message'].get('content'):
                return event['message']['content']
            if event['type'] == 'error':
                raise RuntimeError('IsleChain model request failed')
    raise RuntimeError('IsleChain stream ended without a reply')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("persona", help="Role or team ID, or '-' for --chat")
    parser.add_argument("chat_id", type=int)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=7000)
    parser.add_argument("--project", help="Bound IsleChain project ID")
    parser.add_argument("--session", help="Bound local workbench session ID")
    parser.add_argument("--party-chat", action="store_true", help="Dispatch to a saved team in chat")
    parser.add_argument("--chat", action="store_true", help="Use an ordinary text conversation")
    parser.add_argument("--provider", help="OpenAI-compatible provider ID for --chat")
    parser.add_argument("--model", help="Chat model for --chat")
    parser.add_argument("--agent", choices=("codex", "claude", "opencode"), default="codex")
    args = parser.parse_args()
    if bool(args.project) != bool(args.session):
        parser.error("--project and --session must be supplied together")
    if args.party_chat and args.project:
        parser.error("--party-chat uses the chat queue and cannot be combined with --project")
    if args.chat and (args.project or args.party_chat or args.persona != '-' or not args.provider or not args.model):
        parser.error("Use '-' with --chat and specify --provider and --model")
    if not args.chat and (args.persona == '-' or args.provider or args.model):
        parser.error("'-', --provider and --model require --chat")
    bot = os.environ.get("ISLECHAIN_TELEGRAM_TOKEN")
    token = os.environ.get("ISLECHAIN_TOKEN")
    if not bot or not token:
        parser.error("Set ISLECHAIN_TELEGRAM_TOKEN and ISLECHAIN_TOKEN")
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    binding = [args.chat_id, args.persona, args.port]
    if args.project:
        binding.extend((args.project, args.session, args.agent))
    if args.party_chat:
        binding.append("party-chat")
    if args.chat:
        binding.extend(("chat", bot.partition(':')[0], args.provider, args.model))
    if state and state.get("binding") != binding:
        parser.error("Use a separate state file for each chat and binding")
    state["binding"] = binding
    telegram = "https://api.telegram.org/bot" + bot
    base = f"http://127.0.0.1:{args.port}"
    endpoint = (f"{base}/api/chat/stream" if args.chat else
                f"{base}/api/packs/personas/{quote(args.persona, safe='')}/trial/stream")
    args.state.parent.mkdir(parents=True, exist_ok=True)

    def save():
        pending = args.state.with_suffix(args.state.suffix + ".tmp")
        pending.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        pending.replace(args.state)

    with httpx.Client(timeout=150, trust_env=False) as client:
        def telegram_call(method, data):
            response = client.post(f"{telegram}/{method}", json=data)
            payload = response.json()
            if not response.is_success or not payload.get("ok"):
                raise RuntimeError(f"Telegram {method} failed ({response.status_code})")
            return payload["result"]

        def send(text, *, preview=False):
            for start in range(0, len(text), 2000):
                data = {"chat_id": args.chat_id, "text": text[start:start + 2000]}
                if not preview:
                    data["link_preview_options"] = {"is_disabled": True}
                telegram_call("sendMessage", data)

        def dispatch(text):
            if len(text) > 2000:
                send("小队任务最多 2000 字，请缩短后重发。")
                return
            team = quote(args.persona, safe="")
            base = f"http://127.0.0.1:{args.port}"
            workbench = f"{base}/static/game-workbench.html?projectId={quote(args.project, safe='')}"
            headers = {
                "Authorization": "Bearer " + token,
                "X-Art-Runtime": "1",
                "Accept": "text/event-stream",
            }
            payload = {
                "need": text, "project_id": args.project, "session_id": args.session, "agent": args.agent,
            }
            try:
                with client.stream("POST", f"{base}/api/packs/parties/{team}/run",
                                   headers=headers, json=payload, timeout=2000) as response:
                    if not response.is_success:
                        send(f"派工失败（HTTP {response.status_code}）。请检查项目、副本和小队配置。")
                        return
                    send("小队已接收任务，队长正在分工。")
                    members = {}
                    for line in response.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        event = json.loads(line[6:])
                        name = event.get("name") or event["id"]
                        if event["status"] == "running":
                            if event.get("sessionId"):
                                send(f"{name} 正在开发。")
                            continue
                        members[event["id"]] = f"{name}：{'完成' if event['status'] == 'done' else '失败'}"
                    if members:
                        send("小队结果\n" + "\n".join(members.values()) + "\n在电脑上打开工作台：" + workbench)
                    else:
                        send("小队连接已结束，未收到结果。请在工作台查看运行记录。")
            except (httpx.TransportError, ValueError, KeyError):
                send("任务状态连接中断，请先到工作台查看，避免重复派工。\n" + workbench)

        def dispatch_chat(text):
            headers = {"Authorization": "Bearer " + token}
            query, *argument = text.split(maxsplit=1)
            if query == "/状态":
                run_ids = state.get("party_runs", [])
                if not run_ids:
                    send("这个私聊还没有已接收的小队任务。")
                    return
                run_id = argument[0] if argument else run_ids[-1]
                if run_id not in run_ids:
                    send("请输入本聊天收到的任务编号。")
                    return
                response = client.get(f"{base}/api/party/run/{run_id}", headers=headers)
                if not response.is_success:
                    send(f"读取任务失败（HTTP {response.status_code}）。")
                    return
                run = response.json()
                steps = run.get("steps") or []
                done = sum(step.get("status") == "done" for step in steps)
                lines = [run_id, f"状态 {run['status']}"]
                if steps:
                    lines.append(f"已完成 {done}/{len(steps)} 步")
                if run.get("summary"):
                    lines.append(run["summary"])
                send("\n".join(lines))
                return
            payload = {
                "party_id": args.persona, "dispatch": True,
                "conversation_id": state.get("conversation", ""),
                "request_id": f"telegram-{args.chat_id}-{state['offset'] - 1}",
                "message": text.removeprefix("/派工 ").strip(),
                "server_ids": [],
            }
            try:
                with client.stream("POST", f"{base}/api/party/stream", headers=headers,
                                   json=payload, timeout=150) as response:
                    if not response.is_success:
                        send(f"派工失败（HTTP {response.status_code}）。")
                        return
                    for line in response.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        if line == "data: [DONE]":
                            break
                        event = json.loads(line[6:])
                        if event["type"] == "meta":
                            state["conversation"] = event["conversationId"]
                            run_id = event["runId"]
                            state["party_runs"] = (state.get("party_runs", []) + [run_id])[-20:]
                            save()
                            send(f"任务已接收。发送 /状态 查看进度。\n任务编号 {run_id}")
                            break
            except (httpx.TransportError, ValueError, KeyError):
                send("任务连接中断，请在电脑端查看小队对话。")

        def reply(text):
            headers = {'Authorization': 'Bearer ' + token}
            payload = {'conversation_id': state.get('conversation', '')}
            if args.chat:
                provider_response = client.get(f'{base}/api/providers', headers=headers)
                provider_response.raise_for_status()
                configured = next((row for row in provider_response.json()['providers']
                                   if row.get('id') == args.provider), {})
                if (not configured or str(configured.get('protocol') or 'openai').lower() != 'openai'
                        or not configured.get('enabled', True) or args.model not in configured.get('chat_models', [])):
                    raise RuntimeError('Choose an enabled OpenAI-compatible chat provider and model')
                payload.update(message=text, provider=args.provider, model=args.model, mode='chat', use_tools=False)
            else:
                payload['task'] = text

            def remember(conversation_id):
                if state.get('conversation') != conversation_id:
                    if state.get('conversation'):
                        raise RuntimeError('IsleChain changed the conversation binding')
                    state['conversation'] = conversation_id
                    save()

            send(reply_from_stream(client, endpoint, headers, payload, remember), preview=not args.chat)

        if args.party_chat:
            handler = dispatch_chat
            help_text = "发送任务说明即可派工。\n/状态 查看最近任务\n/状态 任务编号 查看指定任务"
        elif args.project:
            handler = dispatch
            help_text = "发送需求即可交给已绑定的项目小队。成员进度会在此回复。"
        else:
            handler = reply
            help_text = "发送文字即可继续已绑定的对话。"

        def handle_text(text):
            if text == '/帮助':
                send(help_text)
            else:
                handler(text)

        try:
            while True:
                try:
                    updates = telegram_call("getUpdates", {"offset": state.get("offset", 0), "timeout": 25,
                                                           "allowed_updates": ["message"]})
                except httpx.TransportError:
                    time.sleep(5)
                    continue
                for update in updates:
                    next_offset = update['update_id'] + 1
                    if next_offset <= state.get('offset', 0):
                        continue
                    state["offset"] = next_offset
                    save()
                    handle_update(update, args.chat_id, handle_text)
                    save()
        except KeyboardInterrupt:
            return 0
        except (httpx.HTTPError, RuntimeError, ValueError, OSError, KeyError):
            print("Telegram bridge stopped. Check the bot, local account, network and model configuration.")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
