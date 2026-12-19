"""Run from an x64 VS developer shell. CPU-only test of actual Tela I/O and grid functions."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'tools/tela-source/v0.5.19/native'
CUDA = Path(os.environ['CUDA_PATH'])


def function(text, prefix):
    start = text.index(prefix)
    return text[start:text.index('\n}', start)+2] + '\n'


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    native = tmp/'native'
    for folder in ['src','apps/tela','include']:
        shutil.copytree(SRC/folder, native/folder)
    tela = Path(os.environ.get('TELA_REPO', ROOT.parent/'tela')).resolve()
    delta = (tela/'patches/latent-handoff-tela.patch').read_bytes().replace(b'\r\n', b'\n')
    subprocess.run(['git','-c','core.autocrlf=false','apply','--no-index','-'],
                   input=delta,cwd=tmp,check=True)
    h3 = native/'src/models/h3'
    vae = (h3/'video_vae.cpp').read_text('utf8')
    grid = (h3/'geometry.cpp').read_text('utf8')
    paint = (h3/'pipeline/inpaint.cpp').read_text('utf8')
    # Select the original functions verbatim, excluding unrelated CUDA entry points.
    host = paint[:paint.index('void check_canvas_options')] + '}\nnamespace h3::vae {\n'
    host += ''.join(line+'\n' for line in vae.splitlines() if line.startswith(
        ('constexpr int k_frame_pre_padding =', 'constexpr int k_tokens_chunk_size =',
         'constexpr int k_token_overlap =', 'constexpr int k_chunk_dec =')))
    host += vae[vae.index('std::pair<int, int> decode_temporal_chunks'):vae.index('struct DecodePlan {')]
    host += function(vae, 'int Decoder::output_frames(') + '}\nnamespace h3::engine {\n'
    host += function(grid, 'int latent_frames(') + function(grid, 'int round_up_frames(') + '}\n'
    test = (ROOT/'scripts/test_latent_native.cpp').read_text('utf8')
    (native/'smoke.cpp').write_text(test.replace('#include "models/h3/pipeline/inpaint.cpp"',host),encoding='utf8')
    subprocess.run(['cl','/nologo','/utf-8','/EHsc','/std:c++20','/O1','/MT','/Gy','/DNOMINMAX',
                    '/DWIN32_LEAN_AND_MEAN','/Isrc','/Iinclude','/Iapps/tela','/I'+str(SRC/'third_party'),
                    '/I'+str(CUDA/'include'),'smoke.cpp','src/core/safetensors.cpp','src/core/check.cpp',
                    'src/core/os/fs.cpp','src/core/os/proc.cpp','src/core/os/mem.cpp',
                    '/link','/OPT:REF','/LIBPATH:'+str(CUDA/'lib/x64'),'cudart_static.lib','shell32.lib'],
                   cwd=native,check=True)
    subprocess.run([native/'smoke.exe'],cwd=native,check=True)
