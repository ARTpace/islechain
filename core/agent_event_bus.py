"""Process-local notifications for Agent, scheduler and UI consumers."""

import asyncio
from collections import deque
from contextlib import contextmanager
import json
from threading import Lock


class EventSubscription:
    def __init__(self, owner, include_shared, topic):
        self.owner = owner
        self.include_shared = include_shared
        self.topic = topic
        self._loop = asyncio.get_running_loop()
        self._ready = asyncio.Event()
        self._pending = deque(maxlen=128)
        self._overflow = False
        self._lock = Lock()

    def offer(self, event):
        with self._lock:
            if not self._pending:
                try:
                    self._loop.call_soon_threadsafe(self._ready.set)
                except RuntimeError:
                    return
            self._overflow |= len(self._pending) == self._pending.maxlen
            self._pending.append(event)

    async def get(self):
        while True:
            with self._lock:
                if self._overflow:
                    self._overflow = False
                    return {'type': 'resync_required'}
                if self._pending:
                    return self._pending.popleft().copy()
                self._ready.clear()
            await self._ready.wait()


class AgentEventBus:
    """Scoped pub/sub using the metadata needed to refresh a resource."""

    def __init__(self):
        self._subscriptions = set()
        self._lock = Lock()

    @contextmanager
    def subscribe(self, owner, *, include_shared=False, topic=None):
        if not owner:
            raise ValueError('事件订阅需要账号')
        subscription = EventSubscription(owner, include_shared, topic)
        with self._lock:
            self._subscriptions.add(subscription)
        try:
            yield subscription
        finally:
            with self._lock:
                self._subscriptions.discard(subscription)

    def publish(self, source, event_type, subject_id, *, owner, cursor=None):
        event = {'source': source, 'type': event_type, 'subject_id': subject_id}
        if cursor is not None:
            event['cursor'] = cursor
        with self._lock:
            for subscription in self._subscriptions:
                if subscription.topic is not None and subscription.topic != (source, subject_id):
                    continue
                if owner == subscription.owner or (owner is None and subscription.include_shared):
                    subscription.offer(event)


async def stream_events(event_bus, owner, *, include_shared=False, topic=None, is_current=None):
    with event_bus.subscribe(owner, include_shared=include_shared, topic=topic) as subscription:
        yield ': ready\n\n'
        while True:
            try:
                event = await asyncio.wait_for(subscription.get(), timeout=15)
            except asyncio.TimeoutError:
                event = None
            if is_current is not None and not await asyncio.to_thread(is_current):
                return
            if event is None:
                yield ': keep-alive\n\n'
            else:
                yield f'data: {json.dumps(event, ensure_ascii=False)}\n\n'
