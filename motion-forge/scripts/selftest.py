#!/usr/bin/env python3
"""Check body generation, facial curve contracts, and the standalone viewer."""
import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path
import forge
import face

EXAMPLES = Path(__file__).resolve().parents[1] / 'assets' / 'examples'
RATES = (120, 60, 30, 24, 25, 48, 50, 90)

def require(condition, msg):
    if not condition:
        raise ValueError(msg)

def check_rate(path, hz, complete):
    import pipeline
    ids = list(forge.GAITS) + list(forge.ACTIONS) if complete else [
        'walk', 'run', 'opposition', 'aerial', 'trick', 'floorwork']
    specs = pipeline.library_examples(complete)
    glb = path / f'Body{hz}.glb'
    html = hz == 120 or not complete
    report = forge.generate(glb, ids, forge.PRESETS['natural'], hz, html=html, **specs)
    require(hashlib.sha256(glb.read_bytes()).hexdigest() == report['glb_sha256'], 'GLB hash')
    clips = report['clips']
    require(len(clips)==len(ids)+(22 if complete else 5), 'Clip count')
    if complete:
        names={c['name'] for c in clips}
        require({'AN_Bend','AN_Cadence','AN_Summit','AN_PaceChange','AN_Transfer',
                 'AN_CarryCell','AN_PivotJump','AN_GreetAndRun','AN_ThreeSteps','AN_StairsCell','AN_Panel',
                 'AN_Curb','AN_CurvedWalk','AN_AutoDown','AN_Sidestep','AN_AutoRail','AN_TurnAndGo'}<=names,'Missing library clip')
    require(len({c['name'] for c in clips}) == len(clips), 'Repeated name')
    require(len([c for c in clips if 'grip_mm' in c['metrics']]) >= 3, 'Missing contacts')
    for c in clips:
        require(c['frames']==round(c['duration']*hz)+1, c['name']+' frame count')
        require(len(c['trajectory'])==c['frames'], c['name']+' trajectory')
        require(c.get('unreachable_mm',0)<.1, c['name']+' unreachable')
    dst = path / f'Face{hz}.json'
    facial = face.generate(EXAMPLES / 'acting.json', dst, hz, html)
    require(len(facial['clips'])==3, 'Facial clips')
    for clip in facial['clips']:
        require(len(clip['curves'])>0, 'No active expression')
        for line in clip['curves'].values():
            require(len(line)==round(clip['duration']*hz)+1, 'Facial frames')
            require(all(math.isfinite(x) and 0<=x<=1 for x in line), 'Invalid facial value')
    if html:
        for target in (glb,dst):
            view = target.with_suffix('.html')
            require(view.is_file() and view.stat().st_size>10000, 'Missing viewer')
        try:
            forge.generate(glb, ['walk'], forge.PRESETS['natural'], hz)
        except FileExistsError:
            pass
        else:
            raise ValueError('Overwrite protection')
    print(f'{hz:3d} Hz   {len(clips)} body   3 face   {sum(c["frames"] for c in clips)} keys   OK',flush=True)
    return dict(fps=hz,clips=[dict(name=c['name'],frames=c['frames'],metrics=c['metrics']) for c in clips])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--matrix',action='store_true',help='Run the full library at all eight rates')
    parser.add_argument('--report',type=Path,help='Save numbers in a fresh JSON file')
    parser.add_argument('--work',type=Path,help='Existing writable parent for temporary files')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='motion-forge-test-',dir=args.work) as tmp:
        checks=[check_rate(Path(tmp),hz,args.matrix) for hz in (RATES if args.matrix else (60,))]
        if args.report:
            with args.report.open('x',encoding='utf-8') as out:
                json.dump(checks,out,ensure_ascii=False,allow_nan=False,indent=2)

if __name__=='__main__':
    main()
