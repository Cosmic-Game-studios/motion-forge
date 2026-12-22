#!/usr/bin/env python3
"""Generate game-ready animation clips and measure the resulting GLB."""
import argparse, sys, json, os, tempfile, hashlib
from pathlib import Path
from dataclasses import asdict,replace
from actions import ACTIONS
from locomotion import GAITS,Style,gait_clip
from figure import build
from glb_io import write_glb,decode_clips
from measure import mark_events,measure,violations
from hands import articulate

PRESETS={
    'natural':Style(),
    'relaxed':Style(stride=.90,tempo=.915,arms=.83,energy=.89,lean=-1.25,asymmetry=1.15),
    'athletic':Style(stride=1.025,tempo=1.07,arms=1.09,energy=1.055,lean=2.,asymmetry=.78),
    'heavy':Style(stride=.92,tempo=.88,arms=.76,energy=1.09,lean=4.,asymmetry=.88)}

RANGES={'stride':(.82,1.08),'tempo':(.78,1.20),'arms':(.65,1.18),'energy':(.84,1.13),
        'lean':(-3.,6.),'asymmetry':(0.,1.5),'cycles':(1,8),'seed':(0,999999)}

def checked_style(base,custom):
    for k,v in custom.items():
        if k not in RANGES or not RANGES[k][0]<=v<=RANGES[k][1] or (k in ('cycles','seed') and type(v)!=int):
            raise ValueError(f'Stilparameter {k} ungültig: {v!r}')
    return replace(base,**custom)

def at_speed(gait,style,fps,speed):
    """Match average root travel exactly on the requested frame grid."""
    if gait not in GAITS or type(speed) not in (int,float) or not 0.<speed<100.:
        raise ValueError('Ein positives Tempo in m/s und genau eine Gangart angeben.')
    import math
    g=GAITS[gait]
    nominal=g.frames*fps/60
    viable=[]
    for count in range(math.ceil(nominal/RANGES['tempo'][1]-1.e-9),int(nominal/RANGES['tempo'][0]+1.e-9)+1):
        stride=speed*count/(fps*g.distance)
        tempo=nominal/count
        if RANGES['stride'][0]<=stride<=RANGES['stride'][1]:
            effort=math.log(stride/style.stride)**2+1.23*math.log(tempo/style.tempo)**2
            viable.append((effort,stride,tempo))
    if not viable:
        raise ValueError(f'{speed:g} m/s ist bei {fps} Hz mit {gait} nicht erreichbar. Andere Gangart oder Abtastrate wählen.')
    _,stride,tempo=min(viable)
    return checked_style(style,dict(stride=stride,tempo=tempo))

def create(clips,style,fps,in_place):
    results=[]
    for key in clips:
        c=gait_clip(key,style,fps) if key in GAITS else ACTIONS[key](style,fps)
        articulate(c,style)
        if in_place: c.immobilize()
        mark_events(c)
        results.append(c)
    return results

def generate(dest,clips,style,fps=120,in_place=False,html=False,replace_existing=False,poses=None,paths=None,sequences=None,
             layers=None,only=None,speed_mps=None):
    dest=Path(dest).resolve()
    if dest.suffix.lower()!='.glb': raise ValueError('Bitte eine .glb-Datei angeben.')
    names=[dest,dest.with_suffix('.json')]
    if html: names.append(dest.with_suffix('.html'))
    for item in names:
        if item.exists() and not replace_existing:
            raise FileExistsError(f'{item} existiert bereits. Anderen Namen wählen oder --replace setzen.')
    dest.parent.mkdir(exist_ok=True,parents=True)
    if speed_mps is not None:
        if len(clips)!=1 or clips[0] not in GAITS:
            raise ValueError('--speed-mps mit genau einer Gangart über --clips verwenden.')
        style=at_speed(clips[0],style,fps,speed_mps)
    motions=create(clips,style,fps,False)
    if poses:
        from poses import load_poses
        for path in (poses if isinstance(poses,(tuple,list)) else [poses]):
            for c in load_poses(path,style,fps):
                mark_events(c)
                motions.append(c)
    if paths:
        from paths import load_paths
        for path in (paths if isinstance(paths,(tuple,list)) else [paths]):
            for c in load_paths(path,style,fps):
                mark_events(c)
                motions.append(c)
    if sequences:
        from sequence import load_sequences
        for path in (sequences if isinstance(sequences,(tuple,list)) else [sequences]):
            for c in load_sequences(path,motions):
                mark_events(c)
                motions.append(c)
    if layers:
        from layers import load_layers
        for path in (layers if isinstance(layers,(tuple,list)) else [layers]):
            for c in load_layers(path,motions,style,fps):
                mark_events(c)
                motions.append(c)
    if in_place:
        for c in motions: c.immobilize()
    if not motions or len({c.name for c in motions})!=len(motions):
        raise ValueError('Mindestens ein Clip, mit jeweils eindeutigem Namen, erforderlich.')
    if only:
        selected=[only] if isinstance(only,str) else only
        table={c.name:c for c in motions}
        if len(set(selected))!=len(selected) or set(selected)-table.keys():
            raise ValueError('--only benötigt eindeutige Clipnamen aus '+', '.join(table))
        motions=[table[k] for k in selected]
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.forge-') as tmp:
        paths=[Path(tmp)/item.name for item in names]
        write_glb(paths[0],motions,build())
        decode_clips(paths[0],motions)
        report={'version':1,'fps':fps,'samples_per_interval':4,
                'glb_sha256':hashlib.sha256(paths[0].read_bytes()).hexdigest(),
                'settings':asdict(style),'selection':list(clips),
                'clips':[measure(c) for c in motions]}
        if any(c.get('prop') for c in report['clips']):
            from props import geometries
            geometries(report)
        failures=list(violations(report))
        if failures: raise ValueError('Qualitätsprüfung fehlgeschlagen\n'+'\n'.join(failures))
        paths[1].write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,
                                      separators=(',',':')),encoding='utf-8')
        if html:
            from studio import build as studio_build
            studio_build(*paths)
        for src,target in zip(paths,names):
            os.replace(src,target)
    return report

def main(argv=None):
    p=argparse.ArgumentParser(description='Motion Forge | Prozedurale 3D-Spielanimation ohne Aufnahmen',
                              formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument('--out',type=Path,required=True,help='Ziel.glb, plus gleichnamige JSON-Datei')
    p.add_argument('--clips',choices=list(GAITS)+list(ACTIONS),nargs='+',help='Auswahl in der gewünschten Reihenfolge')
    p.add_argument('--fps',type=int,choices=[24,25,30,48,50,60,90,120],default=120,help='Abtastrate')
    p.add_argument('--in-place',action='store_true',help='Weg in JSON auslagern, Orientierung erhalten')
    p.add_argument('--html',action='store_true',help='Interaktive Offline-Vorschau einbetten')
    p.add_argument('--preset',choices=list(PRESETS),default='natural',help='Bewegungsstil der Gangarten')
    p.add_argument('--replace',action='store_true',help='Vorhandene Ausgabedateien ersetzen')
    p.add_argument('--poses',type=Path,action='append',help='Eigene Posen, Griffziele und Gesten als JSON, wiederholbar')
    p.add_argument('--paths',type=Path,action='append',help='Fußabdrücke und Höhenprofil als JSON, wiederholbar')
    p.add_argument('--sequence',type=Path,action='append',help='Bewegungsfolgen aus den ausgewählten Clips als JSON, wiederholbar')
    p.add_argument('--layers',type=Path,action='append',help='Oberkörper, Blick und Hände auf vorhandenen Bewegungen, wiederholbar')
    p.add_argument('--only',nargs='+',help='Nur die genannten AN_Clips ausgeben')
    p.add_argument('--speed-mps',type=float,help='Mittlere Geschwindigkeit einer einzelnen Gangart')
    ranges=RANGES
    for key,(a,b) in ranges.items():
        p.add_argument('--'+key,type=type(a),help=f'{key} [{a}, {b}]')
    args=p.parse_args(argv)
    custom={k:v for k,v in vars(args).items() if k in ranges and v is not None}
    for key,v in custom.items():
        if not ranges[key][0]<=v<=ranges[key][1]: p.error(f'{key} außerhalb {ranges[key]}')
    if args.speed_mps is not None and ('tempo' in custom or 'stride' in custom):
        p.error('--speed-mps bestimmt --tempo und --stride automatisch.')
    style=checked_style(PRESETS[args.preset],custom)
    clips=args.clips or ([] if args.poses or args.paths else [*GAITS,*ACTIONS])
    if len(set(clips))!=len(clips): p.error('Clips bitte nur einmal angeben.')
    try:
        report=generate(args.out,clips,style,args.fps,args.in_place,args.html,args.replace,args.poses,args.paths,args.sequence,
                        args.layers,args.only,args.speed_mps)
    except (OSError,ValueError,TypeError,KeyError) as err:
        p.error(str(err))
    print('Clip               Sekunden    m/s   Drift mm    Tiefe mm')
    for c in report['clips']:
        m=c['metrics']
        print(f"{c['name']:<20} {c['duration']:5.2f} {c['speed']:6.2f}   {m['slip_mm']:8.5f}   {m['penetration_mm']:8.5f}")
    print('OK',args.out)
    return 0

if __name__=='__main__':
    sys.exit(main())
