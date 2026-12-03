"""接口验收：一轮对话真的会推 file_edits 事件，并写进保存的助手消息。

把 agent_runtime.run_model 换成「直接写工作区文件」，不请求真实模型；
跑完清掉这轮写的文件、快照段和测试会话，不留垃圾。
"""
import json
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main
from core import agent_runtime, workspace_files
from fastapi.testclient import TestClient

TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
OWNER = main.safe_user_id(main.get_username_by_token(TOKEN), None)
TARGET = 'fel-e2e.md'
SENTENCE = '把这一句写进工作区'
problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


async def fake_run_model(base, hdrs, model, messages, server_ids, *, emit, stream_text,
                         policy_context=None, **kwargs):
    owner = (policy_context.owner if policy_context else '') or ''
    await stream_text('我把这句写进工作区了。')
    workspace_files.write_file(TARGET, '第一行\n第二行\n', owner=owner, tool='fs_write')
    workspace_files.write_file(TARGET, '第一行\n第二行\n第三行\n', owner=owner, tool='fs_edit')
    return {'text': '我把这句写进工作区了。', 'usage': [{'total_tokens': 12}]}


agent_runtime.run_model = fake_run_model
target = pathlib.Path(workspace_files.workspace_root()) / TARGET
if target.exists():
    target.unlink()

client = TestClient(main.app)
events = []
conversation_id = ''
try:
    with client.stream(
        'POST', '/api/chat/stream',
        json={'message': SENTENCE, 'mode': 'chat', 'provider': 'comfly', 'model': '',
              'mcp_server_ids': ['assetvault'], 'use_tools': True},
        headers={'Authorization': 'Bearer ' + TOKEN},
    ) as response:
        check('流式接口 200', response.status_code == 200, response.status_code)
        for line in response.iter_lines():
            if not line:
                continue
            text = line.decode('utf-8') if isinstance(line, bytes) else line
            if text.startswith('data:'):
                text = text[5:].strip()
            try:
                events.append(json.loads(text))
            except ValueError:
                continue

    kinds = [event.get('type') for event in events]
    edits = [event for event in events if event.get('type') == 'file_edits']
    check('推送了 file_edits 事件', len(edits) == 1, kinds)
    payload = edits[0] if edits else {}
    items = payload.get('items') or []
    check('带 run_id', bool(payload.get('run_id')), payload.get('run_id'))
    check('只列出这一轮的文件', [item['path'] for item in items] == [TARGET], [item['path'] for item in items])
    item = items[0] if items else {}
    check('两次写入合成一条', item.get('steps') == 2, item.get('steps'))
    check('行数按第一次改动前算', item.get('added') == 3 and item.get('removed') == 0,
          '+%s -%s' % (item.get('added'), item.get('removed')))

    done = [event for event in events if event.get('type') == 'done']
    message = (done[-1].get('message') or {}) if done else {}
    saved = message.get('file_edits') or {}
    check('消息里存了 file_edits（历史回放要用）', bool(saved.get('items')), list(saved))
    conversation_id = ((done[-1].get('conversation') or {}).get('id') if done else '') or ''
    check('文件真的写进去了', target.exists() and target.read_text(encoding='utf-8').endswith('第三行\n'))
finally:
    # 清理：文件、这一轮的快照段、测试会话
    if target.exists():
        target.unlink()
    if conversation_id:
        pathlib.Path(main.conversation_path(OWNER, conversation_id)).unlink(missing_ok=True)
    from core import checkpoints

    run_id = ((events and [e for e in events if e.get('type') == 'file_edits']) or [{}])[0].get('run_id', '')
    if run_id:
        for run in checkpoints._owner_runs(OWNER):
            if run.get('run_id') == run_id:
                shutil.rmtree(run['dir'], ignore_errors=True)

print('\n' + ('全部通过' if not problems else '失败：' + '、'.join(problems)))
raise SystemExit(0 if not problems else 1)
