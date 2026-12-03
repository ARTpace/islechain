"""Capability catalog + cutout job lifecycle: permission, isolation, approval, retry."""
import asyncio
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import agent_jobs, capability_catalog, cutout_onnx, cutout_remote, cutout_service
from core.agent_contracts import PolicyContext, RiskLevel

PNG = (b'\x89PNG\r\n\x1a\n' + b'\x00' * 32)


def image_bytes() -> bytes:
    """4×4 RGBA: transparent border, opaque red subject — enough to check compositing."""
    import io

    from PIL import Image
    image = Image.new('RGBA', (4, 4), (0, 0, 0, 0))
    for x in (1, 2):
        for y in (1, 2):
            image.putpixel((x, y), (255, 0, 0, 255))
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def context(**overrides) -> PolicyContext:
    values = {"owner": "owner-1", "entry": "test"}
    values.update(overrides)
    return PolicyContext(**values)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        capability_catalog.reload_capabilities()

    def test_lists_cutout_by_keyword(self):
        result = capability_catalog.list_capabilities('去背景', policy=context())
        names = [item['name'] for item in result['capabilities']]
        self.assertIn('image_cutout', names)
        entry = next(item for item in result['capabilities'] if item['name'] == 'image_cutout')
        self.assertTrue(entry['needs_image'])
        self.assertLessEqual(len(entry['one_liner']), 25)

    def test_allowlist_hides_and_denies(self):
        policy = context(allowed_tools=frozenset({'workspace_write_report'}))
        self.assertNotIn('image_cutout',
                         [item['name'] for item in capability_catalog.list_capabilities('', policy=policy)['capabilities']])
        with self.assertRaises(capability_catalog.UnknownCapability):
            capability_catalog.get_capability('image_cutout', policy)

    def test_schema_is_fetched_not_resident(self):
        detail = capability_catalog.get_capability('image_cutout', context())
        self.assertEqual(detail['parameters']['required'], ['ref'])
        self.assertIn('不接受 http 链接', detail['parameters']['properties']['ref']['description'])

    def test_dangerous_capability_refused(self):
        manifest = capability_catalog._registry()['image_cutout']
        patched = {**manifest, 'risk': RiskLevel.DANGEROUS}
        from core.agent_contracts import SideEffect
        patched['side_effect'] = SideEffect.IRREVERSIBLE
        with patch.dict(capability_catalog._registry(), {'image_cutout': patched}):
            with self.assertRaises(capability_catalog.CapabilityDenied):
                asyncio.run(capability_catalog.call_capability('image_cutout', {}, context()))


class CutoutJobTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patches = [
            patch.object(agent_jobs, 'account_name', lambda owner: str(owner)),
            patch('core.user_paths.user_data_dir', return_value=self.tmp.name),
            patch('core.media_paths.user_data_dir', return_value=self.tmp.name),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.source = Path(self.tmp.name) / 'output' / 'owner-1' / 'a.png'
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(PNG)

    def _execute(self, owner='owner-1', params=None, retry=False, runner=None):
        return cutout_service.execute('output:a.png', params or {}, owner, retry=retry, runner=runner)

    def test_runner_writes_artifact_and_caches_done(self):
        result = self._execute(runner=lambda data, params: (PNG, 'onnx', 'fake'))
        self.assertEqual(result['status'], 'done')
        url = result['artifacts'][0]['url']
        self.assertTrue(url.startswith('/output/owner-1/image/cutout/'))
        self.assertTrue(agent_jobs.artifact_path('owner-1', url).is_file())
        again = self._execute(runner=lambda *a: (_ for _ in ()).throw(AssertionError('不应重跑')))
        self.assertEqual(again['status'], 'done')

    def test_job_is_isolated_per_owner(self):
        result = self._execute(runner=lambda data, params: (PNG, 'onnx', 'fake'))
        with self.assertRaises(cutout_service.CutoutError):
            cutout_service.status(result['id'], 'owner-2')
        self.assertIsNone(agent_jobs.artifact_path('owner-2', result['artifacts'][0]['url']))

    def test_cloud_requires_grant_before_upload(self):
        settings = {'order': ['onnx', 'remote'], 'remote': {'provider': 'removebg', 'api_key': 'k'}}
        with patch('core.cutout_service._order', return_value=['onnx', 'remote']), \
                patch('core.cutout_engine.settings', return_value=settings), \
                patch('core.cutout_onnx.run', side_effect=cutout_onnx.ModelMissing('未下载')), \
                patch('core.cutout_remote.resolve', return_value={'provider': 'removebg', 'label': 'remove.bg'}), \
                patch('core.cutout_remote.run', side_effect=AssertionError('未授权不得上传')) as upload:
            with self.assertRaises(cutout_service.ApprovalRequired):
                self._execute()
            self.assertFalse(upload.called)

    def test_grant_allows_one_upload(self):
        settings = {'order': ['onnx', 'remote'], 'remote': {'provider': 'removebg', 'api_key': 'k'}}
        with patch('core.cutout_service._order', return_value=['onnx', 'remote']), \
                patch('core.cutout_engine.settings', return_value=settings), \
                patch('core.cutout_onnx.run', side_effect=cutout_onnx.ModelMissing('未下载')), \
                patch('core.cutout_remote.resolve', return_value={'provider': 'removebg', 'label': 'remove.bg'}), \
                patch('core.cutout_remote.run', return_value=(PNG, 'remove.bg')) as upload:
            with self.assertRaises(cutout_service.ApprovalRequired):
                self._execute()
            pending = cutout_service.submit('output:a.png', {}, 'owner-1')
            self.assertEqual(pending['status'], 'needs_approval')
            cutout_service.request_grant(pending['id'], 'owner-1')
            done = self._execute(retry=True)
            self.assertEqual(done['status'], 'done')
            self.assertEqual(upload.call_count, 1)

    def test_retry_creates_new_attempt(self):
        params = {}
        first = cutout_service.submit('output:a.png', params, 'owner-1')
        cutout_service._finish('owner-1', first['id'], first['attempt'], PNG, 'onnx', 'fake')
        second = cutout_service.submit('output:a.png', params, 'owner-1', retry=True)
        self.assertEqual(first['id'], second['id'])
        self.assertNotEqual(first['attempt'], second['attempt'])

    def test_ref_rejects_links_and_other_accounts(self):
        with self.assertRaises(cutout_service.RefError):
            cutout_service.resolve_ref('https://example.com/a.png', 'owner-1')
        with self.assertRaises(cutout_service.RefError):
            cutout_service.resolve_ref('output:../owner-2/a.png', 'owner-1')
        with self.assertRaises(cutout_service.RefError):
            cutout_service.resolve_ref('attach:abc', 'owner-1')

    def test_job_status_hides_unknown_owner(self):
        result = self._execute(runner=lambda data, params: (PNG, 'onnx', 'fake'))
        view = capability_catalog.job_status(result['id'], 'owner-1')
        self.assertEqual(view['status'], 'done')
        with self.assertRaises(capability_catalog.CapabilityError):
            capability_catalog.job_status(result['id'], 'owner-2')

    def test_background_fill_composites_the_cutout(self):
        from PIL import Image
        transparent = image_bytes()

        def runner(_data, _params):
            return transparent, 'onnx', 'fake'

        done = self._execute(params={'background': 'white'}, runner=runner)
        path = agent_jobs.artifact_path('owner-1', done['artifacts'][0]['url'])
        with Image.open(path) as image:
            self.assertEqual(image.mode, 'RGB')
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
            self.assertEqual(image.getpixel((1, 1)), (255, 0, 0))  # 主体保留

        tinted = self._execute(params={'background': '#123456'}, runner=runner)
        tinted_path = agent_jobs.artifact_path('owner-1', tinted['artifacts'][0]['url'])
        with Image.open(tinted_path) as image:
            self.assertEqual(image.getpixel((0, 0)), (18, 52, 86))

        with self.assertRaises(cutout_service.CutoutError):
            self._execute(params={'background': 'chartreuse-ish??'}, runner=runner)

    def test_background_changes_the_job_identity(self):
        """Same image, different background → a separate job, not the cached transparent one."""
        runner = lambda data, params: (image_bytes(), 'onnx', 'fake')  # noqa: E731
        clear = self._execute(runner=runner)
        white = self._execute(params={'background': 'white'}, runner=runner)
        self.assertNotEqual(clear['id'], white['id'])

    def test_resume_keeps_the_granted_job(self):
        """The approval page resumes by job id; the id must not change, or the grant is orphaned."""
        settings = {'order': ['onnx', 'remote'], 'remote': {'provider': 'removebg', 'api_key': 'k'}}
        with patch('core.cutout_engine.settings', return_value=settings), \
                patch('core.cutout_onnx.run', side_effect=cutout_onnx.ModelMissing('未下载')), \
                patch('core.cutout_remote.resolve', return_value={'provider': 'removebg', 'label': 'remove.bg'}):
            with self.assertRaises(cutout_service.ApprovalRequired):
                self._execute()
            pending = cutout_service.submit('output:a.png', {}, 'owner-1')
            cutout_service.request_grant(pending['id'], 'owner-1')
            # The HTTP endpoint passes no runner; a fake one stands in for the cloud call here.
            done = cutout_service.resume(pending['id'], 'owner-1',
                                        runner=lambda data, params: (PNG, 'remote', 'remove.bg'))
        self.assertEqual(done['id'], pending['id'])
        self.assertEqual(done['status'], 'done')
        self.assertEqual(done['backend'], 'remote')

    def test_resume_without_grant_still_refuses(self):
        with patch('core.cutout_engine.settings', return_value={'order': ['remote'], 'remote': {'provider': 'removebg', 'api_key': 'k'}}), \
                patch('core.cutout_remote.resolve', return_value={'provider': 'removebg', 'label': 'remove.bg'}), \
                patch('core.cutout_remote.run') as upload:
            with self.assertRaises(cutout_service.ApprovalRequired):
                self._execute()
            pending = cutout_service.submit('output:a.png', {}, 'owner-1')
            with self.assertRaises(cutout_service.ApprovalRequired):
                cutout_service.resume(pending['id'], 'owner-1')
            upload.assert_not_called()


class GrantRouteTest(unittest.TestCase):
    """The HTTP side of the grant: authenticated owner, explicit click, job view."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for item in (patch.object(agent_jobs, 'account_name', lambda owner: str(owner)),
                     patch('core.user_paths.user_data_dir', return_value=self.tmp.name),
            patch('core.media_paths.user_data_dir', return_value=self.tmp.name)):
            item.start()
            self.addCleanup(item.stop)
        self.source = Path(self.tmp.name) / 'output' / 'owner-1' / 'a.png'
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(PNG)

    def _client(self, owner='owner-1'):
        import sys
        import types
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from core import image_cutout
        fake_main = types.SimpleNamespace(
            account_dirname=lambda: owner,
            ensure_same_origin_request=lambda request: None,
        )
        app = FastAPI()
        app.include_router(image_cutout.router)
        return TestClient(app), patch.dict(sys.modules, {'main': fake_main})

    def _pending_job(self):
        with patch('core.cutout_engine.settings', return_value={'order': ['remote'], 'remote': {'provider': 'removebg', 'api_key': 'k'}}), \
                patch('core.cutout_remote.resolve', return_value={'provider': 'removebg', 'label': 'remove.bg'}):
            with self.assertRaises(cutout_service.ApprovalRequired):
                cutout_service.execute('output:a.png', {}, 'owner-1')
        return cutout_service.submit('output:a.png', {}, 'owner-1')

    def test_grant_issues_a_bound_one_shot_ticket(self):
        pending = self._pending_job()
        client, patched = self._client()
        with patched, patch.object(cutout_service, 'resume', return_value={**pending, 'status': 'done'}) as resume:
            response = client.post('/api/image-cutout/grant', json={'job_id': pending['id'], 'granted': True})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'processing')
        self.assertTrue(cutout_service.grant_path('owner-1', pending['id']).is_file())
        resume.assert_called_once()

    def test_denied_grant_cancels_without_upload(self):
        pending = self._pending_job()
        client, patched = self._client()
        with patched, patch.object(cutout_service, 'resume') as resume, patch('core.cutout_remote.run') as upload:
            response = client.post('/api/image-cutout/grant', json={'job_id': pending['id'], 'granted': False})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'cancelled')
        resume.assert_not_called()
        upload.assert_not_called()
        self.assertFalse(cutout_service.grant_path('owner-1', pending['id']).is_file())

    def test_job_view_is_owner_scoped_and_clean(self):
        pending = self._pending_job()
        client, patched = self._client()
        with patched:
            ok = client.get('/api/image-cutout/job/' + pending['id'])
        stranger, stranger_patch = self._client(owner='owner-2')
        with stranger_patch:
            missed = stranger.get('/api/image-cutout/job/' + pending['id'])
        self.assertEqual(ok.status_code, 200, ok.text)
        body = ok.json()
        self.assertEqual(body['status'], 'needs_approval')
        self.assertEqual(body['source_url'], '/output/owner-1/a.png')
        for leaked in ('owner', 'source_digest', 'params_digest', 'ref'):
            self.assertNotIn(leaked, body)
        self.assertEqual(missed.status_code, 404)

    def test_cancel_route_marks_the_job(self):
        pending = self._pending_job()
        client, patched = self._client()
        with patched:
            response = client.post('/api/image-cutout/job/%s/cancel' % pending['id'])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'cancelled')

    def test_finished_job_is_readable_from_a_new_session(self):
        """Closing the tab must not lose the job: a fresh client finds it by id."""
        result = cutout_service.execute('output:a.png', {}, 'owner-1',
                                        runner=lambda data, params: (PNG, 'onnx', 'fake'))
        client, patched = self._client()
        with patched:
            again = client.get('/api/image-cutout/job/' + result['id'])
        self.assertEqual(again.status_code, 200, again.text)
        body = again.json()
        self.assertEqual(body['status'], 'done')
        self.assertTrue(body['artifacts'][0]['url'].startswith('/output/owner-1/image/cutout/'))


class PageFallbackTest(unittest.TestCase):
    """The old upload route must go through the service, not its own degrade chain."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for item in (patch.object(agent_jobs, 'account_name', lambda owner: str(owner)),
                     patch('core.user_paths.user_data_dir', return_value=self.tmp.name),
            patch('core.media_paths.user_data_dir', return_value=self.tmp.name)):
            item.start()
            self.addCleanup(item.stop)
        self.source = Path(self.tmp.name) / 'output' / 'owner-1' / 'a.png'
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(PNG)

    def _payload(self):
        from core import image_cutout
        return image_cutout.CutoutRequest(url='/output/owner-1/a.png')

    def _main(self):
        import types
        root = Path(self.tmp.name)
        return types.SimpleNamespace(
            OUTPUT_DIR=str(root / 'output'), ASSETS_DIR=str(root / 'assets'), INPUT_DIR=str(root / 'input'),
            COMFYUI_ADDRESS='', account_data_dir=lambda: str(root / 'account'),
            account_dirname=lambda: 'owner-1', ensure_same_origin_request=lambda request: None,
            assert_account_media=lambda relative: None,
            output_file_from_url=lambda url: str(root / 'output' / url[len('/output/'):])
            if (root / 'output' / url[len('/output/'):]).is_file() else None,
            atomic_write_json=lambda path, data, **kwargs: Path(path).write_text(
                json.dumps(data, ensure_ascii=False), encoding='utf-8'))

    def _run(self, run_result):
        import sys
        import types as _types
        from core import image_cutout
        fake_main = self._main()
        ready = {'id': 'job-1', 'attempt': 'att-1', 'status': 'submitting'}
        with patch.dict(sys.modules, {'main': fake_main}), \
                patch.object(cutout_service, 'submit_data', return_value=ready), \
                patch.object(cutout_service, 'run', **run_result):
            return asyncio.run(image_cutout.start_cutout(self._payload(), None))

    def test_success_shape_kept_for_the_page(self):
        done = {'id': 'job-1', 'status': 'done', 'backend': 'onnx', 'engine': 'fake-engine',
                'attempt': 'att-1', 'artifacts': [{'url': '/output/owner-1/抠图/job-1_att-1.png'}]}
        result = self._run({'return_value': done})
        self.assertEqual(result['status'], 'done')
        self.assertEqual(result['url'], '/output/owner-1/抠图/job-1_att-1.png')
        self.assertEqual(result['backend'], 'onnx')
        self.assertIn('fake-engine', result['kind'])
        self.assertTrue(result['versions'])

    def test_cloud_gate_is_exposed_to_the_page(self):
        result = self._run({'side_effect': cutout_service.ApprovalRequired('需要授权')})
        self.assertEqual(result['status'], 'needs_approval')
        self.assertEqual(result['job_id'], 'job-1')
        self.assertEqual(result['approve_url'], '/static/cutout-approve.html?job=job-1')


class CapabilityTimeoutTest(unittest.TestCase):
    """The adapter must hand back a job id instead of blocking the whole turn."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for item in (patch.object(agent_jobs, 'account_name', lambda owner: str(owner)),
                     patch('core.user_paths.user_data_dir', return_value=self.tmp.name),
            patch('core.media_paths.user_data_dir', return_value=self.tmp.name)):
            item.start()
            self.addCleanup(item.stop)
        source = Path(self.tmp.name) / 'output' / 'owner-1' / 'a.png'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(PNG)

    def test_slow_job_returns_still_running(self):
        import time
        from tools.capabilities import image_cutout as capability
        from core.capability_catalog import Context

        def slow(*_args, **_kwargs):
            time.sleep(0.6)
            return {'id': 'x', 'status': 'done'}

        class FakeContext(Context):
            def __init__(self):
                super().__init__(owner='owner-1')

            async def progress(self, _message, **_extra):
                return None

        with patch.object(capability, 'POLL_SECONDS', 0.05), \
                patch.dict(capability.MANIFEST, {'timeout_ms': 100}), \
                patch.object(cutout_service, 'run', side_effect=slow):
            result = asyncio.run(capability.execute({'ref': 'output:a.png'}, FakeContext()))

        self.assertEqual(result['status'], 'still_running')
        self.assertTrue(result['job_id'])


class MetaToolTest(unittest.TestCase):
    def test_meta_tools_registered_once_and_gated(self):
        capability_catalog.reload_capabilities()
        pairs = list(capability_catalog.tools(context(), owner='owner-1'))
        names = [spec['function']['name'] for spec, _ in pairs]
        self.assertEqual(names, ['list_capabilities', 'get_capability', 'call_capability', 'job_status'])
        call_descriptor = next(item for spec, item in pairs if item.name == 'call_capability')
        self.assertEqual(call_descriptor.risk, RiskLevel.MUTATING)

        restricted = context(allowed_tools=frozenset({'workspace_write_report'}))
        self.assertEqual(list(capability_catalog.tools(restricted, owner='owner-1')), [])

        allowed = context(allowed_tools=frozenset({'image_cutout'}))
        self.assertEqual(len(list(capability_catalog.tools(allowed, owner='owner-1'))), 4)


if __name__ == '__main__':
    unittest.main()



