"""Sync docs/user-manual.md into the Feishu manual doc (NCoudqpx0oddbdxDqdBcg9hLnoc).

Rebuilds the doc body from the Markdown (tables -> bullets, headings -> h1/h2/h3).
Usage: python scripts/sync_user_manual_feishu.py [--dry]
Needs FEISHU_APP_ID / FEISHU_APP_SECRET in the profile .env (never commit).
"""
import re, sys, time, json, os, urllib.request, urllib.error

import json, os, sys, urllib.request, urllib.error, re

DOC = 'NCoudqpx0oddbdxDqdBcg9hLnoc'
ENV = r'C:/Users/<user>/AppData/Local/hermes/profiles/tech-worker/.env'


def _env():
    env = {}
    for line in open(ENV, encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def token():
    e = _env()
    app_id = e.get('FEISHU_APP_ID') or e.get('FEISHU_APPID')
    app_secret = e.get('FEISHU_APP_SECRET') or e.get('FEISHU_APPSECRET')
    req = urllib.request.Request(
        'https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
        data=json.dumps(dict(app_id=app_id, app_secret=app_secret)).encode(),
        headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=30))['tenant_access_token']


T = token()


def call(method, path, body=None):
    url = 'https://open.feishu.cn/open-apis' + path
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + T, 'Content-Type': 'application/json'},
                                 method=method)
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as ex:
        return {'code': -1, 'msg': ex.read().decode()[:500], 'http': ex.code}


def children(doc=DOC):
    items = []
    pt = None
    while True:
        path = f'/docx/v1/documents/{doc}/blocks/{doc}/children?page_size=100' + (f'&page_token={pt}' if pt else '')
        r = call('GET', path)
        d = r.get('data') or {}
        items += d.get('items') or []
        pt = d.get('page_token')
        if not d.get('has_more'):
            break
    return items


def btext(b):
    out = []
    for key in ('text', 'heading1', 'heading2', 'heading3', 'heading4', 'heading5', 'bullet', 'ordered', 'code', 'quote', 'todo'):
        el = b.get(key)
        if el and el.get('elements'):
            for e in el['elements']:
                if 'text_run' in e:
                    out.append(e['text_run']['content'])
    return ''.join(out)



SRC = r'D:/GITHUB/H3LiveChat/docs/user-manual.md'



def clean(s):
    s = s.strip()
    s = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', s)
    s = s.replace('**', '').replace('`', '')
    s = s.replace('｜', ' · ').strip()
    return s


def split_row(row):
    parts = [p.strip() for p in row.strip().strip('|').split('|')]
    return [clean(p) for p in parts]


def md_to_lines(path):
    lines = open(path, encoding='utf-8').read().splitlines()
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].rstrip()
        if re.fullmatch(r'\s*---+\s*', line):
            i += 1
            continue
        if line.startswith('|') and i + 1 < n and re.match(r'^\|[\s:\-|]+\|$', lines[i + 1].strip()):
            header = split_row(line)
            i += 2
            rows = []
            while i < n and lines[i].strip().startswith('|'):
                rows.append(split_row(lines[i]))
                i += 1
            for r in rows:
                if not any(r):
                    continue
                if len(r) == 2:
                    out.append('- ' + f"{r[0]}：{r[1]}")
                elif re.match(r'^T-\d+$', r[0] or ''):
                    out.append(f"- {r[0]} · {r[1]}")
                    if len(r) > 2 and r[2]:
                        out.append(f"  - 说法/操作：{r[2]}")
                    if len(r) > 3 and r[3]:
                        out.append(f"  - 预期/判据：{r[3]}")
                elif len(r) == 1:
                    out.append('- ' + r[0])
                else:
                    out.append('- ' + r[0])
                    for h, c in zip(header[1:], r[1:]):
                        if c:
                            out.append(f"  - {h}：{c}")
            continue
        if line.startswith('#'):
            mo = re.match(r'(#+)\s+(.*)', line)
            out.append(mo.group(1) + ' ' + clean(mo.group(2)))
        elif line.startswith('>'):
            t = clean(line.lstrip('> '))
            if t:
                out.append(t)
        elif line.lstrip().startswith('- '):
            indent = len(line) - len(line.lstrip())
            out.append(' ' * indent + '- ' + clean(line.lstrip()[2:]))
        elif re.match(r'^\s*\d+\.\s', line):
            out.append(clean(line))
        else:
            t = clean(line)
            if t:
                out.append(t)
        i += 1
    return out


def to_blocks(lines):
    blocks = []
    for ln in lines:
        if ln.startswith('### '):
            blocks.append({'block_type': 5, 'heading3': {'elements': [{'text_run': {'content': ln[4:]}}]}})
        elif ln.startswith('## '):
            blocks.append({'block_type': 4, 'heading2': {'elements': [{'text_run': {'content': ln[3:]}}]}})
        elif ln.startswith('# '):
            blocks.append({'block_type': 3, 'heading1': {'elements': [{'text_run': {'content': ln[2:]}}]}})
        elif ln.startswith('  - '):
            blocks.append({'block_type': 12, 'bullet': {'elements': [{'text_run': {'content': ln[4:]}}],
                                                        'style': {'indent_level': 1}}})
        elif ln.startswith('- '):
            blocks.append({'block_type': 12, 'bullet': {'elements': [{'text_run': {'content': ln[2:]}}]}})
        else:
            blocks.append({'block_type': 2, 'text': {'elements': [{'text_run': {'content': ln}}]}})
    return blocks


lines = md_to_lines(SRC)
blocks = to_blocks(lines)
print('md lines', len(lines), 'blocks', len(blocks))

if '--dry' in sys.argv:
    for l in lines[:40]:
        print(l[:100])
    sys.exit()

old = children()
print('old blocks', len(old))
if old:
    r = call('DELETE', f'/docx/v1/documents/{DOC}/blocks/{DOC}/children/batch_delete',
               {'start_index': 0, 'end_index': len(old)})
    print('delete', r.get('code'), r.get('msg'))

pos = 0
fails = 0
for i in range(0, len(blocks), 25):
    batch = blocks[i:i + 25]
    r = call('POST', f'/docx/v1/documents/{DOC}/blocks/{DOC}/children', {'children': batch, 'index': pos})
    if r.get('code') != 0:
        fails += 1
        print('append fail at', i, r.get('code'), r.get('msg'))
        time.sleep(1)
        r = call('POST', f'/docx/v1/documents/{DOC}/blocks/{DOC}/children', {'children': batch, 'index': pos})
        if r.get('code') != 0:
            print('retry failed, abort'); break
    got = len((r.get('data') or {}).get('children') or [])
    pos += got or len(batch)
    time.sleep(0.3)

new = children()
print('new blocks', len(new), 'expected', len(blocks), 'fails', fails)
hs = [(i, b['block_type'], btext(b)[:60]) for i, b in enumerate(new) if b['block_type'] in (3, 4, 5)]
for h in hs:
    print(h)
# check the new section survived
txt = '\n'.join(btext(b) for b in new)
for key in ['1.1 v2 界面说明', '对白字幕', '齿轮', 'T-37']:
    print('contains', key, key in txt)
