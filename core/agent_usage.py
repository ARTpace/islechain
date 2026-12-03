"""Account-scoped usage reported by Agent models and generation providers."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import logging
from pathlib import Path
from threading import Lock
from uuid import uuid4

from core.json_store import atomic_write_json


_LOGGER = logging.getLogger(__name__)
_MAX_ENTRIES = 5000
_LOCK = Lock()


def _path(root, owner):
    return Path(root) / 'agent-usage' / (sha256(owner.encode()).hexdigest() + '.json')


def _read(path):
    try:
        with path.open(encoding='utf-8') as source:
            return json.load(source)
    except FileNotFoundError:
        return []


def _tokens(value):
    if type(value) is int and 0 <= value <= 100_000_000_000:
        return value
    return None


def _token_counts(usage):
    usage = usage if isinstance(usage, dict) else {}
    inputs = _tokens(usage.get('prompt_tokens', usage.get('input_tokens')))
    outputs = _tokens(usage.get('completion_tokens', usage.get('output_tokens')))
    total = _tokens(usage.get('total_tokens'))
    if total is None and inputs is not None and outputs is not None:
        total = inputs + outputs
    return inputs, outputs, total


def _cached_input_tokens(usage):
    if not isinstance(usage, dict):
        return None
    details = usage.get('prompt_tokens_details') or usage.get('input_tokens_details')
    if isinstance(details, dict):
        cached = _tokens(details.get('cached_tokens'))
        if cached is not None:
            return cached
    return _tokens(usage.get('cache_read_input_tokens'))


def _amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if amount.is_finite() and 0 <= amount <= 1_000_000_000:
        return amount.quantize(Decimal('0.000000001'))
    return None


def _cost(usage, provider):
    if not isinstance(usage, dict):
        return None, ''
    currency = usage.get('currency')
    if isinstance(currency, str) and currency.isascii() and currency.isalpha() and len(currency) == 3:
        currency = currency.upper()
    elif currency is None and provider.casefold() == 'openrouter':
        currency = 'USD'
    else:
        return None, ''
    return _amount(usage.get('cost')), currency


@dataclass
class UsageBudget:
    limit: int | None = None
    cost_limit: Decimal | None = None
    currency: str = ''
    consumed: int = 0
    incomplete: bool = False
    cost_consumed: Decimal = Decimal(0)
    cost_incomplete: bool = False

    def observe(self, usage, provider=''):
        if self.limit is not None:
            total = _token_counts(usage)[2]
            if total is None:
                self.incomplete = True
            else:
                self.consumed += total
        if self.cost_limit is not None:
            amount, currency = _cost(usage, provider)
            if amount is None or currency != self.currency:
                self.cost_incomplete = True
            else:
                self.cost_consumed += amount

    def stop_reason(self):
        if self.limit is not None and self.consumed >= self.limit:
            return f'本次运行已使用 {self.consumed} Token，达到 {self.limit} Token 限额'
        if self.cost_limit is not None and self.cost_consumed >= self.cost_limit:
            return f'本次运行已使用 {self.cost_consumed:f} {self.currency}，达到 {self.cost_limit:f} {self.currency} 限额'
        if self.incomplete:
            return '模型未返回完整 Token 用量，无法核实剩余预算'
        if self.cost_incomplete:
            return f'模型未返回可核对的 {self.currency} 费用，无法核实剩余预算'
        return ''


@dataclass(frozen=True)
class UsageContext:
    root: str
    owner: str
    source: str
    session: str = ''
    persona: str = ''
    provider: str = ''
    budget: UsageBudget | None = None

    async def record_async(self, model, usage, *, tool='chat_completion', request_id=''):
        if self.budget is not None:
            self.budget.observe(usage, self.provider)
        await asyncio.to_thread(self.record, model, usage, tool=tool, request_id=request_id)

    async def fill_missing_async(self, model, usage, *, tool, request_id):
        await asyncio.to_thread(self.record, model, usage, tool=tool, request_id=request_id, fill_missing=True)

    def record(self, model, usage, *, tool='chat_completion', request_id='', fill_missing=False):
        if not self.root or not self.owner:
            return
        inputs, outputs, total = _token_counts(usage)
        amount, currency = _cost(usage, self.provider)
        item = {'id': request_id or uuid4().hex, 'at': datetime.now(timezone.utc).isoformat(),
                'source': self.source[:100], 'session': self.session[:160], 'persona': self.persona[:160],
                'provider': self.provider[:100], 'model': (model or '')[:160], 'tool': tool[:100],
                'input_tokens': inputs, 'output_tokens': outputs, 'total_tokens': total,
                'cost': str(amount) if amount is not None else None,
                'currency': currency if amount is not None else None}
        cached = _cached_input_tokens(usage)
        if cached is not None:
            item['cached_input_tokens'] = cached
        path = _path(self.root, self.owner)
        try:
            # ponytail: same bounded atomic JSON design as HanaAgent for the local single-process server.
            with _LOCK:
                entries = _read(path)
                previous = next((entry for entry in entries if entry['id'] == request_id), None) if request_id else None
                if previous is None:
                    entries.append(item)
                else:
                    scope = ('source', 'session', 'persona', 'provider', 'model', 'tool')
                    if not fill_missing or any(previous[key] != item[key] for key in scope):
                        return
                    updated = {key: item[key] for key in ('input_tokens', 'output_tokens', 'total_tokens', 'cost', 'currency')
                               if previous[key] is None and item[key] is not None}
                    if not updated:
                        return
                    previous.update(updated)
                atomic_write_json(path, entries[-_MAX_ENTRIES:], indent=None, allow_nan=False)
        except (OSError, ValueError):
            _LOGGER.warning('Agent usage ledger write failed')


def _day_of(value):
    try:
        moment = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
    except ValueError:
        return ''
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        return moment.astimezone().strftime('%Y-%m-%d')
    except (OSError, OverflowError, ValueError):
        return ''


def _empty_bucket():
    return {'requests': 0, 'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0, 'cost': {}}


def _add(bucket, item):
    bucket['requests'] += 1
    for key in ('input_tokens', 'output_tokens', 'total_tokens'):
        bucket[key] += item[key] or 0
    if item.get('cost') is not None and item.get('currency'):
        currency = item['currency']
        bucket['cost'][currency] = bucket['cost'].get(currency, Decimal(0)) + Decimal(item['cost'])


def _finish(bucket):
    return {'requests': bucket['requests'],
            'input_tokens': bucket['input_tokens'],
            'output_tokens': bucket['output_tokens'],
            'total_tokens': bucket['total_tokens'],
            'cost_by_currency': {currency: str(amount.quantize(Decimal('0.000000001')))
                                 for currency, amount in bucket['cost'].items()}}


def usage_summary(root, owner, *, session='', persona='', tool='', limit=50, days=14):
    entries = _read(_path(root, owner))
    matched = [item for item in entries if (not session or item['session'] == session)
               and (not persona or item['persona'] == persona) and (not tool or item['tool'] == tool)]
    totals = {'requests': len(matched), 'requests_with_tokens': 0, 'requests_with_cost': 0,
              'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0}
    costs = {}
    for item in matched:
        if any(item[key] is not None for key in ('input_tokens', 'output_tokens', 'total_tokens')):
            totals['requests_with_tokens'] += 1
        for key in ('input_tokens', 'output_tokens', 'total_tokens'):
            totals[key] += item[key] or 0
        if item.get('cached_input_tokens') is not None:
            totals['cached_input_tokens'] = totals.get('cached_input_tokens', 0) + item['cached_input_tokens']
        if item['cost'] is not None:
            currency = item['currency']
            costs[currency] = costs.get(currency, Decimal(0)) + Decimal(item['cost'])
            totals['requests_with_cost'] += 1
    window = max(1, min(90, int(14 if days is None else days)))
    today = datetime.now().astimezone().date()
    by_day = {}
    for offset in range(window - 1, -1, -1):
        by_day[(today - timedelta(days=offset)).isoformat()] = _empty_bucket()
    by_model = {}
    for item in matched:
        day = by_day.get(_day_of(item.get('at')))
        if day is not None:
            _add(day, item)
        key = (item.get('model') or '未标注模型', item.get('provider') or '')
        if key not in by_model:
            by_model[key] = _empty_bucket()
        _add(by_model[key], item)
    models = [{'model': model, 'provider': provider, **_finish(bucket)}
              for (model, provider), bucket in by_model.items()]
    models.sort(key=lambda row: (-row['total_tokens'], -row['requests'], row['model']))
    return {'totals': {**totals, 'cost_by_currency': {currency: str(amount) for currency, amount in costs.items()}},
            'retained_records': len(entries), 'retention_limit': _MAX_ENTRIES,
            'window_days': window,
            'by_day': [{'date': date, **_finish(bucket)} for date, bucket in by_day.items()],
            'by_model': models[:8], 'model_count': len(models),
            'records': list(reversed(matched[-limit:]))}

