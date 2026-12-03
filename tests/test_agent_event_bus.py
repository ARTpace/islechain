import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.agent_event_bus import AgentEventBus
from core.agent_runs import RunManager
from core.agent_schedule import tick
from core.agent_store import AgentStore
from routers import mcp_tools, agent_runs  # Preserve the application router exports before submodule imports.


class AgentEventBusTests(unittest.IsolatedAsyncioTestCase):
    async def test_plugin_stream_limits_events_and_closes_on_disable(self):
        from core import node_catalog
        from routers.mcp_tools import stream_node_plugin_events, _publish_plugin_event

        with TemporaryDirectory() as root:
            definition = {'typeId': 'example', 'version': '1.0.0', 'title': 'Fixture',
                          'fields': [{'id': 'text', 'label': 'Text', 'component': 'textarea'}],
                          'execution': {'kind': 'host.text', 'textField': 'text'}}
            bus = AgentEventBus()
            fake_main = SimpleNamespace(account_dirname=lambda username: username,
                                        AGENT_RUN_STORE=SimpleNamespace(event_bus=bus))
            with (patch('core.node_catalog.catalog_path', return_value=Path(root) / 'catalog.json'),
                  patch.dict(sys.modules, {'main': fake_main})):
                installed = node_catalog.install(definition)
                revision = node_catalog.digest(installed)
                stream = (await stream_node_plugin_events('example', '1.0.0', revision, 'alice')).body_iterator
                async def close_stream():
                    await stream.aclose()

                self.addAsyncCleanup(close_stream)
                self.assertEqual(await anext(stream), ': ready\n\n')
                for _ in range(129):
                    bus.publish('plugin', 'hidden', 'different', owner='alice')
                    bus.publish('plugin', 'hidden', revision, owner='bob')
                    bus.publish('run', 'hidden', revision, owner='alice')
                _publish_plugin_event('alice', installed, 'plugin_route_completed')
                data = json.loads((await asyncio.wait_for(anext(stream), 1))[6:])
                self.assertEqual(data, {'source': 'plugin', 'type': 'plugin_route_completed', 'subject_id': revision})
                node_catalog.set_enabled('example', '1.0.0', False, node_catalog.public_catalog()['revision'])
                _publish_plugin_event('alice', installed, 'plugin_route_completed')
                with self.assertRaises(StopAsyncIteration):
                    await asyncio.wait_for(anext(stream), 1)

    async def test_plugin_install_emits_owner_scoped_metadata(self):
        from routers.mcp_tools import update_node_catalog

        bus = AgentEventBus()
        definition = {'typeId': 'example', 'version': '1.0.0'}
        fake_main = SimpleNamespace(account_dirname=lambda username: username,
                                    AGENT_RUN_STORE=SimpleNamespace(event_bus=bus))
        with (patch.dict(sys.modules, {'main': fake_main}),
              patch('core.node_catalog.install', return_value=definition),
              patch('core.node_catalog.public_catalog', return_value={'installed': 1}),
              bus.subscribe('alice') as subscription):
            result = await update_node_catalog({'action': 'install', 'definition': definition}, owner='alice')
            event = await asyncio.wait_for(subscription.get(), 1)
        self.assertEqual(result, {'installed': 1})
        self.assertEqual(event['type'], 'plugin_installed')
        self.assertEqual(event['source'], 'plugin')
        self.assertEqual(len(event['subject_id']), 64)

    async def test_stream_requires_local_access_and_login(self):
        from routers.agent_runs import router

        app = FastAPI()
        from routers.mcp_tools import router as plugin_router
        app.include_router(router)
        app.include_router(plugin_router)
        endpoints = ['/api/agent/runs/events/stream',
                     '/api/mcp/node-plugin/example/1.0.0/events?definition_hash=' + '0' * 64]
        fake_main = SimpleNamespace(get_username_by_token=lambda token: None)
        with patch.dict(sys.modules, {'main': fake_main}):
            for host, expected_status in [('127.0.0.1', 401), ('192.0.2.1', 403)]:
                transport = ASGITransport(app=app, client=(host, 12345))
                async with AsyncClient(transport=transport, base_url='http://localhost') as client:
                    for endpoint in endpoints:
                        self.assertEqual((await client.get(endpoint)).status_code, expected_status)

    async def test_stream_relays_committed_run_and_schedule_metadata(self):
        from routers.agent_runs import stream_agent_events

        with TemporaryDirectory() as root:
            store = AgentStore(root)
            manager = RunManager(store)
            self.addAsyncCleanup(manager.shutdown)
            schedule = Path(root, 'ability-library', 'schedules', 'schedule-id.json')
            schedule.parent.mkdir(parents=True)
            schedule.write_text(json.dumps({
                'enabled': True, 'status': 'pending', 'next_run': 100, 'interval_minutes': 0,
            }), encoding='utf-8')

            async def executor(session):
                await session.emit({'type': 'progress', 'text': 'private prompt'})
                return {'answer': 'private answer'}

            with (
                patch('routers.agent_runs._manager', return_value=manager),
                patch.dict(sys.modules, {'main': SimpleNamespace(account_dirname=lambda username: username)}),
            ):
                stream = (await stream_agent_events('allowed')).body_iterator
            async def close_stream():
                await stream.aclose()

            self.addAsyncCleanup(close_stream)
            self.assertEqual(await anext(stream), ': ready\n\n')
            other = manager.submit('other', 'chat', executor, run_id='secret-run')
            await manager.wait('other', other.run_id, timeout=1)
            run = manager.submit('allowed', 'chat', executor, run_id='visible-run')
            await manager.wait('allowed', run.run_id, timeout=1)
            await tick(root, AsyncMock(return_value='private schedule output'), 'boot', now=100,
                       event_bus=store.event_bus)

            events = [json.loads((await asyncio.wait_for(anext(stream), 1))[6:]) for _ in range(5)]
            self.assertEqual(events, [
                {'source': 'run', 'type': 'run_updated', 'subject_id': 'visible-run', 'cursor': cursor}
                for cursor in range(1, 4)
            ] + [
                {'source': 'schedule', 'type': event_type, 'subject_id': 'schedule-id'}
                for event_type in ('schedule_running', 'schedule_done')
            ])
            self.assertEqual([entry['type'] for entry in manager.events('allowed', run.run_id)],
                             ['run_started', 'progress', 'run_finished'])

    async def test_filtered_subscription_resyncs_after_overflow_and_unsubscribes(self):
        bus = AgentEventBus()
        with bus.subscribe('owner') as subscription:
            bus.publish('schedule', 'schedule_running', 'shared', owner=None)
            bus.publish('run', 'run_updated', 'private', owner='other')
            for cursor in range(129):
                await asyncio.to_thread(bus.publish, 'run', 'run_updated', 'visible', owner='owner', cursor=cursor)
            self.assertEqual(await subscription.get(), {'type': 'resync_required'})
            self.assertEqual((await subscription.get())['cursor'], 1)
            for _ in range(127):
                self.assertEqual((await subscription.get())['subject_id'], 'visible')
        bus.publish('run', 'run_updated', 'visible', owner='owner')
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(subscription.get(), timeout=0.01)
