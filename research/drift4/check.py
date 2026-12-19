"""Offline report links and per-request provenance checks."""
from bench import *
import re,csv
def check():
    for doc in ['REPORT.md','workflow.md']:
        links=re.findall(r'\]\(([^)]+)\)',(HERE/doc).read_text('utf-8'))
        for path in links:
            if path.startswith('https://'):continue
            assert (HERE/path.split('#')[0]).exists(),path
        print(doc,len(links),'links')
    for n in range(7,11):
        assert sha(tail(n))==sha(HERE/f'p2/{n}.tail.safetensors')
        assert sha(live(n,'.raw.mp4'))==sha(HERE/f'p2/{n}.raw.mp4')
    folder=HERE/'sato'
    count=0
    for p in sorted(folder.glob('*.seams.csv')):
        for r in csv.DictReader(p.open()):
            label=r['label']
            g=read(folder/f'{label}.api.json')
            h=read(folder/f'{label}.history.json')
            assert h['status']['status_str']=='success'
            assert not (h['live_before']['jobs_in_progress'] or h['live_before']['jobs_queued'])
            assert g['328']['inputs']['prompt']==request(1)['prompt']+(' <Video 1>' if label.startswith(('ref','dual')) else '')
            assert g['343']['inputs']['seed']==43
            out=HERE/'comfy_lab/output'
            assert sha(out.parent/'input'/g['264']['inputs']['file'])==r['source_hash']
            assert sha(out/'h3_latents'/h['outputs']['355']['text'][0])==r['latent_hash']
            for k,m in [('373','raw_hash'),('374','out_hash')]:
                assert sha(out/h['outputs'][k]['images'][0]['filename'])==r[m]
            count+=1
    assert count==len(list(folder.glob('*.history.json')))
    print(count,'ComfyUI requests verified')
if __name__=='__main__':check()
