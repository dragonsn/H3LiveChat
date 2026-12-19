"""Create a project-local smaller text model; never modify source weights."""
import hashlib, json, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path('D:/AI/models/LLM/Qwen3VL-8B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf')
TARGET = ROOT / 'runtime/models/qwen8b-requant-Q4_K_M.gguf'
SOURCE_SHA = '0447bbaea9f2844b9ca5fa975c04d56d44a5e53deb37ae4497e46194fde508cf'
TARGET_SHA = '348fef0dae16e90a1339e7205c10935703820663baf6750c5b8bb439cfa0320f'

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while data := f.read(4*1024*1024): h.update(data)
    return h.hexdigest()

if __name__ == '__main__':
    if not TARGET.exists():
        if sha(SOURCE) != SOURCE_SHA: raise RuntimeError('Source model differs from measured version')
        with (ROOT/'runtime/llm-quantize.log').open('wb') as log:
            subprocess.run([str(ROOT/'tools/llama/llama-quantize.exe'), '--allow-requantize',
                '--leave-output-tensor', str(SOURCE), str(TARGET), 'Q4_K_M', '8'],
                stdout=log, stderr=subprocess.STDOUT, check=True)
    if sha(TARGET) != TARGET_SHA: raise RuntimeError('Quantized model checksum mismatch; not enabling it')
    TARGET.with_suffix('.source.json').write_text(json.dumps({
        'source':str(SOURCE),'source_sha256':SOURCE_SHA,'target_sha256':TARGET_SHA,
        'target_bytes':TARGET.stat().st_size,'quantizer':'llama.cpp b13171',
        'flags':['--allow-requantize','--leave-output-tensor','Q4_K_M','8'],
        'quality_caveat':'Q6 to Q4 requantization, not original F16 quantization; output tensor preserved.'
    },indent=2),encoding='utf-8')
    print('Verified',TARGET)
