"""Continue an IsleChain role conversation from a terminal."""
import argparse
import json
import os
import sys
from urllib.parse import quote

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("persona", help="Role ID from the role library")
    parser.add_argument("message")
    parser.add_argument("--conversation", default="")
    parser.add_argument("--port", type=int, default=7000)
    args = parser.parse_args()
    token = os.environ.get("ISLECHAIN_TOKEN")
    if not token:
        parser.error("Set ISLECHAIN_TOKEN to your IsleChain account token")
    path = "/api/packs/personas/" + quote(args.persona, safe="") + "/trial/stream"
    try:
        with httpx.stream("POST", f"http://127.0.0.1:{args.port}" + path,
                          headers={"Authorization": "Bearer " + token}, timeout=150,
                          json={"task": args.message, "conversation_id": args.conversation}) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                if event["type"] == "meta":
                    print("Conversation:", event["conversation"]["id"], file=sys.stderr)
                elif event["type"] == "delta":
                    print(event["delta"], end="", flush=True)
                elif event["type"] == "error":
                    print(event["detail"], file=sys.stderr)
                    return 1
                elif event["type"] == "done":
                    print()
                    return 0
    except KeyboardInterrupt:
        return 130
    except (httpx.HTTPError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print("Conversation ended before completion", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
