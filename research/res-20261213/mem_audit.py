"""Offline only. Read safetensors headers and historical logs. No inference or HTTP."""
from pathlib import Path
from collections import Counter, defaultdict
from hashlib import sha256
from statistics import median
from itertools import islice
import csv
import json
import re

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
MODELS = Path("D:/AI/models")
LOG = ROOT / "runtime/tela.stderr.log"
END = 13234   # fixed log boundary for this report
EXPECTED_LOG_SHA256 = "b68b9769c65912fb4ffa5b6bd147ca7f69492b4c218c60068b33a484f4d71998"
FILES = {
    "dit": MODELS / "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "w4a4_cache": Path.home() / ".cache/h3/w4a4/1ea0734ea6604af6.safetensors",
    "text": ROOT / "runtime/models/qwen32-int4.safetensors",
    "video_enc": MODELS / "vae/minimax_h3_video_vae_fp16.safetensors",
    "video_dec": MODELS / "vae/minimax_h3_video_vae_int8_convrot.safetensors",
    "audio": MODELS / "vae/minimax_h3_audio_vae_fp32.safetensors",
    "lora4": MODELS / "loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
    "lora8_candidate": MODELS / "loras/h3/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
}


def weights(path):
    size = path.stat().st_size
    with path.open("rb") as f:
        n = int.from_bytes(f.read(8), 'little')
        assert 0 < n <= min(100_000_000, size-8)
        raw = f.read(n)
    data = json.loads(raw)
    data.pop('__metadata__', None)
    counts = Counter()
    ranges = []
    for value in data.values():
        a, b = value['data_offsets']
        assert 0 <= a <= b <= size - n - 8
        ranges.append((a, b))
        counts[value['dtype']] += b-a
    cursor = 0
    for a, b in sorted(ranges):
        assert cursor == a
        cursor = b
    assert cursor == size-n-8
    return dict(path=str(path), size_B=size, file_GiB=round(size/2**30, 4),
                tensor_count=len(data), dtype_B=dict(counts), header_sha256=sha256(raw).hexdigest())


def save_csv(name, rows):
    with (OUT/name).open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def geometry():
    # Algebra from Tela v0.5.19. Only the target video component is counted.
    for w,h in [(320,512), (384,640), (448,640), (512,640)]:
        for requested in (100, 124):
            native = requested + (5-requested) % 17
            t = 2 + 5*((native-5)//17)
            tiles = lambda length, ov: (length-ov+255-ov)//(256-ov)
            yield dict(width=w, height=h, request=requested, native=native, video_t=t,
                       target_tokens=t*(w//32)*(h//32), extra_tokens_per_key=(w//32)*(h//32),
                       one_f32_latent_MiB=t*w*h*24*4/256/2**20,
                       enc_tiles=tiles(w,64)*tiles(h,64), dec_tiles=tiles(w,32)*tiles(h,32))


def scan(lines):
    # If a block has no explicit schedule, retain it with steps=0 (unknown).
    sched = steps = 0
    encoding = cache = render = None
    for i, line in enumerate(lines, 1):
        if line.startswith("schedule source="):
            sched = i
            steps = int(re.search(r"\bsteps=(\d+)", line)[1])
            encoding = None
            cache = None
            render = None
        if line.startswith("text_encoder "):
            encoding = line.split()[1]
        if line.startswith("cache prompt="):
            cache = line.split()[1]
        if line.startswith("render "):
            render = re.search(r"([0-9.]+) s at ([0-9.]+) MP", line)
        if line.startswith("[tela:perf] qkv_chunk="):
            assert render and cache
            mode = text_mode(cache, encoding)
            yield dict(schedule_line=sched, perf_line=i, steps=steps, duration_s=render[1],
                       rounded_MP=render[2], text_mode=mode, **perf_fields(line))
            sched = steps = 0
            encoding = cache = render = None


def text_mode(cache, encoding):
    if cache == "prompt=hit":
        assert not encoding
        return "L1"
    assert cache == "prompt=miss"
    return {"prompt_cache=hit":"L2", "prefix=hit":"KV", "prefix=miss":"full"}[encoding]


def perf_fields(line):
    fields = dict(re.findall(r"\b(\w+)=([^ ,\n]+)", line))
    return dict(text_evictions=int(fields["text_evictions"]), heap_parks=int(fields["heap_parks"]),
                streamed=int(fields["streamed_blocks"].split('/')[0]), overlap=fields["overlap_encode"],
                graph=fields['cuda_graph'], plan_MiB=int(fields["peak_mib"]),
                **{k+'_s':float(fields[k].rstrip('s')) for k in ('enc','dit','vae','total')})


def archived():
    # One log per separately recorded probe. Do not count other jobs in tela-full.log.
    for tag in ("int8","resident-int8","w4a4","text-w4a8","final"):
        folder = ROOT / "evidence/optimization" / tag
        status = json.loads((folder/"health-before.json").read_bytes())
        assert status["version"] == "0.5.19" and status["gpu"] == "RTX 4090"
        jobs = json.loads((folder/"results.json").read_bytes())
        assert len(jobs) == 8
        for job in jobs:
            p = job["request"]
            j = job["result"]["job"]
            assert p["size"] == j["size"] == "512x320" and j["frames"] == p["frames"] == 124
            assert p["steps"] == 4 and p["cfg"] == 1 and j["status"] == "completed"
            lines = (folder/(job["name"]+".log")).read_text(encoding="utf-8").splitlines()
            (idx, line), = [(i,s) for i,s in enumerate(lines,1) if s.startswith("[tela:perf] qkv_chunk=")]
            cache, = [s.split()[1] for s in lines if s.startswith("cache prompt=")]
            encoding = next((s.split()[1] for s in lines if s.startswith("text_encoder ")),None)
            yield dict(tag=tag, name=job["name"], perf_line=idx, dual=job["dual"], sound=job["sound"],
                       text_file=Path(next(s.split("=",1)[1].split(" [")[0] for s in lines
                                           if s.startswith("model text_encoder="))).name,
                       cache_hit=j["tela"]["cache_hit"], text_mode=text_mode(cache,encoding),
                       wall_ms=j["tela"]["wall_ms"], **perf_fields(line))


def group_stats(rows, keys):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    result = []
    for key, chunk in sorted(groups.items()):
        result.append(dict(zip(keys,key)) | dict(
            n=len(chunk), modes=dict(Counter(x['text_mode'] for x in chunk)),
            n_evicted=sum(x['text_evictions']>0 for x in chunk),
            n_parked=sum(x['heap_parks']>0 for x in chunk),
            n_overlapped=sum(x['overlap']=='ON' for x in chunk),
            streamed=dict(Counter(x['streamed'] for x in chunk)),
            plan_MiB=dict(Counter(x['plan_MiB'] for x in chunk)),
            **{k+"_p50":round(median(x[k] for x in chunk),3) for k in
               ('enc_s','dit_s','vae_s','total_s','wall_ms') if k in chunk[0]}))
    return result


def main():
    files = {k:weights(p) for k,p in FILES.items()}
    with LOG.open('rb') as f:
        raw = list(islice(f, END))
    digest = sha256(b''.join(raw)).hexdigest()
    if digest != EXPECTED_LOG_SHA256:
        raise ValueError("The original log prefix is no longer available. Audit files left unchanged.")
    rows = list(scan(s.decode('utf-8').strip() for s in raw))
    history = list(archived())
    summary = dict(log=str(LOG),last_line=END,log_prefix_sha256=digest,
                   weight_files=files, overall=group_stats(rows,[]), by_text=group_stats(rows,['text_mode']),
                   by_geometry=group_stats(rows,['steps','duration_s','rounded_MP']),
                   archive=group_stats(history,['tag']))
    (OUT/"mem_summary.json").write_text(json.dumps(summary,indent=2)+'\n', encoding="utf-8")
    save_csv("mem_runtime.csv",rows)
    save_csv("mem_archive.csv",history)
    save_csv("mem_geometry.csv",list(geometry()))


if __name__ == "__main__":
    main()
