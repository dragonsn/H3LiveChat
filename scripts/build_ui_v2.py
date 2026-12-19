"""Assemble the standalone call layout from the deployed v1 client's markup."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'ui/v2'
LIVE = ROOT / 'releases/latent-20261214-live'


def patched(release, name, *files):
    """Apply checked deltas to disposable copies only, never to v1 files."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = [Path(tmp)/file for file in files]
        for file, path in zip(files, paths):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((release/file).read_bytes().replace(b'\r\n', b'\n'))
        patch = Path(tmp) / (name+'.patch')
        patch.write_bytes((UI/patch.name).read_bytes().replace(b'\r\n', b'\n'))
        subprocess.run(['git','-c','core.autocrlf=false','apply','--no-index',
                        '--whitespace=nowarn',str(patch)],cwd=tmp,check=True)
        return [path.read_text('utf8') for path in paths]


def build(release):
    html, client = patched(release,'client','static/index.html','static/app.js')
    mic = (UI / 'microphone.js').read_text('utf8')
    client = client.replace('// INCLUDE_V2_MICROPHONE', mic)
    html, count = re.subn(r'<script type="module" src="/static/app\.js[^"]*"></script>',
                          lambda _: f'<script type="module">\n{client}\n</script>', html)
    if count != 1 or '</script' in client or 'joinForm' in html:
        raise ValueError('Unexpected v2 module or join control')
    css = (UI / 'call.css').read_text('utf8')
    script = (UI / 'call.js').read_text('utf8')
    markup = (UI / 'overlay.html').read_text('utf8')
    # The overlay moves nodes before the deferred call module boots.
    html, n = re.subn(r'<link rel="stylesheet" href="/static/app\.css[^"]*">',
                      lambda _: f'<style>\n{css}\n</style>', html)
    if n != 1 or html.count('</body>') != 1 or 'id="engSize"' not in html:
        raise ValueError('Unexpected client template. Use the full 8870 release.')
    html = html.replace('viewport-fit=cover', 'viewport-fit=cover,interactive-widget=resizes-visual')
    return html.replace('</body>', f'{markup}\n<script>\n{script}\n</script>\n</body>')


def route(source):
    # Add one exact route. Keep / and the static allowlist byte-for-byte.
    if source.count(b"@app.get('/v2/')") == 1:
        return source
    marker = b"@app.get('/')"
    if source.count(marker) != 1 or b"@app.get('/v2/')" in source:
        raise ValueError('Unexpected routes in release')
    return source.replace(marker, b"""@app.get('/v2/')
def index_v2():
    return FileResponse(ROOT/'static/v2.html', headers={
        'Permissions-Policy': 'camera=()', 'Cache-Control': 'no-store, must-revalidate', 'Pragma': 'no-cache'})

""" + marker)


def microphone_files(voice):
    # The release has additional socket lifecycle and v2 dictation handling.
    # Replace only the shared recognizer and startup hooks.
    source = (ROOT/'app/voice.py').read_bytes()
    start = b'from .mic_asr import MicrophoneASR'
    end = b" @app.websocket('/api/sessions/{sid}/voice')"
    if start not in voice:
        start_live = b'lock=asyncio.Lock()'
    else:
        start_live = start
    voice = voice[:voice.index(start_live)] + source[source.index(start):source.index(end)] + voice[voice.index(end):]
    files = {'app/voice.py': voice}
    for name in ('app/audio_input.py', 'app/mic_asr.py'):
        files[name] = (ROOT/name).read_bytes()
    for name, data in files.items():
        compile(data, name, 'exec')
    return files


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--mic-asr', action='store_true')
    parser.add_argument('stage', type=Path, help='isolated output directory')
    args = parser.parse_args()
    if args.stage.resolve() == LIVE.resolve():
        parser.error('Use deploy_ui_v2.ps1 for the live release')
    html = build(LIVE)
    server = route((LIVE / 'app/server.py').read_bytes())
    compile(server, 'server.py', 'exec')
    voice = (LIVE/'app/voice.py').read_bytes()
    if b"ws.query_params.get('dictation')" not in voice:
        voice = patched(LIVE, 'voice', 'app/voice.py')[0].encode()
    compile(voice, 'voice.py', 'exec')
    files = {'static/v2.html': html.encode(), 'app/server.py': server, 'app/voice.py': voice}
    if args.mic_asr:
        files.update(microphone_files(voice))
    for name, data in files.items():
        path = args.stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
