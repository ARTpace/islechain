"""统一素材接口：上传直达归档目录、反推保存、错误逐项返回。"""
import ast
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
import urllib.parse
import uuid
from typing import List

from fastapi import Form, File, UploadFile, HTTPException

from core import party_engine
from core.unified_asset_storage import canonicalize_items, output_artifact_id


def load_functions(path, names, namespace):
    tree=ast.parse(path.read_text('utf-8'))
    functions=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
    for n in functions:n.decorator_list=[]
    exec(compile(ast.Module(body=functions,type_ignores=[]),str(path),'exec'),namespace)
    return namespace


class UnifiedAssetRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.category={'id':'images','type':'image','name':'素材','items':[]}
        self.library={'libraries':[{'id':'default','categories':[self.category]}]}
        self.save_count=0
        def save(_):self.save_count+=1
        def resolve(url):
            path=self.root/urllib.parse.unquote(url.removeprefix('/assets/library/'))
            return str(path) if path.is_file() else None
        self.main=SimpleNamespace(
            ASSET_LIBRARY_DIR=str(self.root), account_dirname=lambda:'alice', now_ms=lambda:123456,
            load_asset_library=lambda:self.library, save_asset_library=save,
            find_asset_category_with_library=lambda *a:(self.library['libraries'][0],self.category),
            unique_asset_category_dir=lambda *a:'images', sanitize_asset_name=lambda name,default:name or default,
            output_file_from_url=resolve, find_asset_item_in_library=lambda lib,id,owner:next((x for x in self.category['items'] if x['id']==id),None),
            AssetLibraryClassifyRequest=object, caption_image_with_provider=AsyncMock(return_value=('测试提示词','test-model')),
        )
        main_path=Path(__file__).parents[1]/'main.py'
        funcs=load_functions(main_path,{'_local_upload_kind_ext','write_asset_caption'},dict(os=os,HTTPException=HTTPException,output_file_from_url=resolve))
        self.main._local_upload_kind_ext=funcs['_local_upload_kind_ext'];self.main.write_asset_caption=funcs['write_asset_caption']
        ns=dict(_main=self.main,List=List,UploadFile=UploadFile,File=File,Form=Form,os=os,uuid=uuid,urllib=urllib,HTTPException=HTTPException)
        self.routes=load_functions(Path(__file__).parents[1]/'routers/assets.py',{'upload_asset_library_files','caption_asset_library_items'},ns)

    async def upload(self):
        file=UploadFile(filename='测试.png',file=io.BytesIO(b'PNG'))
        return await self.routes['upload_asset_library_files']([file],'default','images')

    async def test_upload_archives_directly_and_registers_once(self):
        response=await self.upload();item=response['items'][0]
        self.assertTrue(item['url'].startswith('/assets/library/alice/'))
        self.assertEqual(Path(self.main.output_file_from_url(item['url'])).read_bytes(),b'PNG')
        self.assertEqual(len(self.category['items']),1);self.assertEqual(self.save_count,1)
        self.assertFalse((self.root/'uploads').exists())

    async def test_caption_saved_with_media_and_partial_failure_reported(self):
        response=await self.upload();item=response['items'][0]
        request=SimpleNamespace(ids=[item['id'],'missing'],library_id='default',provider='test',model='test',ms_model='',prompt='描述图片')
        result=await self.routes['caption_asset_library_items'](request)
        self.assertEqual(result['count'],1)
        self.assertFalse(result['items'][1]['ok'])
        self.assertEqual(item['caption'],'测试提示词')
        self.assertEqual(Path(self.main.output_file_from_url(item['url'])).with_suffix('.txt').read_text('utf-8'),'测试提示词')

    async def test_invalid_directory_rejected_without_creating_file(self):
        self.category['dir']='../../escape'
        with self.assertRaises(HTTPException):await self.upload()
        self.assertFalse(self.category['items'])
        self.assertEqual(self.save_count,0)

    async def test_party_output_keeps_artifact_identity_when_archived(self):
        self.main.OUTPUT_DIR = str(self.root / 'output')
        self.main.IMAGE_MODEL = 'image-model'
        self.main.selected_model = lambda requested, fallback: requested or fallback
        self.main.generate_ai_image = AsyncMock(return_value=({'type': 'b64', 'value': 'UE5H'}, {}))
        self.main.AssetLibraryAddRequest = object
        self.main.AssetLibraryBatchAddRequest = object
        self.main.asset_library_media_kind = lambda url: 'image'
        self.main.find_asset_library = lambda library, _: library['libraries'][0]
        url = '/output/alice/image/party/2026-12-02/party_a.png'
        path = self.root / url.removeprefix('/')

        async def save_image(data, **kwargs):
            self.assertEqual(kwargs['username'], 'alice')
            path.parent.mkdir(parents=True)
            path.write_bytes(b'PNG')
            return url

        def archive(library):
            canonicalize_items(library, self.root, lambda source: path if source == url else None, 'alice')

        self.main.save_ai_image_to_output = save_image
        self.main.save_asset_library = archive
        events = []

        async def emit(event):
            events.append(event)

        step = {'id': 'image', 'owner': 'artist', 'brief': '草图', 'title': '生成', 'artifacts': []}
        run = {'id': 'run-image', 'task': '生成草图', 'steps': [step], 'artifacts': []}
        await party_engine._image_step(self.main, run, step, {}, {'account': 'alice'}, emit)
        artifact_id = run['artifacts'][0]['artifact_id']
        self.assertEqual(step['artifacts'][0]['artifact_id'], artifact_id)
        self.assertEqual(events[-1]['artifact_id'], artifact_id)
        self.assertIsNone(output_artifact_id(url, 'bob', self.main.OUTPUT_DIR))

        names = {'_asset_item_from_url', 'add_asset_library_item', 'batch_add_asset_library_items'}
        routes = load_functions(Path(__file__).parents[1] / 'routers/assets.py', names,
                                dict(_main=self.main, uuid=uuid, HTTPException=HTTPException))
        entry = SimpleNamespace(url=url, name='草图', library_id='default', category_id='images')
        single = await routes['add_asset_library_item'](entry)
        batch = await routes['batch_add_asset_library_items'](
            SimpleNamespace(library_id='default', category_id='images', items=[entry]))
        for item in [single['item'], *batch['items']]:
            self.assertEqual(item['artifact_id'], artifact_id)
            self.assertTrue(item['url'].startswith('/assets/library/alice/'))
            self.assertEqual(Path(self.main.output_file_from_url(item['url'])).read_bytes(), b'PNG')


if __name__=='__main__':unittest.main()
