"""Connect one private Telegram chat to an IsleChain role."""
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("persona")
    parser.add_argument("chat_id", type=int)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=7000)
    args = parser.parse_args()
    bot = os.environ.get("ISLECHAIN_TELEGRAM_TOKEN")
    token = os.environ.get("ISLECHAIN_TOKEN")
    if not bot or not token:
        parser.error("Set ISLECHAIN_TELEGRAM_TOKEN and ISLECHAIN_TOKEN")
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    binding = [args.chat_id, args.persona, args.port]
    if state and state.get("binding") != binding:
        parser.error("Use a separate state file for each chat and role binding")
    state["binding"] = binding
    telegram = "https://api.telegram.org/bot" + bot
    endpoint = f"http://127.0.0.1:{args.port}/api/packs/personas/{quote(args.persona, safe='')}/trial/stream"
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

        def reply(text):
            result = ""
            with client.stream("POST", endpoint, headers={"Authorization": "Bearer " + token},
                               json={"task": text, "conversation_id": state.get("conversation", "")}) as response:
                if not response.is_success:
                    raise RuntimeError(f"IsleChain request failed ({response.status_code})")
                for line in response.iter_lines():
                    if line.startswith("data: "):
                        event = json.loads(line[6:])
                        if event["type"] == "done":
                            state["conversation"] = event["conversation"]["id"]
                            result = event["message"]["content"]
                            break
                        if event["type"] == "error":
                            raise RuntimeError("IsleChain model request failed")
            if not result:
                raise RuntimeError("IsleChain stream ended without a reply")
            save()
            for start in range(0, len(result), 2000):
                telegram_call("sendMessage", {"chat_id": args.chat_id, "text": result[start:start + 2000]})

        try:
            while True:
                try:
                    updates = telegram_call("getUpdates", {"offset": state.get("offset", 0), "timeout": 25,
                                                           "allowed_updates": ["message"]})
                except httpx.TransportError:
                    time.sleep(5)
                    continue
                for update in updates:
                    state["offset"] = update["update_id"] + 1
                    save()
                    handle_update(update, args.chat_id, reply)
                    save()
        except KeyboardInterrupt:
            return 0
        except (httpx.HTTPError, RuntimeError, ValueError, OSError):
            print("Telegram bridge stopped. Check the bot, local account, network and model configuration.")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
