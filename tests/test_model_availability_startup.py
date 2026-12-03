import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core import model_availability as availability


class AvailabilityStartupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        availability._cache.update(data=None, ts=0)
        availability._running.clear()

    async def test_cold_snapshot_does_not_wait_for_probes_and_refresh_shares_task(self):
        release = asyncio.Event()
        result = {"entries": {"provider:test": {"available": True}}, "ttl": 60}

        async def compute(ctx):
            await release.wait()
            availability._cache.update(data=result, ts=availability.time.time())
            return result

        with patch.object(availability, "_compute", side_effect=compute) as probe, patch.object(availability, "load_overrides", return_value=set()):
            first = await asyncio.wait_for(availability.get_snapshot(None), .5)
            self.assertTrue(first["pending"])
            self.assertEqual(first["entries"], {})
            second = await availability.get_snapshot(None)
            self.assertTrue(second["pending"])
            forced = asyncio.create_task(availability.get_snapshot(None, force=True))
            await asyncio.sleep(0)
            self.assertFalse(forced.done())
            release.set()
            self.assertEqual(await forced, result)
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(await availability.get_snapshot(None), result)

    async def test_provider_reads_leave_event_loop_and_cloud_local_run_concurrently(self):
        cloud_started, local_started = asyncio.Event(), asyncio.Event()

        def read_providers():
            self.assertNotEqual(threading.current_thread(), threading.main_thread())
            return [{"id": "test"}]

        async def cloud(ctx, providers):
            cloud_started.set()
            await asyncio.wait_for(local_started.wait(), .5)
            return {"provider:test": {"available": True}}

        async def local(ctx):
            local_started.set()
            await asyncio.wait_for(cloud_started.wait(), .5)
            return {}

        ctx = SimpleNamespace(load_api_providers=read_providers, public_provider=lambda item: item)
        with patch.object(availability.cloud, "probe_providers", side_effect=cloud), patch.object(availability.local, "probe_workflows", side_effect=local), patch.object(availability, "load_overrides", return_value=set()):
            result = await availability._compute(ctx)
            self.assertTrue(result["entries"]["provider:test"]["available"])


if __name__ == "__main__":
    unittest.main()
