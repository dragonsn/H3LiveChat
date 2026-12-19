"""Rebuild tables and preview, then cross-check compressed video. Run after watch.py exits."""
import sys,subprocess
from check import W,clean_headers
def invoke(script,*args):
    print('>>>',script,args,flush=True)
    subprocess.run([sys.executable,'-B','-u',str(W/(script+'.py')),*args],check=True)
if __name__=='__main__':
    clean_headers()
    invoke('tables','transfer','scan')
    invoke('diagnostics')
    invoke('rejoin')
    invoke('publish',*sys.argv[1:])
    invoke('compare',*sys.argv[1:])
    invoke('check',*sys.argv[1:])
