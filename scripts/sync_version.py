"""Copy the release identifier to both offline badges without changing line endings."""
from pathlib import Path
import re
import sys

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.version import VERSION


def sync(directory):
    if not re.fullmatch(r'\d+(?:\.\d+){3}', VERSION):
        raise ValueError('Expected four decimal version components')
    for name in ('index.html', 'v2.html'):
        path = directory / name
        source = path.read_bytes()
        result, count = re.subn(rb'(id="appVersion"[^>]*>)v[\d.]+',
                                rb'\g<1>v' + VERSION.encode('ascii'), source)
        if count != 1:
            raise ValueError(f'Expected one version badge in {name}')
        if source != result:
            path.write_bytes(result)


if __name__ == '__main__':
    sync(Path(__file__).resolve().parents[1] / 'static')
