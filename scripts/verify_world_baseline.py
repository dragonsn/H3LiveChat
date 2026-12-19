"""Compare archived ordinary calls to their pre-world hashes without an LLM or GPU."""
import asyncio
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import verify_identity
from regression_suite import ROOT, sandbox


async def main():
    expected = json.loads((ROOT/'docs/world-state/tests/no-world-sha256.json').read_bytes())
    results = {}
    with TemporaryDirectory(dir=ROOT/'runtime') as tmp:
        sandbox(Path(tmp), False)
        os.environ.update(H3_SELFTEST='1', H3_EXTERNAL_LLM='1', H3_LLM_FALLBACK_URL='')
        from app import providers, latent
        try:
            with patch.object(verify_identity, 'OUT', Path(tmp)), patch.object(sys, 'argv', [__file__, '--replay']), \
                    patch.object(latent, 'portrait_path', side_effect=lambda p: p):
                for group in dict.fromkeys(k.rsplit('/', 1)[0] for k in expected):
                    folder, label = group.split('/')
                    path = ROOT/'docs'/(group+'.json')
                    messages = [r['input'] for r in json.loads(path.read_bytes())]
                    shutil.copyfile(path, Path(tmp)/path.name)
                    with contextlib.redirect_stdout(io.StringIO()):
                        rows = await verify_identity.probe(label, messages,
                            default_language=folder=='role-style' and label!='preset')
                    for i, row in enumerate(rows, 1):
                        head = row['assembled'][0]
                        data = [row['state'], row['windows'], head['prompt'], head['audio'], row['idle_prompt']]
                        results[f'{group}/{i}'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        finally:
            await providers.close()
    changed = [k for k in results.keys() | expected.keys() if results.get(k) != expected.get(k)]
    if changed:
        raise SystemExit(f'Unexpected ordinary call changes: {changed}')
    print(f'PASS {len(results)} ordinary turns match the pre-world baseline')


if __name__ == '__main__':
    asyncio.run(main())
