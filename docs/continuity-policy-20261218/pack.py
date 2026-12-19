from pathlib import Path
from hashlib import sha256
from difflib import unified_diff
import sys,json
w,d=map(Path,sys.argv[1:])
manifest={'before':{},'after':{}}
patch=[]
for f in ['app/director.py', 'app/conversation.py', 'app/dialogue.py', 'app/playout.py', 'app/idle.py', 'app/native_worker.py', 'app/server.py', 'static/app.js', 'static/index.html', 'static/player.js', 'static/v2.html']:
    a,b=[(w/k/f).read_bytes() for k in ['before','test']]
    assert a!=b
    for name,data in [('before',a),('after',b)]:manifest[name][f]=sha256(data).hexdigest()
    patch.extend(unified_diff(a.decode().splitlines(True),b.decode().splitlines(True),'a/'+f,'b/'+f))
(d/'release.patch').write_bytes(''.join(patch).encode())
(d/'manifest.json').write_text(json.dumps(manifest,indent=2))
