import json
from datetime import datetime, timedelta, timezone

from core.agent_usage import _path, usage_summary


def _entry(model, provider, at, prompt=0, completion=0, cost=None, currency=None,
           session='canvas-1', persona='artist', tool='chat_completion', owner='owner'):
    return {
        'id': model + at + str(prompt) + str(completion), 'at': at, 'source': 'canvas',
        'session': session, 'persona': persona, 'provider': provider, 'model': model, 'tool': tool,
        'input_tokens': prompt, 'output_tokens': completion, 'total_tokens': prompt + completion,
        'cost': None if cost is None else str(cost), 'currency': currency,
    }


def _write(root, entries, owner='owner'):
    path = _path(root, owner)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding='utf-8')


def _seed(root):
    now = datetime.now(timezone.utc)
    entries = [
        _entry('gpt-4o-mini', 'openrouter', now.isoformat(), 100, 40, '0.05', 'USD'),
        _entry('gpt-4o-mini', 'openrouter', (now - timedelta(hours=1)).isoformat(), 20, 10, '0.01', 'USD'),
        _entry('deepseek-chat', 'deepseek', now.isoformat(), 300, 200, '0.02', 'CNY',
               session='chat-1', persona='', tool='chat'),
    ]
    _write(root, entries)
    _write(root, [_entry('gpt-4o-mini', 'openrouter', now.isoformat(), 999, 1)], owner='other')


def test_summary_buckets_by_day_and_model(tmp_path):
    _seed(tmp_path)
    summary = usage_summary(tmp_path, 'owner', days=7)

    assert summary['window_days'] == 7
    assert len(summary['by_day']) == 7
    assert summary['by_day'][-1]['date'] == datetime.now().astimezone().strftime('%Y-%m-%d')
    today = summary['by_day'][-1]
    assert today['requests'] == 3
    assert today['input_tokens'] == 420
    assert today['output_tokens'] == 250
    assert today['total_tokens'] == 670
    assert today['cost_by_currency'] == {'USD': '0.060000000', 'CNY': '0.020000000'}
    assert all(row['requests'] == 0 for row in summary['by_day'][:-1])
    assert 'cost' not in today

    models = summary['by_model']
    assert summary['model_count'] == 2
    assert [(row['model'], row['requests']) for row in models] == [('deepseek-chat', 1), ('gpt-4o-mini', 2)]
    assert models[0]['total_tokens'] == 500
    assert models[0]['cost_by_currency'] == {'CNY': '0.020000000'}
    assert models[1]['cost_by_currency'] == {'USD': '0.060000000'}


def test_old_entries_stay_in_totals_but_leave_the_window(tmp_path):
    _seed(tmp_path)
    path = _path(tmp_path, 'owner')
    entries = json.loads(path.read_text(encoding='utf-8'))
    entries[0]['at'] = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    path.write_text(json.dumps(entries), encoding='utf-8')

    summary = usage_summary(tmp_path, 'owner', days=7)
    assert summary['totals']['requests'] == 3
    assert sum(row['requests'] for row in summary['by_day']) == 2

    wide = usage_summary(tmp_path, 'owner', days=90)
    assert sum(row['requests'] for row in wide['by_day']) == 3


def test_window_days_is_clamped_and_broken_records_are_skipped(tmp_path):
    _seed(tmp_path)
    path = _path(tmp_path, 'owner')
    entries = json.loads(path.read_text(encoding='utf-8'))
    entries.append({'at': 'not-a-date', 'model': 'broken', 'cost': None, 'currency': None,
                    'input_tokens': None, 'output_tokens': None, 'total_tokens': None})
    path.write_text(json.dumps(entries), encoding='utf-8')

    assert usage_summary(tmp_path, 'owner', days=0)['window_days'] == 1
    assert usage_summary(tmp_path, 'owner', days=500)['window_days'] == 90
    summary = usage_summary(tmp_path, 'owner', days=3)
    assert summary['totals']['requests'] == 4
    assert summary['by_model'][-1]['model'] == 'broken'
    assert summary['by_model'][-1]['total_tokens'] == 0
