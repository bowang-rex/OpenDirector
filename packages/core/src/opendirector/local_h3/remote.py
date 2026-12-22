"""Direct ComfyUI generation for a MiniMax H3 server on another host."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from urllib.parse import urlsplit

import httpx

from opendirector.local_h3 import catalog
from opendirector.local_h3.client import ComfyUIClient, video_outputs
from opendirector.local_h3.errors import LocalH3Error
from opendirector.local_h3.workflow import align_frames, build_h3_reference_workflow, build_h3_workflow


logger = logging.getLogger(__name__)

PROBE_TIMEOUT = 10.0
GENERATION_TIMEOUT = 3600.0
ERROR_STATUS = {
    'comfy_remote_url': 422, 'comfy_remote_auth': 409, 'comfy_remote_model': 409,
    'comfy_remote_unreachable': 502, 'comfy_remote_prompt': 502,
    'comfy_remote_failed': 502, 'comfy_remote_timeout': 504,
}


def remote_url(config: dict | None) -> str | None:
    """Return a valid http(s) base URL from a saved or draft model config."""
    if not isinstance(config, dict):
        return None
    url = config.get('url')
    if not isinstance(url, str) or not url.strip():
        return None
    value = url.strip()
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return None
    if (parts.scheme not in {'http', 'https'} or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment):
        return None
    return value


def _hostname(config: dict | None) -> str | None:
    if not isinstance(config, dict):
        return None
    url = config.get('url')
    if not isinstance(url, str):
        return None
    try:
        return urlsplit(url.strip()).hostname
    except ValueError:
        return None


def is_managed(config: dict | None) -> bool:
    """Whether the config describes this machine's managed H3 runtime."""
    if not isinstance(config, dict):
        return False
    if (config.get('protocol') != 'comfyui' or config.get('kind') != 'video'
            or config.get('modelId') != catalog.MODEL_ID):
        return False
    if not config.get('localCapabilities'):
        return False
    return _hostname(config) == '127.0.0.1'


def is_remote(config: dict | None) -> bool:
    """Whether the config targets an H3 ComfyUI server outside managed runtime control."""
    if not isinstance(config, dict):
        return False
    if (config.get('protocol') != 'comfyui' or config.get('kind') != 'video'
            or config.get('modelId') != catalog.MODEL_ID):
        return False
    if is_managed(config):
        return False
    return remote_url(config) is not None


def remote_token(config: dict | None) -> str:
    """Use only the token stored on this connection; never a token from another host."""
    if not isinstance(config, dict):
        return ''
    if config.get('authMode') == 'none':
        return ''
    token = config.get('apiKey')
    return token if isinstance(token, str) else ''


def _headers(config: dict) -> dict[str, str]:
    token = remote_token(config)
    return {'X-OpenDirector-Token': token} if token else {}


def remote_client(config: dict, *, transport: httpx.AsyncBaseTransport | None = None) -> ComfyUIClient:
    url = remote_url(config)
    if url is None:
        raise LocalH3Error('comfy_remote_url', status=422, detail='invalid http(s) URL')
    return ComfyUIClient(url, token=remote_token(config), transport=transport,
                         error_code='comfy_remote_failed', timeout_code='comfy_remote_timeout',
                         prompt_code='comfy_remote_prompt', auth_code='comfy_remote_auth')


def _reason(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f'HTTP {error.response.status_code}'
    if isinstance(error, httpx.TimeoutException):
        return 'timeout'
    return type(error).__name__


def _remote_error(error: LocalH3Error) -> LocalH3Error:
    return LocalH3Error(error.code, status=ERROR_STATUS.get(error.code, error.status), **error.params)


def _basename(value: str) -> str:
    return value.replace('\\', '/').rsplit('/', 1)[-1]


def _verify_models(client: httpx.Client, base_url: str, headers: dict[str, str],
                   required: tuple, groups: tuple[tuple, ...]) -> None:
    artifacts = [*required, *(artifact for group in groups for artifact in group)]
    if not artifacts:
        return
    try:
        response = client.get(f'{base_url}/models', headers=headers)
        if response.status_code in (401, 403):
            raise LocalH3Error('comfy_remote_auth', status=409, detail=str(response.status_code))
        if response.status_code >= 400:
            raise ValueError(f'HTTP {response.status_code}')
        folders = response.json()
        if not isinstance(folders, list):
            raise ValueError('invalid /models response')
    except LocalH3Error:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as error:
        logger.warning('无法确认远端 ComfyUI 的模型文件（cannot confirm remote ComfyUI model files）：%s',
                       _reason(error))
        return
    folder_names = {item for item in folders if isinstance(item, str)}
    present: dict[str, set[str]] = {}
    for artifact in artifacts:
        folder = artifact.path.partition('/')[0]
        if folder in present:
            continue
        if folder not in folder_names:
            present[folder] = set()
            continue
        try:
            response = client.get(f'{base_url}/models/{folder}', headers=headers)
            if response.status_code in (401, 403):
                raise LocalH3Error('comfy_remote_auth', status=409, detail=str(response.status_code))
            if response.status_code >= 400:
                raise ValueError(f'HTTP {response.status_code}')
            values = response.json()
            if not isinstance(values, list):
                raise ValueError('invalid model folder response')
            present[folder] = {_basename(item) for item in values if isinstance(item, str)}
        except LocalH3Error:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as error:
            logger.warning('无法确认远端 ComfyUI 的模型文件（cannot confirm remote ComfyUI model files）：%s',
                           _reason(error))
            return

    def missing(artifact) -> bool:
        folder = artifact.path.partition('/')[0]
        return artifact.filename not in present.get(folder, set())

    absent = [artifact.filename for artifact in required if missing(artifact)]
    if groups and not any(all(not missing(artifact) for artifact in group) for group in groups):
        for group in groups:
            absent.extend(artifact.filename for artifact in group
                          if missing(artifact) and artifact.filename not in absent)
    if absent:
        raise LocalH3Error('comfy_remote_model', status=409, detail=', '.join(absent))


def probe(config: dict, *, transport: httpx.BaseTransport | None = None,
          required: tuple = (), require_any: tuple[tuple, ...] = (),
          timeout: float | None = None) -> list[str]:
    """Check reachability and best-effort model presence on the remote ComfyUI server."""
    url = remote_url(config)
    if url is None:
        raise LocalH3Error('comfy_remote_url', status=422, detail='invalid http(s) URL')
    base_url = url.rstrip('/')
    headers = _headers(config)
    wait = PROBE_TIMEOUT if timeout is None else timeout
    warnings: list[str] = []
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(wait, connect=min(wait, 5.0)),
                          trust_env=False) as client:
            response = client.get(f'{base_url}/system_stats', headers=headers)
            if response.status_code in (401, 403):
                raise LocalH3Error('comfy_remote_auth', status=409, detail=str(response.status_code))
            if response.status_code >= 400:
                raise LocalH3Error('comfy_remote_unreachable', status=502,
                                   detail=f'HTTP {response.status_code}')
            try:
                stats = response.json()
            except ValueError:
                raise LocalH3Error('comfy_remote_unreachable', status=502,
                                   detail='invalid /system_stats response') from None
            system = stats.get('system') if isinstance(stats, dict) else None
            version = system.get('comfyui_version') if isinstance(system, dict) else None
            if isinstance(version, str) and version and version != catalog.COMFYUI_VERSION:
                logger.warning('远端 ComfyUI 版本 %s 与已验证版本 %s 不同（remote ComfyUI version mismatch）；'
                               '仍将继续使用', version, catalog.COMFYUI_VERSION)
                warnings.append(f'ComfyUI {version}')
            _verify_models(client, base_url, headers, tuple(required), tuple(require_any))
    except LocalH3Error:
        raise
    except httpx.TimeoutException:
        raise LocalH3Error('comfy_remote_timeout', status=504, detail='timeout') from None
    except (httpx.HTTPError, ValueError, TypeError) as error:
        raise LocalH3Error('comfy_remote_unreachable', status=502, detail=_reason(error)) from None
    return warnings


def _required_models(mode: str, turbo: bool) -> tuple:
    if mode == 'reference':
        return (*catalog.COMMON_ARTIFACTS, catalog.REFERENCE_MODEL,
                *((catalog.REFERENCE_LORA,) if turbo else ()))
    return (*catalog.COMMON_ARTIFACTS, catalog.FRAME_MODEL,
            *((catalog.FRAME_LORA,) if turbo else ()))


def validate(config: dict, *, transport: httpx.BaseTransport | None = None) -> list[str]:
    """Check reachability and the common model files before configuring a remote H3 connection."""
    return probe(config, transport=transport, required=catalog.COMMON_ARTIFACTS,
                 require_any=((catalog.FRAME_MODEL,), (catalog.REFERENCE_MODEL,)))


async def generate(config: dict, *, prompt: str, width: int = 864, height: int = 480,
                   seconds: float = 5.0, seed: int | None = None, turbo: bool = True,
                   steps: int | None = None,
                   first_frame: tuple[str, bytes] | None = None,
                   last_frame: tuple[str, bytes] | None = None,
                   reference_images: list[tuple[str, bytes]] | None = None,
                   mode: str = 'first_frame', on_submitted=None, poll: float = 3.0,
                   timeout: float | None = None,
                   transport: httpx.AsyncBaseTransport | None = None,
                   resume_prompt_id: str | None = None) -> dict:
    limit = GENERATION_TIMEOUT if timeout is None else timeout
    reference = mode == 'reference'
    await asyncio.to_thread(probe, config, transport=transport,
                            required=_required_models(mode, turbo))
    client = remote_client(config, transport=transport)
    try:
        if resume_prompt_id:
            started = time.monotonic()
            entry = await client.history(resume_prompt_id)
            if entry is None:
                raise LocalH3Error('comfy_remote_failed', status=502,
                                   detail='previous ComfyUI prompt is no longer available')
            if not (entry.get('status') or {}).get('completed'):
                entry = await client.wait(resume_prompt_id, poll=poll, timeout=limit)
            if entry.get('status', {}).get('status_str') == 'error':
                raise LocalH3Error('comfy_remote_failed', status=502,
                                   detail='previous ComfyUI prompt failed')
            outputs = video_outputs(entry)
            if not outputs:
                raise LocalH3Error('comfy_remote_failed', status=502,
                                   detail='previous prompt produced no video')
            output = outputs[0]
            data = await client.view(output['filename'], output.get('subfolder') or '',
                                     output.get('type') or 'output')
            return {'promptId': resume_prompt_id, 'filename': output['filename'], 'data': data,
                    'seconds': round(time.monotonic() - started, 1), 'frames': 0}

        frames = align_frames(seconds)
        uploaded = []
        for index, (name, data) in enumerate(reference_images or [], 1):
            uploaded.append(await client.upload_image(f'ref_{index}_{name}', data))
        workflow = (build_h3_reference_workflow if reference else build_h3_workflow)(
            prompt=prompt, width=width, height=height, frames=frames,
            seed=seed if seed is not None else uuid.uuid4().int % (2 ** 31),
            steps=steps or ((4 if reference else 8) if turbo else 20),
            unet=catalog.MODEL_NAMES['reference_diffusion' if reference else 'diffusion'],
            clip=catalog.MODEL_NAMES['text_encoder'],
            video_vae=catalog.MODEL_NAMES['video_vae'],
            audio_vae=catalog.MODEL_NAMES['audio_vae'],
            lora=catalog.MODEL_NAMES['reference_lora' if reference else 'turbo_lora'] if turbo else None,
            **({'reference_images': uploaded} if reference else
               {'first_frame': (await client.upload_image(*first_frame)) if first_frame else None,
                'last_frame': (await client.upload_image(*last_frame)) if last_frame else None}))
        started = time.monotonic()
        prompt_id = await client.queue_prompt(workflow, str(uuid.uuid4()))
        if on_submitted:
            await on_submitted(prompt_id)
        entry = await client.wait(prompt_id, poll=poll, timeout=limit)
        outputs = video_outputs(entry)
        if not outputs:
            raise LocalH3Error('comfy_remote_failed', status=502, detail='no video output')
        output = outputs[0]
        data = await client.view(output['filename'], output.get('subfolder') or '',
                                 output.get('type') or 'output')
        return {'promptId': prompt_id, 'filename': output['filename'], 'data': data,
                'seconds': round(time.monotonic() - started, 1), 'frames': frames}
    except LocalH3Error as error:
        raise _remote_error(error) from None
    except httpx.TimeoutException:
        raise LocalH3Error('comfy_remote_timeout', status=504, detail='timeout') from None
    except httpx.HTTPStatusError as error:
        raise LocalH3Error('comfy_remote_failed', status=502, detail=_reason(error)) from None
    except httpx.HTTPError as error:
        raise LocalH3Error('comfy_remote_unreachable', status=502, detail=_reason(error)) from None
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise LocalH3Error('comfy_remote_failed', status=502, detail=type(error).__name__) from None
