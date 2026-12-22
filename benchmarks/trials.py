"""Synthesize six predetermined speeds without reading any reference data."""
from pathlib import Path
import concurrent.futures, subprocess, sys
here=Path(__file__).resolve().parent
# (gait, desired speed, samples/stride at 120 Hz, base samples, base stride length)
CASES={'W110':('walk',1.10,144,128,1.445),'W135':('walk',1.3546875,128,128,1.445),'W160':('walk',1.60,112,128,1.445),
       'R250':('run',2.50,96,84,2.32),'R350':('run',3.50,80,84,2.32),'R450':('sprint',4.50,80,70,3.30)}
def create(root,out,cases=None):
    out.mkdir(exist_ok=True,parents=True)
    if any(out.iterdir()):raise FileExistsError('Choose an empty directory for the six new test clips.')
    def one(name):
        g,v,count,n,d=CASES[name]
        path=out/(name+'.glb')
        cmd=[sys.executable,'-B',str(root/'scripts'/'forge.py'),'--clips',g,'--out',str(path),'--fps','120','--cycles','4',
             '--stride',str(v*count/120/d),'--tempo',str(n/count)]
        r=subprocess.run(cmd,capture_output=True,encoding='utf-8',errors='replace')
        if r.returncode!=0:print(name,r.stdout[-500:],r.stderr[-800:]);return False
        print(name,v,count,'OK', flush=True);return True
    with concurrent.futures.ThreadPoolExecutor(4) as ex:return all(list(ex.map(one,cases or CASES)))
if __name__=='__main__':
    root=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve()
    sys.exit(0 if create(root,out,sys.argv[3:]) else 1)
