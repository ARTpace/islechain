"""网关守护回归：假死要能自愈，慢但不死的不许被误杀。

背景：原先 _guard_tick 只要端口还在监听就直接放过，
网关卡在「进程在、HTTP 不通」时永远等不到重启，表现就是 WebGate 自己掉线。
"""
import asyncio
import time
import unittest
from contextlib import asynccontextmanager

import routers.webai2api as gate


class _FakeProcess:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.alive = False


class WebgateGuardTests(unittest.TestCase):
    def setUp(self):
        self.saved = {name: getattr(gate, name) for name in
                      ('_GUARD', '_PROCESS', '_probe', '_probe_deep', '_port_pid', '_kill_port', '_config', '_lock', '_start_unlocked')}
        gate._GUARD = {"enabled": True, "fails": 0, "hung": 0, "last_start": 0.0, "starting": False}
        gate._PROCESS = None
        gate._config = lambda: {"port": 3005, "base": "http://127.0.0.1:3005", "token": "t"}
        gate._port_pid = lambda port: 4242
        gate._probe = lambda: asyncio.sleep(0, result=(False, {"error": "timeout"}))
        gate._probe_deep = lambda: asyncio.sleep(0, result=False)
        self.killed = []
        self.started = []
        gate._kill_port = lambda port: (self.killed.append(port) or [4242])

        @asynccontextmanager
        async def _lock():
            yield

        gate._lock = _lock

        async def _start():
            self.started.append(time.time())
            return {"status": "started"}

        gate._start_unlocked = _start

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(gate, name, value)

    def _tick(self, times=1):
        async def run():
            for _ in range(times):
                await gate._guard_tick()
        asyncio.run(run())

    def test_port_listening_but_hung_gets_restarted(self):
        self._tick(11)
        self.assertEqual(self.killed, [], '还没到确认窗口，不能动手')
        self.assertEqual(gate._GUARD['hung'], 11)
        self._tick()
        self.assertEqual(self.killed, [3005])
        self.assertEqual(len(self.started), 1)
        self.assertEqual(gate._GUARD['hung'], 0)

    def test_slow_but_alive_gateway_is_spared(self):
        gate._probe_deep = lambda: asyncio.sleep(0, result=True)
        self._tick(12)
        self.assertEqual(self.killed, [], '慢速深探能通，说明只是忙，不能杀')
        self.assertEqual(gate._GUARD['hung'], 0)
        self.assertEqual(self.started, [])

    def test_healthy_gateway_resets_counters(self):
        self._tick(3)
        gate._probe = lambda: asyncio.sleep(0, result=(True, {"status": "normal"}))
        self._tick()
        self.assertEqual(gate._GUARD['hung'], 0)
        self.assertEqual(gate._GUARD['fails'], 0)
        self.assertEqual(self.killed, [])

    def test_no_listener_starts_once_and_avoids_stacking_supervisors(self):
        gate._port_pid = lambda port: None
        gate._PROCESS = _FakeProcess()
        gate._GUARD['last_start'] = time.time()
        self._tick(4)
        self.assertEqual(self.started, [], 'Supervisor 还活着时不该再叠一个')

    def test_no_listener_without_supervisor_starts(self):
        gate._port_pid = lambda port: None
        gate._PROCESS = None
        self._tick(2)
        self.assertEqual(len(self.started), 1)


if __name__ == '__main__':
    unittest.main()
