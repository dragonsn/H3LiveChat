"""Log the executed Spark decision on block 0, keeping the original policy."""
from run import *
b=ROOT/'tools/live-7/build'
assert sha(b/'tela.exe')==sha(LIVE/'bin/tela-live7.exe')=='fb6bf923902d71793a852b929bc441a78a2ead715e3cb89709c9ec8a20e6535d'
out=TMP/'bin'
out.mkdir(exist_ok=True)
cmds=['@echo off',r'call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" -vcvars_ver=14.38 || exit /b 1']
entry=next(x for x in read(b/'compile_commands.json') if x['file'].endswith('/plan/make.cpp'))
src=Path(entry['file']).read_text()
needle='bool is_dense_step(const Settings& settings, const Position& at) {'
assert src.count(needle)==1
src=src.replace(needle,'''static bool original_dense_step(const Settings& settings, const Position& at);
bool is_dense_step(const Settings& settings, const Position& at) {
  const bool dense=original_dense_step(settings, at);
  if (at.block == 0 && at.layout)
    log("drift5", "step=" + std::to_string(at.step) + " rows=" + std::to_string(at.layout->rows)
        + " sparse_rows=" + std::to_string(spark::sparse_rows(*at.layout))
        + " min=" + std::to_string(settings.min_rows)
        + " requested=" + std::to_string(settings.variant != Variant::dense)
        + " dense=" + std::to_string(dense));
  return dense;
}
static bool original_dense_step(const Settings& settings, const Position& at) {''')
(out/'make.cpp').write_text(src)
cmds.append(entry['command'].split('/Fo')[0]+'/Fomake.obj -c make.cpp || exit /b 1')
ninja=(b/'build.ninja').read_text().split('build tela.exe: ')[1]
objs=[str(b/i) for i in ninja.split(' | ')[0].split()[1:] if not i.endswith('make.cpp.obj')]
libs=ninja.split('LINK_LIBRARIES = ')[1].splitlines()[0]
cmds.append(f'link /nologo /out:tela.exe /machine:x64 /INCREMENTAL:NO /subsystem:console /libpath:{b} /libpath:D:\\proj\\nv\\lib\\x64 make.obj '+' '.join(objs)+' '+libs)
(out/'build.cmd').write_text('\n'.join(cmds))
subprocess.run(['cmd','/c','build.cmd'],cwd=out,check=True)
print(sha(out/'tela.exe'))
