"""Re-link two experimental translation units against the existing matching release objects."""
from pathlib import Path
import subprocess, re, json, hashlib
d=Path(__file__).resolve().parent
root=d.parents[1]
b=root/'tools/live-1214/build'
assert hashlib.sha256((b/'tela.exe').read_bytes()).digest()==hashlib.sha256((root/'releases/latent-20261214-live/bin/tela.exe').read_bytes()).digest()
out=d/'bin'
out.mkdir(exist_ok=True)
cmds=['@echo off',r'call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" -vcvars_ver=14.38 || exit /b 1']
for entry in json.loads((b/'compile_commands.json').read_bytes()):
    s=Path(entry['file'])
    if not s.as_posix().endswith(('h3/pipeline/inpaint.cpp','serve/http.cpp')):continue
    src=s.read_text()
    if s.stem=='inpaint':
        assert 'const int keep = it->second' in src
        src=re.sub('const int keep = it->second.*?;', 'const int keep = '+''.join(f'it->second == "{n}" ? {n} : ' for n in [2,4,7,12,17,27,37])+'0;',src)
    else:
        assert 'constexpr int keep = 7;' in src
        src=src.replace('constexpr int keep = 7;', 'const int keep = ospec.t;')
        src=src.replace('const int keep = ospec.t;', '').replace('const size_t hw = size_t(h) * w;', 'const int keep = t;\n    const size_t hw = size_t(h) * w;')
        assert 'const int keep = t;' in src
    (out/s.name).write_text(src)
    cmds.append(entry['command'].split('/Fo')[0]+f'/Fo{s.stem}.obj -c {s.name} || exit /b 1')
ninja=(b/'build.ninja').read_text().split('build tela.exe: ')[1]
objs=[str(b/i) for i in ninja.split(' | ')[0].split()[1:] if not i.endswith('http.cpp.obj')]
libs=ninja.split('LINK_LIBRARIES = ')[1].splitlines()[0]
cmds.append(f'link /nologo /out:tela.exe /machine:x64 /INCREMENTAL:NO /subsystem:console /libpath:{b} /libpath:D:\\proj\\nv\\lib\\x64 inpaint.obj http.obj ' + ' '.join(objs)+' '+libs)
(out/'build.cmd').write_text('\n'.join(cmds))
subprocess.run(['cmd','/c','build.cmd'],cwd=out,check=True)

