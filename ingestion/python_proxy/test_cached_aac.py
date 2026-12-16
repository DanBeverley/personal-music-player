"""Cached audio variants, exact-file delivery and legacy relay contracts."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from threading import Lock
from pathlib import Path
import json
import time
import hashlib

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException
from starlette.requests import Request

from auralis_backend.api import stream_buffers, stream_cached_audio, stream_sources
from auralis_backend.api import stream_cache as cache_module
from auralis_backend.api import stream_core_runtime as core
from auralis_backend.api import stream_runtime as runtime


def audio(variant='aac-v1', **changes):
    tags = {'cache_variant': variant, 'validated': 'capture-v1',
            'seek_index': 'v2', 'audio_codec': 'aac' if variant == 'aac-v1' else 'opus',
            'duration': '123.5'}
    result = {'backend': 'r2', 'key': 'streams/generated.bin.' + variant,
              'etag': 'etag-one', 'content_length': 8,
              'content_type': 'audio/mp4' if variant == 'aac-v1' else 'audio/webm',
              'metadata': tags}
    result.update(changes)
    return result


def test_read_only_r2_serves_existing_aac_without_opening_an_upload_file(monkeypatch):
    client = Mock()
    metadata = audio()['metadata']
    client.head_object.return_value = {
        'ContentLength': 8, 'ContentType': 'audio/mp4', 'ETag': '"etag-one"',
        'Metadata': metadata,
    }
    server = SimpleNamespace(
        AURALIS_STREAM_CACHE_BACKEND='r2-read-only',
        AURALIS_STREAM_CACHE_BUCKET='fixture-cache',
        AURALIS_R2_ENDPOINT_URL='https://fixture.r2.cloudflarestorage.com',
        AURALIS_R2_ACCESS_KEY_ID='test-key',
        AURALIS_R2_SECRET_ACCESS_KEY='test-secret',
    )
    monkeypatch.setattr(cache_module.boto3, 'client', lambda *args, **kwargs: client)
    monkeypatch.setattr(cache_module, '_STREAM_CACHE_CLIENTS', {})
    backend = cache_module.get_stream_cache(server)
    assert backend.enabled and backend.read_only
    found = backend.head_variant('generated', 'aac-v1')
    assert cache_module.current_audio_index(found)
    assert cache_module.cached_audio_duration(found) == 123.5

    temporary = Mock(side_effect=AssertionError('Read-only cache started an upload'))
    monkeypatch.setattr(cache_module.tempfile, 'NamedTemporaryFile', temporary)
    assert list(cache_module.iter_and_store_full_stream(
        server, 'generated', [b'aacbytes'], content_type='audio/mp4')) == [b'aacbytes']
    assert not backend.put_file('generated', 'missing-file', content_type='audio/mp4')
    temporary.assert_not_called()
    client.put_object.assert_not_called()


def test_aac_is_opt_in_and_default_selection_does_not_probe_aac(monkeypatch):
    monkeypatch.delenv('NEATIE_AAC_PLAYBACK', raising=False)
    assert not cache_module.aac_playback_enabled()
    fallback = audio('opus-v1')
    backend = Mock(backend_name='r2')
    backend.head.return_value = fallback
    with patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch.object(stream_cached_audio, 'prepared_cached_object', return_value=None), \
         patch.object(stream_cached_audio, 'schedule_cached_audio_repair') as schedule:
        assert core.preferred_cached_audio(object(), 'generated', 'aac-v1', schedule=True) == fallback
    backend.head_variant.assert_not_called()
    schedule.assert_not_called()


def test_aac_preference_uses_ready_pinned_file_or_returns_opus_while_scheduling(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    fallback, ready = audio('opus-v1'), audio()
    backend = Mock(backend_name='r2')
    backend.head.return_value = fallback
    backend.head_variant.return_value = None
    with patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch.object(stream_cached_audio, 'prepared_cached_object', return_value=None), \
         patch.object(stream_cached_audio, 'schedule_cached_audio_repair') as schedule:
        assert core.preferred_cached_audio(object(), 'generated', 'aac-v1', schedule=True) == fallback
        assert schedule.call_args.kwargs['target_variant'] == 'aac-v1'
        backend.head_variant.return_value = ready
        assert core.preferred_cached_audio(object(), 'generated', 'aac-v1', schedule=True) == ready
    descriptor = core.cached_stream_descriptor(backend, 'generated', ready)
    assert 'cache_variant=aac-v1' in descriptor['playback_path']
    assert 'cache_version=' + cache_module.cached_resource_version(ready) in descriptor['playback_path']
    assert descriptor['duration'] == 123.5
    assert descriptor['mime_type'] == 'audio/mp4'


@pytest.mark.parametrize('field,value', [
    ('cache_variant', 'opus-v1'), ('cache_variant', None), ('audio_codec', 'opus'),
    ('validated', 'other'), ('seek_index', 'v1'), ('duration', 'NaN'),
    ('duration', '0'), ('duration', '-1'), ('duration', '86401'),
])
def test_aac_manifest_rejects_contradictory_or_missing_proof(field, value):
    metadata = audio()
    if value is None:
        metadata['metadata'].pop(field)
    else:
        metadata['metadata'][field] = value
    assert not cache_module.current_audio_index(metadata)


def test_aac_requires_mp4_and_a_versionable_object(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    assert not cache_module.current_audio_index(audio(content_type='audio/webm'))
    backend = Mock(backend_name='r2')
    backend.head_variant.return_value = audio(etag='')
    fallback = audio('opus-v1')
    backend.head.return_value = fallback
    with patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch.object(stream_cached_audio, 'prepared_cached_object', return_value=None), \
         patch.object(stream_cached_audio, 'schedule_cached_audio_repair'):
        assert core.preferred_cached_audio(object(), 'generated', 'aac-v1', schedule=True) == fallback


def test_cold_preparation_does_not_wait_for_aac_lookup():
    sources = {'track': [{'provider':'youtube', 'source_id':'generated'}]}
    resolved = {'generated': {'prepared':True, 'cache_tier':'cold',
                              'playback_path':'/playback/stream/generated'}}
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    with patch.object(runtime, 'playback_source_candidates_batch', return_value=sources), \
         patch.object(runtime, 'prepare_streams_with_failures', return_value=(resolved, {})), \
         patch.object(core, 'preferred_cached_audio') as preferred:
        result, failed = runtime.prepare_playback_tracks(server, ['track'], limit=1,
            preferred_cached_variant='aac-v1')
    assert not failed and result['track']['playback_path'] == '/playback/stream/generated'
    preferred.assert_not_called()


def test_active_aac_preparation_warms_selected_bytes_once_and_reuses_proof(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    backend = Mock(backend_name='r2')
    backend.head.return_value = audio('opus-v1')
    backend.head_variant.return_value = audio()
    backend.direct_delivery.return_value = {}
    backend.iter_object.return_value = [b'aacbytes']
    server = SimpleNamespace(PREPARE_SESSION_WORKERS=2, STREAM_CHUNK_TTL_SECONDS=1200,
        stream_info_lock=Lock(), stream_info_cache={}, prepare_metrics_lock=Lock(), prepare_metrics=[],
        stream_chunk_lock=Lock(), stream_chunk_cache={}, stream_chunk_inflight_lock=Lock(),
        stream_chunk_inflight={})
    sources = {'track': [{'provider':'youtube', 'source_id':'generated'}]}
    with patch.object(runtime, 'playback_source_candidates_batch', return_value=sources), \
         patch.object(core, 'get_stream_cache', return_value=backend), \
         patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch.object(core, 'schedule_cached_audio_repair'), \
         patch.object(stream_cached_audio, 'schedule_cached_audio_repair'):
        for _ in range(2):
            prepared, failed = runtime.prepare_playback_tracks(server, ['track'], limit=1,
                active_queue=True, preferred_cached_variant='aac-v1')
            assert not failed
            value = prepared['track']
            assert 'cache_variant=aac-v1' in value['playback_path']
            assert value['cached_prefix_bytes'] == 8
            assert value['chunk_cache_hit'] and not value['chunk_deferred']
            assert core.prepared_cached_object(server, 'generated', 'aac-v1') == audio()
        backend.iter_object.assert_called_once_with('generated', start=0, end=7, expected=audio())
        assert all(m['cached_prefix_bytes'] == 8 for m in server.prepare_metrics)
        # Safari's initial probe must reuse that proof, not repeat HEAD/range I/O.
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from starlette.requests import Request
        app = FastAPI()
        @app.get('/playback/stream/{key}')
        def stream(key: str, request: Request):
            return runtime._proxy_stream(server, key, request)
        backend.reset_mock()
        with patch.object(runtime, 'get_stream_cache', return_value=backend), TestClient(app) as client:
            response = client.get(value['playback_path'], headers={'Range':'bytes=0-1'})
        assert response.status_code == 206 and response.content == b'aa'
        backend.head.assert_not_called()
        backend.head_variant.assert_not_called()
        backend.iter_object.assert_not_called()


def test_cold_source_does_not_probe_optional_cached_variant():
    backend = Mock(backend_name='r2')
    backend.head.return_value = None
    server = SimpleNamespace(stream_chunk_lock=Lock(), stream_chunk_cache={})
    with patch.object(core, 'get_stream_cache', return_value=backend), \
         patch.object(core, 'is_stream_info_cached', return_value=False), \
         patch.object(core, 'get_stream_info', side_effect=LookupError('cold control')), \
         patch.object(core, 'preferred_cached_audio') as preferred:
        with pytest.raises(LookupError):
            core.prepare_stream_track(server, 'cold', 65536, True,
                preferred_cached_variant='aac-v1')
        preferred.assert_not_called()
        backend.head_variant.assert_not_called()


def test_valid_aac_does_not_schedule_conversion_back_to_opus(monkeypatch):
    monkeypatch.setenv('NEATIE_OPUS_PLAYBACK', '1')
    assert not stream_cached_audio._needs_cached_repair(audio())
    assert not stream_cached_audio._needs_cached_repair(audio('opus-v1'))
    invalid = audio(); invalid['metadata']['seek_index'] = 'old'
    assert stream_cached_audio._needs_cached_repair(invalid)


def test_aac_demand_is_flagged_expiring_and_bounded(monkeypatch):
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={'unrelated': {'payload':'kept'}})
    monkeypatch.delenv('NEATIE_AAC_PLAYBACK', raising=False)
    core.remember_aac_demand(server, 'off')
    assert 'aac-demand:off' not in server.stream_info_cache
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    with patch.object(core.time, 'time', return_value=1000):
        for index in range(80):
            core.remember_aac_demand(server, str(index))
    demands = {k:v for k,v in server.stream_info_cache.items() if k.startswith('aac-demand:')}
    assert len(demands) <= 64
    assert 'aac-demand:0' not in demands and 'aac-demand:79' in demands
    assert demands['aac-demand:79']['expires_at'] == 2200
    assert server.stream_info_cache['unrelated'] == {'payload':'kept'}


def test_cold_demand_exists_before_preparation_can_publish(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    sources = {'track': [{'provider':'youtube', 'source_id':'generated'}]}
    def prepare(*_args, **_kwargs):
        assert 'aac-demand:generated' in server.stream_info_cache
        return {'generated': {'prepared':True, 'cache_tier':'cold',
                              'playback_path':'/playback/stream/generated'}}, {}
    with patch.object(runtime, 'playback_source_candidates_batch', return_value=sources), \
         patch.object(runtime, 'prepare_streams_with_failures', side_effect=prepare):
        result, failed = runtime.prepare_playback_tracks(server, ['track'], limit=1,
            preferred_cached_variant='aac-v1')
    assert not failed and result['track']['prepared']


@pytest.mark.parametrize('demand,stored,enabled,expect_schedule', [
    ('active', True, True, True), ('expired', True, True, False),
    ('missing', True, True, False), ('active', False, True, False),
    ('active', True, False, False),
])
def test_full_cache_publication_schedules_only_admitted_live_aac_demand(
        tmp_path, monkeypatch, demand, stored, enabled, expect_schedule):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1' if enabled else '0')
    monkeypatch.setenv('NEATIE_OPUS_PLAYBACK', '0')
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    if demand != 'missing':
        server.stream_info_cache['aac-demand:generated'] = {
            'expires_at': time.time() + (1200 if demand == 'active' else -1)}
    source = tmp_path/'source'; source.write_bytes(b'stream')
    normalized = tmp_path/'normalized.webm'; normalized.write_bytes(b'indexed')
    backend = Mock(backend_name='r2')
    head = audio('opus-v1')
    backend.head.side_effect = [None, head]
    backend.put_file.return_value = stored
    probe = SimpleNamespace(returncode=0, stdout=b'{"format":{"duration":"123.5"},"streams":[{"codec_type":"audio","codec_name":"opus"}]}')
    with patch.object(cache_module, 'normalize_source_file', return_value=str(normalized)), \
         patch.object(cache_module.subprocess, 'run', return_value=probe), \
         patch.object(core, 'schedule_cached_audio_repair') as schedule:
        result = cache_module._publish_stream_file(server, backend, 'generated', str(source), 'audio/webm', None, 1000)
    assert result is stored
    if expect_schedule:
        schedule.assert_called_once_with(server, 'generated', head, target_variant='aac-v1')
    else:
        schedule.assert_not_called()


def test_reused_complete_cache_still_schedules_live_aac_demand(tmp_path, monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    monkeypatch.setenv('NEATIE_OPUS_PLAYBACK', '0')
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={
        'aac-demand:generated': {'expires_at': time.time()+1200}})
    source = tmp_path/'source'; source.write_bytes(b'stream')
    existing = audio('opus-v1')
    existing['metadata']['source_sha256'] = hashlib.sha256(b'stream').hexdigest()
    backend = Mock(backend_name='r2')
    backend.head.return_value = existing
    with patch.object(core, 'schedule_cached_audio_repair') as schedule:
        assert cache_module._publish_stream_file(server, backend, 'generated', str(source), 'audio/webm', None, 1000)
    backend.put_file.assert_not_called()
    schedule.assert_called_once_with(server, 'generated', existing, target_variant='aac-v1')


def test_regular_conversion_failure_records_retry_backoff(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    fallback = audio('opus-v1')
    backend = Mock(backend_name='r2')
    backend.head_variant.side_effect = lambda _id, _variant: None
    backend.head.return_value = fallback
    backend.iter_object.return_value = iter([b'12345678'])
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    failed_probe = SimpleNamespace(returncode=1, stdout=b'')
    with patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch('subprocess.run', return_value=failed_probe):
        assert core.validate_cached_aac_track(server, 'generated') is False
    proof = server.stream_info_cache['validated-aac:generated']
    assert proof['payload']['valid'] is False
    server.stream_info_inflight = {}
    server.stream_warm_executor = Mock()
    core.schedule_cached_audio_repair(server, 'generated', fallback, target_variant='aac-v1')
    server.stream_warm_executor.submit.assert_not_called()
    assert proof['expires_at'] > time.time()


def test_immutable_collision_with_invalid_aac_is_not_reported_as_success(tmp_path):
    backend = object.__new__(cache_module.R2StreamCache)
    backend.bucket, backend.prefix = 'test', 'streams'
    backend._client = Mock()
    backend._client.put_object.side_effect = ClientError(
        {'ResponseMetadata':{'HTTPStatusCode':412}, 'Error':{'Code':'PreconditionFailed'}}, 'PutObject')
    backend.invalidate = Mock()
    invalid = audio()
    invalid['metadata']['audio_codec'] = 'opus'
    backend.head_variant = Mock(return_value=invalid)
    path = tmp_path/'audio.m4a'
    path.write_bytes(b'converted')
    assert not backend.put_file('generated', str(path), content_type='audio/mp4',
        metadata={'cache_variant':'aac-v1', 'audio_codec':'aac', 'seek_index':'v2',
                  'validated':'capture-v1', 'duration':'123.5'})


def test_pinned_aac_route_rejects_changed_version_without_upstream_fallback():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.requests import Request
    from test_stream_prepare_latency import _fake_server
    server = _fake_server()
    backend = Mock(backend_name='r2', enabled=True)
    backend.head_variant.return_value = audio(etag='new-etag')
    app = FastAPI()
    @app.get('/playback/stream/{key}')
    def stream(key: str, request: Request):
        return runtime.playback_stream(server, key, request)
    old_version = cache_module.cached_resource_version(audio())
    try:
        with patch.object(runtime, 'get_stream_cache', return_value=backend), \
             patch.object(runtime, 'prepared_cached_object', return_value=None), \
             patch.object(runtime, 'playback_source_candidates', return_value=[
                 {'provider':'youtube', 'source_id':'generated'}]), \
             patch.object(runtime, 'get_stream_info') as extract, TestClient(app) as client:
            response = client.get('/playback/stream/generated', params={
                'cache_variant':'aac-v1', 'cache_version':old_version})
            assert response.status_code == 410
            assert response.json()['detail']['code'] == 'playback_source_expired'
            extract.assert_not_called()
    finally:
        server.stream_warm_executor.shutdown(wait=True)


@pytest.mark.parametrize('codec, expected', [('aac', 'copy'), ('opus', 'aac')])
def test_conversion_probes_codec_validates_duration_and_publishes_pinned_manifest(monkeypatch, codec, expected):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    source = audio('opus-v1')
    backend = Mock(backend_name='r2')
    backend.head_variant.return_value = None
    backend.head.return_value = source
    backend.iter_object.return_value = iter([b'12345678'])
    backend.put_file.return_value = True
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    commands = []
    def run(command, **_kwargs):
        commands.append(command)
        if command[0] == 'ffprobe':
            if len(commands) > 1:
                return SimpleNamespace(returncode=0, stdout=b'{"format":{"duration":"123.5"}}')
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                'format': {'duration': '123.5'},
                'streams': [{'codec_type':'audio', 'codec_name':codec}]}).encode())
        Path(command[-1]).write_bytes(b'converted')
        return SimpleNamespace(returncode=0)
    with patch.object(stream_cached_audio, 'get_stream_cache', return_value=backend), \
         patch('subprocess.run', side_effect=run), \
         patch('auralis_backend.api.mp4_audio.rechunk_aac', return_value=True), \
         patch.object(cache_module, 'validate_capture_file') as validate:
        assert core.validate_cached_aac_track(server, 'generated')
    command = commands[1]
    assert command[command.index('-c:a')+1] == expected
    assert command[command.index('-threads')+1] == '1'
    assert command[command.index('-movflags')+1] == '+faststart'
    assert validate.call_args.args[1:] == (123.5, 'audio/mp4')
    assert validate.call_args.kwargs['remux'] is False
    manifest = backend.put_file.call_args.kwargs
    assert manifest['content_type'] == 'audio/mp4'
    assert manifest['metadata'] == {'cache_variant':'aac-v1', 'audio_codec':'aac',
        'seek_index':'v2', 'validated':'capture-v1', 'duration':'123.5',
        'parent_etag':'etag-one', 'parent_variant':'opus-v1'}


def test_cold_aac_demand_is_bounded_and_full_upload_uses_existing_warm_owner(monkeypatch):
    monkeypatch.setenv('NEATIE_AAC_PLAYBACK', '1')
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    for index in range(80):
        core.remember_aac_demand(server, str(index))
    assert len(server.stream_info_cache) == 64
    backend = Mock(backend_name='r2')
    backend.head.return_value = audio('opus-v1')
    with patch.object(core, 'schedule_cached_audio_repair') as schedule:
        cache_module._schedule_demanded_aac(server, backend, '79')
        schedule.assert_called_once()
        assert schedule.call_args.args == (server, '79', backend.head.return_value)
        assert schedule.call_args.kwargs == {'target_variant':'aac-v1'}
        schedule.reset_mock()
        cache_module._schedule_demanded_aac(server, backend, '0')
        schedule.assert_not_called()


def backend():
    cache = object.__new__(cache_module.R2StreamCache)
    cache.bucket, cache.prefix = 'fixture', 'streams'
    cache.verified_audio_enabled = False
    cache._client = Mock()
    cache._client.generate_presigned_url.return_value = 'https://' + 'a' * 32 + '.r2.cloudflarestorage.com/fixture/object?private=capability'
    return cache


@pytest.mark.parametrize('variant', ['aac-v1', 'opus-v1'])
def test_only_create_only_validated_derivatives_are_signed(monkeypatch, variant):
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO', '1')
    cache = backend()
    item = audio(variant)
    with patch.object(cache_module.time, 'time', return_value=1000):
        delivery = cache.direct_delivery('generated', item)
    assert delivery['delivery_version'] == cache_module.cached_resource_version(item)
    assert delivery['delivery_expires_at'] == 4600
    args = cache._client.generate_presigned_url.call_args
    assert args.kwargs['Params']['Key'] == item['key']
    assert args.kwargs['ExpiresIn'] == 3600
    cache._client.head_object.assert_not_called()


@pytest.mark.parametrize('change', [
    {'key': 'streams/generated.bin'}, {'key': 'streams/other.bin.aac-v1'},
    {'etag': ''}, {'content_type': 'video/mp4'}, {'metadata': {}},
])
def test_unproven_or_mutable_objects_keep_validator_relay(monkeypatch, change):
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO', '1')
    cache = backend()
    assert cache.direct_delivery('generated', audio(**change)) == {}
    cache._client.generate_presigned_url.assert_not_called()


def test_opt_in_and_signing_failure_preserve_ordinary_delivery(monkeypatch, capsys):
    cache = backend()
    monkeypatch.delenv('NEATIE_DIRECT_CACHED_AUDIO', raising=False)
    assert cache.direct_delivery('generated', audio()) == {}
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO', '1')
    cache._client.generate_presigned_url.side_effect = RuntimeError('private-capability')
    assert cache.direct_delivery('generated', audio()) == {}
    assert 'private-capability' not in capsys.readouterr().out


def test_optional_direct_descriptor_preserves_preparation_for_legacy_clients(monkeypatch):
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO', '1')
    cache, server = backend(), SimpleNamespace(STREAM_CHUNK_TTL_SECONDS=1200)
    with patch.object(core, 'get_stream_cache', return_value=cache), \
         patch.object(core, 'prepared_cached_object', return_value=audio()), \
         patch.object(core, 'schedule_cached_audio_repair') as repair, \
         patch.object(core, 'warm_cached_object_prefix', return_value={
             'bytes': b'prefix', 'startup_ready': True, 'object_proven_until': time.time()+600}) as warm, \
         patch.object(core, 'record_prepare_metric'):
        result = core.prepare_stream_track(server, 'generated', 65536, True)
    assert result['delivery_url'] and not result['chunk_deferred']
    assert result['cached_prefix_bytes'] == 6 and result['startup_ready_until'] > time.time()
    assert 'cache_version=' in result['playback_path']
    warm.assert_called_once()
    repair.assert_called_once()


@pytest.mark.parametrize('variant', ['opus-v1', 'aac-v1'])
def test_all_direct_eligible_writes_are_create_only(tmp_path, variant):
    cache = backend()
    path = tmp_path / 'generated.audio'
    path.write_bytes(b'generated fixture')
    item = audio(variant)
    with patch.object(cache, 'invalidate'):
        assert cache.put_file('generated', str(path), content_type=item['content_type'], metadata=item['metadata'])
    args = cache._client.put_object.call_args.kwargs
    assert args['IfNoneMatch'] == '*'
    assert args['Key'] == item['key']
    cache._client.upload_file.assert_not_called()


def request(**extra):
    values={'preferred_cached_variant':'aac-v1','direct_cached':'1','playback_session':'generated-session',**extra}
    byte_range=values.pop('range',None)
    return Request({'type':'http','method':'GET','path':'/playback/stream/generated',
        'query_string':urlencode(values).encode(),
        'headers':[(b'range',byte_range.encode())] if byte_range else []})


def test_retry_uses_verified_audio_without_resolving_provider(monkeypatch, tmp_path):
    from auralis_backend.api.stream_verified_audio import VerifiedAudio

    file = tmp_path / 'verified.m4a'
    file.write_bytes(b'0123456789')
    item = VerifiedAudio(file, 10, 123.5, time.monotonic() + 60)
    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    monkeypatch.setenv('NEATIE_VERIFIED_IOS_AUDIO', '1')
    monkeypatch.setattr(runtime.verified_audio, 'find', Mock(return_value=item))
    with patch.object(runtime, 'get_stream_info') as provider:
        response = runtime._proxy_stream(server, 'generated', request(
            retry_source='1', duration=123, range='bytes=0-1'))
        try:
            assert response.status_code == 206
            assert response.headers['x-auralis-stream-cache'] == 'verified_local'
            assert response.headers['content-range'] == 'bytes 0-1/10'
        finally:
            response.opened_source.close()
        response = runtime._proxy_stream(server, 'generated', request(
            retry_source='1', duration=123, range='bytes=6-'))
        try:
            assert response.headers['content-range'] == 'bytes 6-9/10'
        finally:
            response.opened_source.close()
        with pytest.raises(HTTPException) as failure:
            runtime._proxy_stream(server, 'generated', request(
                playback_session='another-session', retry_source='1', duration=250))
        assert failure.value.detail['code'] == 'playback_duration_mismatch'
    provider.assert_not_called()


def test_verified_playback_reports_upstream_denial_before_recording_validation(monkeypatch):
    import requests
    from auralis_backend.api.stream_verified_audio import VerifiedAudioCache

    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    monkeypatch.setenv('NEATIE_VERIFIED_IOS_AUDIO', '1')
    monkeypatch.setattr(runtime, 'verified_audio', VerifiedAudioCache())
    monkeypatch.setattr(runtime, 'get_stream_cache', lambda _: cache_module.NullStreamCache())
    response = requests.Response()
    response.status_code = 403
    denied = requests.HTTPError(response=response)
    stream_sources._mark_failure_stage(denied, 'media_preflight')
    monkeypatch.setattr(runtime.verified_audio, '_prepare', Mock(side_effect=denied))
    with pytest.raises(HTTPException) as failure:
        runtime._proxy_stream(server, 'generated', request(retry_source='1'))
    assert failure.value.detail['code'] == 'source_blocked'
    assert failure.value.detail['diagnostics']['http_status'] == 403
    assert failure.value.detail['diagnostics']['stage'] == 'media_preflight'


def test_verified_r2_replay_survives_a_new_reader_and_respects_capacity(monkeypatch, tmp_path):
    import io
    from email.utils import formatdate
    from auralis_backend.api.stream_verified_audio import VerifiedAudio, VerifiedAudioCache

    monkeypatch.setenv('NEATIE_VERIFIED_R2_CACHE', '1')
    monkeypatch.setenv('NEATIE_VERIFIED_R2_WRITE_ACCESS_KEY_ID', 'fixture-writer')
    monkeypatch.setenv('NEATIE_VERIFIED_R2_WRITE_SECRET_ACCESS_KEY', 'fixture-writer-secret')
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO', '1')
    server = SimpleNamespace(
        AURALIS_STREAM_CACHE_BUCKET='fixture', AURALIS_R2_ACCOUNT_ID='fixture',
        AURALIS_R2_ACCESS_KEY_ID='fixture-reader', AURALIS_R2_SECRET_ACCESS_KEY='fixture-reader-secret',
    )
    objects = {}
    client = Mock()
    client.generate_presigned_url.return_value = 'https://fixture.r2.cloudflarestorage.com/object'

    def put(**args):
        assert args['IfNoneMatch'] == '*'
        data = args['Body'].read()
        assert len(data) == args['ContentLength']
        objects[args['Key']] = {'ContentLength': len(data), 'ContentType': args['ContentType'],
                                'Metadata': args['Metadata'], 'ETag': '"fixture-etag"',
                                'Expiration': 'expiry-date="' + formatdate(time.time() + 86400,
                                                                          usegmt=True) + '"'}

    def head(**args):
        if args['Key'] not in objects:
            raise ClientError({'ResponseMetadata': {'HTTPStatusCode': 404}}, 'HeadObject')
        return objects[args['Key']]

    client.list_objects_v2.side_effect = lambda **_: {'Contents': [
        {'Key': k, 'Size': v['ContentLength']} for k, v in objects.items()]}
    client.put_object.side_effect = put
    client.head_object.side_effect = head
    monkeypatch.setattr(cache_module.boto3, 'client', Mock(return_value=client))
    reader = cache_module.R2StreamCache(server, read_only=True)
    monkeypatch.setattr('auralis_backend.api.stream_verified_audio.get_stream_cache', lambda _: reader)
    local = VerifiedAudioCache()
    file = tmp_path / 'verified.m4a'
    file.write_bytes(b'verified')
    item = VerifiedAudio(file, 8, 123.5, time.monotonic() + 90)
    local.ready['fixture'] = item
    local.persist_replay(server, 'fixture', item)
    local.publisher.shutdown(wait=True)
    assert list(objects) == ['verified-audio-v1/fixture.bin.aac-v1']
    fresh_reader = cache_module.R2StreamCache(server, read_only=True)
    meta = fresh_reader.head_variant('fixture', 'aac-v1')
    assert cache_module.current_audio_index(meta)
    assert fresh_reader.direct_delivery('fixture', meta)['delivery_url']
    assert not fresh_reader.direct_delivery('other', meta)
    assert not fresh_reader.direct_delivery('fixture', {**meta, 'object_expires_at': time.time() + 5})
    client.list_objects_v2.side_effect = None
    client.list_objects_v2.return_value = {'IsTruncated': True}
    assert not local.writer.publish_verified_audio('other', io.BytesIO(b'other'), 5, 123.5)
    client.put_object.assert_called_once()


@pytest.mark.parametrize('same_lease', [False, True])
def test_cold_retry_restarts_verification_from_a_new_lease(monkeypatch, tmp_path, same_lease):
    import requests
    from auralis_backend.api.stream_verified_audio import VerifiedAudio, VerifiedAudioCache

    server = SimpleNamespace(stream_info_lock=Lock(), stream_info_cache={})
    local_cache = VerifiedAudioCache()
    old = {'url': 'https://media.example/old', 'duration': 123.5}
    new = old if same_lease else {**old, 'url': 'https://media.example/new'}
    denied = requests.Response()
    denied.status_code = 403
    calls = []

    def transfer(_server, _video_id, info):
        calls.append(info['url'])
        if info['url'] == old['url']:
            yield b'incomplete-old-data'
            try:
                denied.raise_for_status()
            except requests.HTTPError as error:
                raise stream_sources.PlaybackSourceExpired('media denied') from error
        yield b'complete-new-data'

    def verify(source):
        data = b''.join(source())
        path = tmp_path / 'verified.m4a'
        path.write_bytes(data)
        return VerifiedAudio(path, len(data), 123.5, time.monotonic() + 60)

    monkeypatch.setenv('NEATIE_VERIFIED_IOS_AUDIO', '1')
    monkeypatch.setattr(runtime, 'verified_audio', local_cache)
    monkeypatch.setattr(local_cache, '_prepare', verify)
    monkeypatch.setattr(runtime, 'get_stream_cache', lambda _: SimpleNamespace(
        backend_name='none', enabled=False, head=lambda _: None))
    monkeypatch.setattr(core, 'preferred_cached_audio', lambda *args, **kwargs: None)
    monkeypatch.setattr(runtime, 'prepared_cached_object', lambda *args: None)
    monkeypatch.setattr(runtime, 'get_cached_stream_chunk', lambda *args: None)
    monkeypatch.setattr(runtime, 'get_stream_info', Mock(return_value=old))
    monkeypatch.setattr(runtime, 'refresh_stream_info', Mock(return_value=new))
    monkeypatch.setattr(runtime, 'iter_upstream_stream', transfer)
    playback_request = request(retry_source='1', duration=123, range='bytes=0-1')
    if same_lease:
        with pytest.raises(HTTPException) as failure:
            runtime._proxy_stream(server, 'fixture', playback_request)
        assert failure.value.status_code == 410
        assert calls == [old['url']]
        assert local_cache.find('fixture') is None
    else:
        response = runtime._proxy_stream(server, 'fixture', playback_request)
        with response.opened_source as handle:
            assert handle.read() == b'complete-new-data'
        assert calls == [old['url'], new['url']]
    runtime.refresh_stream_info.assert_called_once_with(server, 'fixture')


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('NEATIE_DIRECT_CACHED_AUDIO','1')
    cache=backend();head=audio('aac-v1');head['content_length']=1024
    server=SimpleNamespace(stream_info_lock=Lock(),stream_info_cache={})
    monkeypatch.setattr(runtime,'get_stream_cache',lambda _:cache)
    monkeypatch.setattr(core,'preferred_cached_audio',lambda *a,**kw:dict(head))
    monkeypatch.setattr(core,'schedule_cached_audio_repair',lambda *a,**kw:None)
    return cache,head,server

def test_initial_range_redirect_pins_exact_cached_object_without_reading_audio(setup):
    cache,head,server=setup
    response=runtime._proxy_stream(server,'generated',request(range='bytes=0-1'))
    assert response.status_code==307 and response.headers['cache-control']=='no-store'
    assert response.headers['location'].startswith('https://')
    assert server.stream_info_cache['selected:generated-session:generated']['payload']['cached_object']==head
    cache._client.get_object.assert_not_called()
    # A continuation retains the first file even if current cache preference changes.
    response=runtime._proxy_stream(server,'generated',request(range='bytes=128-255'))
    assert response.status_code==307
    assert cache._client.generate_presigned_url.call_count==1

def test_pinned_cache_path_skips_source_lookup():
    video = 'fixture0001'
    pinned = request(source_id=video, cache_variant='aac-v1', cache_version='v1-' + 'a' * 32)
    with patch.object(runtime, 'playback_source_candidates') as lookup, \
         patch.object(runtime, 'proxy_stream') as deliver:
        assert runtime.playback_stream(None, video, pinned) is deliver.return_value
    lookup.assert_not_called()
    deliver.assert_called_once_with(None, video, pinned)


def test_unknown_session_continuation_cannot_redirect_to_a_new_file(setup):
    cache,_,server=setup
    with pytest.raises(HTTPException) as failure:
        runtime._proxy_stream(server,'generated',request(range='bytes=128-255'))
    assert failure.value.status_code==410
    cache._client.generate_presigned_url.assert_not_called()

@pytest.mark.parametrize('mode',['legacy-client','disabled','unverified'])
def test_ineligible_redirect_preserves_existing_relay(setup,monkeypatch,mode):
    cache,head,server=setup
    if mode=='disabled':monkeypatch.delenv('NEATIE_DIRECT_CACHED_AUDIO')
    if mode=='unverified':head['metadata']={}
    class RelayReached(HTTPException):
        def __init__(self):super().__init__(status_code=418,detail='fixture relay reached')
    monkeypatch.setattr(core,'schedule_cached_audio_repair',Mock(side_effect=RelayReached))
    with pytest.raises(RelayReached):
        runtime._proxy_stream(server,'generated',request(direct_cached='' if mode=='legacy-client' else '1'))

def test_pinned_live_representation_is_not_replaced_by_a_cached_redirect(setup):
    cache,_,server=setup
    with pytest.raises(HTTPException) as failure:
        runtime._proxy_stream(server,'generated',request(stream_version='a'*64))
    assert failure.value.status_code==410
    cache._client.generate_presigned_url.assert_not_called()
