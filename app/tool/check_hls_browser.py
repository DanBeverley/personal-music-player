"""Local-only Chromium check for the hls_smoke.dart build. No provider requests."""
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

build = Path(__file__).resolve().parents[1] / 'build' / 'hls-smoke'


def check(browser, folder, fallback):
    page = browser.new_page()
    page.on('pageerror', lambda message: print('error', message.stack[:450], flush=True))
    calls = []

    def serve(route):
        u = urlsplit(route.request.url)
        if u.hostname != '127.0.0.1':
            return route.abort()
        name = Path(u.path).name
        if u.path == '/':
            return route.fulfill(content_type='text/html', body=(
                '<script src="/hls.light.min.js"></script><script src="/neatie-hls.js"></script>'
                '<body><script src="/flutter_bootstrap.js"></script></body>'))
        if name == 'flutter_bootstrap.js':
            script = (build / name).read_text(encoding='utf8')
            script = script[:script.rindex('_flutter.loader.load(')] + "_flutter.loader.load({config:{canvasKitBaseUrl:'/canvaskit/'}});"
            return route.fulfill(content_type='text/javascript', body=script)
        if u.path == '/assets/FontManifest.json':
            return route.fulfill(body='[]', content_type='application/json')
        if u.path.startswith('/canvaskit/'):
            return route.fulfill(path=build / u.path[1:], content_type='application/wasm' if name.endswith('wasm') else 'text/javascript')
        if name in ('main.dart.js', 'hls.light.min.js', 'neatie-hls.js'):
            return route.fulfill(path=build / name, content_type='text/javascript')
        if name.endswith('.ts') and name.startswith('part'):
            return route.fulfill(path=folder / name, content_type='video/mp2t')
        if name in ('12345678901', '12345678902'):
            if 'hls=mse' in u.query:
                calls.append('hls')
                if fallback and name == '12345678901':
                    return route.fulfill(status=204, body='')
                return route.fulfill(path=folder / 'index.m3u8', content_type='application/vnd.apple.mpegurl')
            if calls[-1] != 'aac':
                calls.append('aac')
            data = (folder / 'direct.m4a').read_bytes()
            requested = route.request.headers.get('range')
            if not requested:
                return route.fulfill(body=data, content_type='audio/mp4', headers={'Accept-Ranges': 'bytes'})
            left, right = requested.removeprefix('bytes=').split('-')
            start, end = int(left), min(int(right or len(data) - 1), len(data) - 1)
            return route.fulfill(status=206, body=data[start:end+1], content_type='audio/mp4',
                                 headers={'Accept-Ranges': 'bytes',
                                          'Content-Range': f'bytes {start}-{end}/{len(data)}'})
        return route.fulfill(status=404, body='')

    page.route('**/*', serve)
    page.goto('http://127.0.0.1/?first=12345678901&next=12345678902')
    page.wait_for_function("document.title.startsWith('{')", timeout=55000)
    result = json.loads(page.title())
    print(calls, result, flush=True)
    page.close()
    assert result.get('matches') and result.get('adopted')
    assert calls == (['hls', 'aac', 'hls'] if fallback else ['hls', 'hls'])


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    audio = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([audio, '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=30',
                    '-c:a', 'aac', '-movflags', 'faststart', 'direct.m4a'], cwd=tmp, check=True)
    subprocess.run([audio, '-v', 'error', '-i', 'direct.m4a', '-c:a', 'copy', '-f', 'hls',
                    '-hls_time', '5', '-hls_list_size', '0', '-hls_segment_filename',
                    'part%d.ts', 'index.m3u8'], cwd=tmp, check=True)
    browser = pw.chromium.launch(headless=True, args=['--autoplay-policy=no-user-gesture-required'])
    for fallback in (False, True):
        check(browser, Path(tmp), fallback)
    browser.close()
