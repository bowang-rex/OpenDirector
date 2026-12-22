"""Remote ComfyUI generation through the shared MiniMax H3 workflow builders."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from io import BytesIO
from types import SimpleNamespace

import httpx
from PIL import Image
import pytest

from opendirector.application.providers.local_engines import ComfyEngine
from opendirector.application.providers.model_catalog import ModelCatalog
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.comfyui import ComfyLocalGeneration
from opendirector.integrations.providers import GenerationProviders
from opendirector.local_h3 import catalog
from opendirector.local_h3 import remote as comfy_remote
from opendirector.local_h3.errors import LocalH3Error
from opendirector.local_h3.manager import LocalH3Manager
from opendirector.local_h3.workflow import align_frames, build_h3_reference_workflow, build_h3_workflow

pytestmark = pytest.mark.cpu

REMOTE_URL = 'http://gpu.example.test:8188'
OTHER_URL = 'http://other.example.test:8188'


def model_listing():
    models: dict[str, list[str]] = {}
    for artifact in (*catalog.COMMON_ARTIFACTS, catalog.FRAME_MODEL, catalog.FRAME_LORA,
                     catalog.REFERENCE_MODEL, catalog.REFERENCE_LORA):
        folder, _, name = artifact.path.partition('/')
        models.setdefault(folder, []).append(name)
    return models


def remote_config(**overrides):
    config = {'id': 'remote-h3', 'kind': 'video', 'protocol': 'comfyui', 'url': REMOTE_URL,
              'modelId': catalog.MODEL_ID, 'apiKey': '', 'connectionType': 'self_hosted',
              'authMode': 'none', 'proxyMode': 'system', 'videoAdapter': 'auto'}
    config.update(overrides)
    return config


class ComfyServer:
    def __init__(self, *, version=catalog.COMFYUI_VERSION, models=None, token=None,
                 system_status=200, system_error=None, models_status=200, folder_status=None,
                 upload_status=200, prompt_status=200, prompt_id='prompt-1',
                 history_entries=None, history_error=None, view_status=200,
                 view_content=b'mp4-bytes', cancel_result=True):
        self.version = version
        self.models = model_listing() if models is None else models
        self.token = token
        self.system_status = system_status
        self.system_error = system_error
        self.models_status = models_status
        self.folder_status = folder_status or {}
        self.upload_status = upload_status
        self.prompt_status = prompt_status
        self.prompt_id = prompt_id
        self.history_entries = history_entries
        self.history_error = history_error
        self.view_status = view_status
        self.view_content = view_content
        self.cancel_result = cancel_result
        self.requests = []
        self.uploads = []
        self.submitted = []
        self.history_calls = 0

    def completed(self, filename='h3_00001_.mp4', *, status_str='success'):
        return {'status': {'completed': True, 'status_str': status_str, 'messages': []},
                'outputs': {'15': {'images': [
                    {'filename': filename, 'subfolder': 'opendirector', 'type': 'output'}]}}}

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append({'method': request.method, 'path': request.url.path,
                              'headers': dict(request.headers), 'content': request.content})
        if self.token is not None and request.headers.get('x-opendirector-token') != self.token:
            return httpx.Response(401, json={'error': 'unauthorized'})
        path = request.url.path
        if path == '/system_stats':
            if self.system_error is not None:
                raise self.system_error
            if self.system_status >= 400:
                return httpx.Response(self.system_status, json={'error': 'unavailable'})
            return httpx.Response(200, json={'system': {'comfyui_version': self.version}, 'devices': []})
        if path == '/models':
            if self.models_status >= 400:
                return httpx.Response(self.models_status, json={'error': 'not found'})
            return httpx.Response(200, json=list(self.models))
        if path.startswith('/models/'):
            folder = path.removeprefix('/models/')
            status = self.folder_status.get(folder, 200)
            if status >= 400:
                return httpx.Response(status, json={'error': 'not found'})
            return httpx.Response(200, json=self.models.get(folder, []))
        if path == '/upload/image':
            if self.upload_status >= 400:
                return httpx.Response(self.upload_status, text='upload rejected')
            match = re.search(rb'filename="([^"]+)"', request.content)
            filename = match.group(1).decode('utf-8') if match else 'upload.png'
            self.uploads.append(filename)
            return httpx.Response(200, json={'name': filename, 'subfolder': '', 'type': 'input'})
        if path == '/prompt':
            if self.prompt_status >= 400:
                return httpx.Response(self.prompt_status, json={'error': 'prompt rejected',
                                                                'node_errors': {'6': 'bad prompt'}})
            payload = json.loads(request.content)
            self.submitted.append(payload)
            return httpx.Response(200, json={'prompt_id': self.prompt_id})
        if path.startswith('/history/'):
            if self.history_error is not None:
                raise self.history_error
            prompt_id = path.removeprefix('/history/')
            self.history_calls += 1
            if self.history_entries is None:
                return httpx.Response(200, json={prompt_id: self.completed()})
            entry = self.history_entries[min(self.history_calls - 1, len(self.history_entries) - 1)]
            return httpx.Response(200, json={prompt_id: entry} if entry else {})
        if path == '/view':
            return httpx.Response(self.view_status, content=self.view_content)
        if path.startswith('/api/jobs/') and path.endswith('/cancel'):
            return httpx.Response(200, json={'cancelled': self.cancel_result})
        return httpx.Response(404, json={'error': 'unknown route'})

    def all_text(self) -> str:
        parts = [json.dumps(item['headers']) + item['content'].decode('utf-8', 'ignore')
                 for item in self.requests]
        return '\n'.join(parts)


def transport_for(server: ComfyServer) -> httpx.MockTransport:
    return httpx.MockTransport(server.handle)


def picture(size=(256, 256)):
    buffer = BytesIO()
    Image.new('RGB', size, (40, 90, 160)).save(buffer, 'PNG')
    return buffer.getvalue()


def base_task(**parameters):
    return {'id': 'remote-e2e', 'projectId': 'project', 'nodeId': 'node', 'kind': 'video',
            'status': 'running', 'prompt': 'A red fox in fresh snow', 'referenceIds': [],
            'referenceRoles': [], 'videoMode': 'first_frame', 'protocol': 'comfyui',
            'parameters': {'size': '864x480', 'duration': 2, 'turbo': True, 'seed': 7, **parameters}}


def test_remote_generation_round_trip_submits_expected_workflow(tmp_path):
    server = ComfyServer(token='remote-secret')
    config = remote_config(url=REMOTE_URL, authMode='bearer', apiKey='remote-secret')
    configs = ModelConfigs(tmp_path)
    configs.save('video', OTHER_URL, catalog.MODEL_ID, 'other-secret', connection_type='self_hosted',
                 protocol='comfyui', auth_mode='bearer')
    saved = configs.save('video', REMOTE_URL, catalog.MODEL_ID, 'remote-secret',
                         connection_type='self_hosted', protocol='comfyui', auth_mode='bearer')
    resolved = configs.resolve(saved['id'], 'video')
    assert resolved['apiKey'] == 'remote-secret'
    provider = GenerationProviders(SimpleNamespace(), transport_for(server), poll_interval=0)
    submitted = []

    async def on_submitted(value):
        submitted.append(value)

    suffix, data = asyncio.run(provider.generate(resolved, base_task(steps=8), on_submitted))
    assert (suffix, data) == ('mp4', b'mp4-bytes')
    assert submitted == ['prompt-1']
    assert [item['path'] for item in server.requests] == [
        '/system_stats', '/models', '/models/text_encoders', '/models/vae',
        '/models/diffusion_models', '/models/loras', '/prompt', '/history/prompt-1', '/view']
    expected = build_h3_workflow(
        prompt='A red fox in fresh snow', width=864, height=480, frames=align_frames(2), seed=7,
        steps=8, unet=catalog.MODEL_NAMES['diffusion'], clip=catalog.MODEL_NAMES['text_encoder'],
        video_vae=catalog.MODEL_NAMES['video_vae'], audio_vae=catalog.MODEL_NAMES['audio_vae'],
        lora=catalog.MODEL_NAMES['turbo_lora'])
    assert server.submitted[0]['prompt'] == expected
    assert server.submitted[0]['client_id']
    for request in server.requests:
        headers = {key.lower(): value for key, value in request['headers'].items()}
        assert headers.get('x-opendirector-token') == 'remote-secret'
        assert 'authorization' not in headers
    assert 'other-secret' not in server.all_text()
    assert 'remote-secret' in server.all_text()


def test_remote_token_is_only_the_current_connection_and_other_host_keys_are_never_reused(tmp_path):
    configs = ModelConfigs(tmp_path)
    other = configs.save('video', OTHER_URL, catalog.MODEL_ID, 'other-secret',
                         connection_type='self_hosted', protocol='comfyui', auth_mode='bearer')
    with pytest.raises(ProjectError) as error:
        configs.save('video', REMOTE_URL, catalog.MODEL_ID, '', config_id=other['id'],
                     connection_type='self_hosted', protocol='comfyui', auth_mode='bearer')
    assert error.value.code == 'model_key_required'
    assert comfy_remote.remote_token(remote_config(authMode='none', apiKey='hidden')) == ''
    assert comfy_remote.remote_token(remote_config(authMode='bearer', apiKey='local-token')) == 'local-token'

    server = ComfyServer()
    config = remote_config(authMode='none', apiKey='ignored')
    result = asyncio.run(comfy_remote.generate(
        config, prompt='fox', seconds=2, seed=1, steps=4, turbo=False,
        transport=transport_for(server)))
    assert result['data'] == b'mp4-bytes'
    for request in server.requests:
        headers = {key.lower(): value for key, value in request['headers'].items()}
        assert 'x-opendirector-token' not in headers
        assert 'authorization' not in headers


def test_remote_validate_reports_version_mismatch_as_warning_only(caplog):
    server = ComfyServer(version='0.99.0')
    caplog.set_level(logging.WARNING, logger='opendirector.local_h3.remote')
    warnings = comfy_remote.validate(remote_config(), transport=transport_for(server))
    assert warnings == ['ComfyUI 0.99.0']
    assert any('0.99.0' in record.message and '0.47.0' in record.message
               and '版本' in record.message for record in caplog.records)
    server = ComfyServer()
    caplog.clear()
    assert comfy_remote.validate(remote_config(), transport=transport_for(server)) == []
    assert not caplog.records


def test_remote_validate_warns_when_model_files_cannot_be_confirmed(caplog):
    for server in (
        ComfyServer(models_status=500),
        ComfyServer(folder_status={'diffusion_models': 500}),
    ):
        caplog.clear()
        caplog.set_level(logging.WARNING, logger='opendirector.local_h3.remote')
        warnings = comfy_remote.validate(remote_config(), transport=transport_for(server))
        assert warnings == []
        assert any('无法确认' in record.message and 'cannot confirm' in record.message
                   for record in caplog.records)
    with pytest.raises(LocalH3Error) as error:
        comfy_remote.validate(remote_config(), transport=transport_for(ComfyServer(models=['other'])))
    assert error.value.code == 'comfy_remote_model'


def test_remote_validate_detects_missing_model_files():
    models = model_listing()
    models['diffusion_models'] = []
    with pytest.raises(LocalH3Error) as error:
        comfy_remote.validate(remote_config(), transport=transport_for(ComfyServer(models=models)))
    assert (error.value.code, error.value.status) == ('comfy_remote_model', 409)
    assert catalog.FRAME_MODEL.filename in str(error.value)
    assert catalog.REFERENCE_MODEL.filename in str(error.value)

    models = model_listing()
    models['loras'] = []
    with pytest.raises(LocalH3Error) as error:
        asyncio.run(comfy_remote.generate(
            remote_config(), prompt='fox', seconds=2, seed=1, turbo=True,
            transport=transport_for(ComfyServer(models=models))))
    assert error.value.code == 'comfy_remote_model'
    assert catalog.FRAME_LORA.filename in str(error.value)


def test_remote_validation_error_paths_have_stable_codes_and_statuses():
    cases = [
        (ComfyServer(system_error=httpx.ConnectError('connection refused')), 'comfy_remote_unreachable', 502),
        (ComfyServer(system_error=httpx.ReadTimeout('slow server')), 'comfy_remote_timeout', 504),
        (ComfyServer(token='expected'), 'comfy_remote_auth', 409),
    ]
    for server, code, status in cases:
        with pytest.raises(LocalH3Error) as error:
            comfy_remote.validate(remote_config(authMode='bearer', apiKey='wrong'),
                                  transport=transport_for(server))
        assert (error.value.code, error.value.status) == (code, status)

    bad_urls = ['ftp://gpu.example.test:8188', 'http://user:pass@' + 'gpu.example.test:8188',
                'http://gpu.example.test:8188?token=x', 'not a url']
    for url in bad_urls:
        with pytest.raises(LocalH3Error) as error:
            comfy_remote.validate(remote_config(url=url), transport=transport_for(ComfyServer()))
        assert error.value.code == 'comfy_remote_url'
        assert comfy_remote.is_remote(remote_config(url=url)) is False


def test_remote_adapter_validation_and_generation_never_touch_the_local_manager():
    server = ComfyServer()
    config = remote_config()
    transport = transport_for(server)

    class UntouchedManager:
        def status(self):
            raise AssertionError('remote connections must not inspect the local runtime')

        def start(self):
            raise AssertionError('remote connections must not spawn the local runtime')

        def client(self):
            raise AssertionError('remote connections must not use the local client')

    adapter = ComfyLocalGeneration(None, transport=transport, poll_interval=0, manager=UntouchedManager())
    adapter.validate('video', config)
    suffix, data = asyncio.run(adapter.generate(config, base_task(steps=4), None))
    assert (suffix, data) == ('mp4', b'mp4-bytes')
    assert server.requests[0]['path'] == '/system_stats'

    proxy = SimpleNamespace(list=lambda: [{'id': 'remote', 'kind': 'video', 'protocol': 'comfyui'}])
    host = SimpleNamespace(device={'platform': 'Linux', 'arch': 'x86_64'}, configs=proxy, busy=lambda _: False)
    engine = ComfyEngine(LocalH3Manager(), host)
    assert engine.recipe_for_config(config) == 'comfyui-h3-lite'


def test_remote_generate_uploads_first_and_last_frames_before_queuing():
    server = ComfyServer()
    result = asyncio.run(comfy_remote.generate(
        remote_config(), prompt='fox', width=864, height=480, seconds=2, seed=11, steps=8,
        turbo=True, first_frame=('first.png', b'first-bytes'),
        last_frame=('last.png', b'last-bytes'), transport=transport_for(server)))
    assert result['data'] == b'mp4-bytes'
    assert server.uploads == ['first.png', 'last.png']
    expected = build_h3_workflow(
        prompt='fox', width=864, height=480, frames=align_frames(2), seed=11, steps=8,
        unet=catalog.MODEL_NAMES['diffusion'], clip=catalog.MODEL_NAMES['text_encoder'],
        video_vae=catalog.MODEL_NAMES['video_vae'], audio_vae=catalog.MODEL_NAMES['audio_vae'],
        lora=catalog.MODEL_NAMES['turbo_lora'], first_frame='first.png', last_frame='last.png')
    assert server.submitted[0]['prompt'] == expected
    assert [item['path'] for item in server.requests if item['path'].startswith('/upload/')] == [
        '/upload/image', '/upload/image']


def test_remote_reference_generation_uses_reference_workflow_and_uploads_images():
    server = ComfyServer()
    result = asyncio.run(comfy_remote.generate(
        remote_config(), prompt='animate', width=864, height=480, seconds=2, seed=12,
        mode='reference', reference_images=[('ref_a.png', b'a'), ('ref_b.png', b'b')],
        transport=transport_for(server)))
    assert result['data'] == b'mp4-bytes'
    assert server.uploads == ['ref_1_ref_a.png', 'ref_2_ref_b.png']
    expected = build_h3_reference_workflow(
        prompt='animate', width=864, height=480, frames=align_frames(2), seed=12, steps=4,
        unet=catalog.MODEL_NAMES['reference_diffusion'], clip=catalog.MODEL_NAMES['text_encoder'],
        video_vae=catalog.MODEL_NAMES['video_vae'], audio_vae=catalog.MODEL_NAMES['audio_vae'],
        lora=catalog.MODEL_NAMES['reference_lora'],
        reference_images=['ref_1_ref_a.png', 'ref_2_ref_b.png'])
    assert server.submitted[0]['prompt'] == expected


def test_remote_adapter_uploads_reference_image_from_prepared_inputs():
    server = ComfyServer()
    data = picture()
    asset_id = 'asset-1'
    meta = {'id': asset_id, 'name': 'ref.png', 'kind': 'image', 'type': 'image/png',
            'fingerprint': '', 'width': 256, 'height': 256}
    store = SimpleNamespace(asset=lambda owner, key: (data, meta))
    config = remote_config(localCapabilities=['t2v', 'r2v'])
    assert comfy_remote.is_remote(config)
    task = {'kind': 'video', 'projectId': 'owner', 'prompt': 'animate',
            'referenceIds': [asset_id], 'referenceRoles': [], 'videoMode': 'reference',
            'parameters': {'size': '864x480', 'duration': 2, 'turbo': True, 'seed': 3}}
    adapter = ComfyLocalGeneration(store, transport=transport_for(server), poll_interval=0)
    suffix, result = asyncio.run(adapter.generate(config, task, None))
    assert (suffix, result) == ('mp4', b'mp4-bytes')
    assert server.uploads == ['ref_1_frame_1.png']
    graph = server.submitted[0]['prompt']
    assert graph['6']['class_type'] == 'MiniMaxH3ReferenceToVideo'
    assert graph['30']['class_type'] == 'LoadImage'
    assert graph['30']['inputs']['image'] == 'ref_1_frame_1.png'


def test_remote_generation_failure_paths_are_mapped_to_project_errors():
    server = ComfyServer(prompt_status=400)
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        asyncio.run(adapter.generate(remote_config(), base_task(), None))
    assert (error.value.code, error.value.status) == ('comfy_remote_prompt', 502)

    failed = {'status': {'completed': True, 'status_str': 'error', 'messages': [
        ['execution_error', {'exception_message': 'CUDA out of memory'}]]}}
    server = ComfyServer(history_entries=[failed])
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        asyncio.run(adapter.generate(remote_config(), base_task(), None))
    assert (error.value.code, error.value.status) == ('comfy_remote_failed', 502)
    assert 'CUDA out of memory' in str(error.value)

    no_video = {'status': {'completed': True, 'status_str': 'success', 'messages': []}, 'outputs': {}}
    server = ComfyServer(history_entries=[no_video])
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        asyncio.run(adapter.generate(remote_config(), base_task(), None))
    assert (error.value.code, error.value.status) == ('comfy_remote_failed', 502)


def test_remote_generation_polls_until_complete_and_times_out_when_never_complete():
    completed = ComfyServer(history_entries=[None, ComfyServer().completed()])
    result = asyncio.run(comfy_remote.generate(
        remote_config(), prompt='fox', seconds=2, seed=1, steps=4, turbo=False,
        poll=0, timeout=1.0, transport=transport_for(completed)))
    assert result['data'] == b'mp4-bytes'
    assert completed.history_calls == 2

    stalled = ComfyServer(history_entries=[None])
    with pytest.raises(LocalH3Error) as error:
        asyncio.run(comfy_remote.generate(
            remote_config(), prompt='fox', seconds=2, seed=1, steps=4, turbo=False,
            poll=0, timeout=0.05, transport=transport_for(stalled)))
    assert (error.value.code, error.value.status) == ('comfy_remote_timeout', 504)


def test_remote_probe_failures_materialize_before_generation_starts():
    server = ComfyServer(system_error=httpx.ConnectError('offline'))
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        asyncio.run(adapter.generate(remote_config(), base_task(), None))
    assert (error.value.code, error.value.status) == ('comfy_remote_unreachable', 502)
    assert server.submitted == []

    server = ComfyServer(system_error=httpx.ReadTimeout('slow'))
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        asyncio.run(adapter.generate(remote_config(), base_task(), None))
    assert (error.value.code, error.value.status) == ('comfy_remote_timeout', 504)

    server = ComfyServer(token='right')
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0)
    with pytest.raises(ProjectError) as error:
        adapter.validate('video', remote_config(authMode='bearer', apiKey='wrong'))
    assert (error.value.code, error.value.status) == ('comfy_remote_auth', 409)


def test_remote_adapter_cancels_on_the_remote_server():
    server = ComfyServer(token='remote-secret')
    adapter = ComfyLocalGeneration(None, transport=transport_for(server), poll_interval=0,
                                   manager=SimpleNamespace())
    config = remote_config(authMode='bearer', apiKey='remote-secret')
    assert asyncio.run(adapter.cancel(config, 'job-7')) == 'accepted'
    assert server.requests[-1]['path'] == '/api/jobs/job-7/cancel'
    assert {key.lower(): value for key, value in server.requests[-1]['headers'].items()}[
        'x-opendirector-token'] == 'remote-secret'
    assert asyncio.run(adapter.cancel(config, None)) == 'not-ready'


def test_recipe_for_config_accepts_remote_and_loopback_existing_h3_servers(tmp_path):
    host = SimpleNamespace(device={'platform': 'Linux', 'arch': 'x86_64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    engine = ComfyEngine(LocalH3Manager(tmp_path / 'h3'), host)
    accepted = [
        remote_config(),
        remote_config(url='https://h3.example.test'),
        remote_config(url='http://127.0.0.1:8188'),
        remote_config(url='http://127.0.0.1:18188', localCapabilities=['t2v', 'i2v', 'flf2v']),
        remote_config(url=REMOTE_URL, localCapabilities=['t2v', 'i2v', 'flf2v']),
    ]
    assert comfy_remote.is_managed(accepted[3]) and comfy_remote.is_remote(accepted[3]) is False
    assert comfy_remote.is_managed(accepted[4]) is False and comfy_remote.is_remote(accepted[4])
    for config in accepted:
        assert engine.recipe_for_config(config) == 'comfyui-h3-lite', config['url']
    rejected = [
        {}, remote_config(protocol='vllm_omni'), remote_config(kind='image'),
        remote_config(modelId='other-model'), remote_config(url='ftp://gpu.example.test'),
        remote_config(url=''),
    ]
    for config in rejected:
        assert engine.recipe_for_config(config) is None, config


def test_comfy_engine_connections_include_only_managed_runtime_configs(tmp_path):
    configs = ModelConfigs(tmp_path)
    managed = configs.save('video', 'http://127.0.0.1:18188', catalog.MODEL_ID, '',
                           connection_type='self_hosted', protocol='comfyui', auth_mode='none',
                           local_capabilities=['t2v', 'i2v', 'flf2v'])
    configs.save('video', 'http://127.0.0.1:18189', catalog.MODEL_ID, '',
                 connection_type='self_hosted', protocol='comfyui', auth_mode='none')
    configs.save('video', REMOTE_URL, catalog.MODEL_ID, '',
                 connection_type='self_hosted', protocol='comfyui', auth_mode='none')
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'}, configs=configs,
                           busy=lambda _: False)
    engine = ComfyEngine(LocalH3Manager(tmp_path / 'h3'), host)
    assert [item['id'] for item in engine.connections()] == [managed['id']]


def test_saving_a_remote_h3_connection_probes_before_writing(tmp_path):
    configs = ModelConfigs(tmp_path)
    good = ComfyServer(token='remote-secret')
    catalog_service = ModelCatalog(configs, transport=transport_for(good))
    saved = catalog_service.save('video', REMOTE_URL, catalog.MODEL_ID, 'remote-secret',
                                 connection_type='self_hosted', protocol='comfyui',
                                 auth_mode='bearer', video_adapter='auto')
    assert saved['protocol'] == 'comfyui'
    assert good.requests[0]['path'] == '/system_stats'
    assert {key.lower(): value for key, value in good.requests[0]['headers'].items()}[
        'x-opendirector-token'] == 'remote-secret'

    offline = ComfyServer(system_error=httpx.ConnectError('offline'))
    offline_service = ModelCatalog(ModelConfigs(tmp_path / 'offline'), transport=transport_for(offline))
    with pytest.raises(ProjectError) as error:
        offline_service.save('video', 'http://offline.example.test:8188', catalog.MODEL_ID, '',
                             connection_type='self_hosted', protocol='comfyui', auth_mode='none')
    assert (error.value.code, error.value.status) == ('comfy_remote_unreachable', 502)
    assert offline_service.configs.list() == []

    models = model_listing()
    models['diffusion_models'] = []
    missing = ComfyServer(models=models)
    missing_service = ModelCatalog(ModelConfigs(tmp_path / 'missing'), transport=transport_for(missing))
    with pytest.raises(ProjectError) as error:
        missing_service.save('video', 'http://missing.example.test:8188', catalog.MODEL_ID, '',
                             connection_type='self_hosted', protocol='comfyui', auth_mode='none')
    assert error.value.code == 'comfy_remote_model'
    assert missing_service.configs.list() == []

    managed_service = ModelCatalog(ModelConfigs(tmp_path / 'managed'),
                                   transport=httpx.MockTransport(lambda request: pytest.fail(
                                       'managed loopback connections must not be probed')))
    managed = managed_service.save('video', 'http://127.0.0.1:18188', catalog.MODEL_ID, '',
                                   connection_type='self_hosted', protocol='comfyui',
                                   auth_mode='none', local_capabilities=['t2v', 'i2v', 'flf2v'])
    assert managed['localCapabilities'] == ['t2v', 'i2v', 'flf2v']


def test_batch_saving_a_remote_h3_connection_probes_once_per_matching_model(tmp_path):
    server = ComfyServer()
    service = ModelCatalog(ModelConfigs(tmp_path), transport=transport_for(server))
    saved = service.save_many('video', REMOTE_URL, ['other-model', catalog.MODEL_ID], '',
                              connection_type='self_hosted', protocol='comfyui', auth_mode='none')
    assert [item['modelId'] for item in saved] == ['other-model', catalog.MODEL_ID]
    assert [item['path'] for item in server.requests if item['path'] == '/system_stats'] == ['/system_stats']
