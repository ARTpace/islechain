"""Offline Codex JSONL protocol fixture; no model calls or authentication."""
import json
import sys
from pathlib import Path

prompt = sys.stdin.buffer.read().decode('utf-8')
print(json.dumps(dict(type='thread.started', thread_id='fixture-session')), flush=True)
Path('src').mkdir(exist_ok=True)
score = 2 if 'Change the score to 2' in prompt else 1
Path('src/agent.ts').write_text(f'export const score = {score};\n', encoding='utf-8')
for assignment, name in (('Implement A', 'a'), ('Implement B', 'b')):
    if assignment in prompt:
        Path(f'src/{name}.txt').write_text(name, encoding='utf-8')
print(json.dumps(dict(type='item.completed', item=dict(type='agent_message', text='Fixture task complete'))), flush=True)
print(json.dumps(dict(type='turn.failed' if 'fixture-fail' in prompt else 'turn.completed')), flush=True)
