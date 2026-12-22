#!/usr/bin/env python3
"""Motion Forge driver. No writes to UE Content without --destination."""
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path
import forge
import face
from actions import ACTIONS
from locomotion import GAITS

HERE=Path(__file__).resolve().parent
EXAMPLES=HERE.parent/'assets'/'examples'

def check(x,msg):
    if not x: raise ValueError(msg)

def read(path):
    return Path(path).read_text(encoding='utf-8-sig')

def save(path,data):
    if path.exists(): raise FileExistsError(path)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

def find(app,path=None):
    if path is not None:
        exe=path.expanduser().resolve(strict=True)
        check(exe.is_file(),f'Kein Programm: {exe}')
        return exe
    direct=shutil.which(app)
    if direct: return Path(direct)
    pf=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))
    candidates=(sorted((pf/'Blender Foundation').glob('Blender */blender.exe'),reverse=True) if app=='blender' else
                [d/'Epic Games'/'UE_5.9'/'Engine'/'Binaries'/'Win64'/'UnrealEditor-Cmd.exe' for d in (pf,Path.home())])
    for c in candidates:
        if c.is_file(): return c
    raise FileNotFoundError(f'{app} fehlt. Pfad per --blender bzw. --editor angeben.')

def execute(root,label,cmd,env):
    print('>',label,flush=True)
    logfile=root/(label+'.log')
    with logfile.open('xb') as f:
        r=subprocess.run(list(map(str,cmd)),stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,
                         env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',**env))
    if r.returncode:
        lines=logfile.read_text(encoding='utf-8',errors='replace').splitlines()
        info=[x for x in lines if 'Error:' in x or 'Exception:' in x]
        raise RuntimeError(f'{label} fehlgeschlagen, siehe {logfile}\n'+'\n'.join((info or lines)[-14:]))

def blender(args,label,script,*options):
    app=find('blender',args.blender)
    cmd=[app,'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
         '--python',HERE/script,'--',*options]
    execute(args.out,label,cmd,{'BLENDER_USER_EXTENSIONS':str(args.out/'.blender-extensions')})

def editor(args,label,job):
    project=args.project.resolve(strict=True)
    check(project.suffix.lower()=='.uproject','--project benötigt eine .uproject-Datei.')
    app=find('UnrealEditor-Cmd',args.editor)
    path=args.out/(label+'.json')
    save(path,job)
    script=HERE/'ue_motion.py'
    cmd=[app,project,'-run=pythonscript','-script='+str(script),'-unattended','-nullrhi',
         '-NoSound','-nosplash','-nop4','-multiprocess','-NoTurnkey','-DDC-ForceMemoryCache',
         '-NoTrace','-NoShaderWorker','-NoCompile','-NoLiveCoding','-NoAssetRegistryCache',
         '-NoAnalytics','-NoLoadingScreen','-stdout','-FullStdOutLogOutput',
         '-abslog='+str(args.out/(label+'-editor.log'))]
    execute(args.out,label,cmd,{'MF_JOB':str(path)})
    result=args.out/(label+'.result.json')
    check(result.exists(),f'Kein Unreal-Prüfbericht. PythonScriptPlugin und Editorlog prüfen: {path}')
    return json.loads(read(result))

def verify_surfaces(root,glb,info,face_recipe):
    """Check actual deformed surfaces before downstream exports."""
    import importlib.util
    check(importlib.util.find_spec("numpy") is not None,"--verify benötigt NumPy.")
    tasks=[('shoes','shoe_check.py',['--substeps',4]),('hands','hand_check.py',['--elbows'])]
    if any(c.get('prop') for c in info['clips']):
        tasks.append(('props','prop_check.py',['--contacts','--substeps',2,'--touch-mm',1.]))
    if face_recipe:
        tasks.append(('face','face_check.py',['--recipe',face_recipe.resolve()]))
    reports={}
    failed=[]
    for name,file,extra in tasks:
        dest=root/(name.capitalize()+'-check.json')
        source=glb if name!='face' else root/'Face.glb'
        try:
            execute(root,'check-'+name,[sys.executable,'-B',HERE/file,source,*extra,'--json',dest],{})
            reports[name]=dict(passed=True,file=dest.name)
        except RuntimeError as err:
            reports[name]=dict(passed=False,file=dest.name if dest.is_file() else None)
            failed.append(str(err))
    issues=[]
    for clip in info['clips']:
        m=clip['metrics']
        for field in ('slip_mm','penetration_mm','contact_height_error_mm','grip_mm','wrist_mm'):
            if m.get(field,0)>1.:issues.append(f"{clip['name']} {field} = {m[field]:.4f} mm")
    save(root/'Verification.json',dict(passed=not failed and not issues,glb_sha256=info['glb_sha256'],
         reports=reports,contact_issues=issues,limit_mm=1.,rig='Aero'))
    if issues or failed:raise ValueError('Prüfung der Referenzfigur fehlgeschlagen. '+' | '.join(issues+failed))

def library_examples(extended=True):
    """Keep the original demo names and add the reproducible compositing takes."""
    names=['contacts','signals']
    if extended:names+=['cadence','interaction','interaction_custom','interaction_panel']
    def files(keys):return [EXAMPLES/(key+'.json') for key in keys]
    routes=['stairs','curve','descent','side','turn','crossing','threshold']
    return dict(poses=files(names),paths=files(['paths_'+key for key in routes] if extended else []),
        sequences=files(['sequence','sequence_routes','sequence_greet'] if extended else []),
        layers=files(['summit','interaction_stairs'] if extended else []))

def parser():
    p=argparse.ArgumentParser(description='Motion Forge | Von der Pose bis zum geprüften Take')
    p.add_argument('--out',required=True,type=Path,help='Neuer oder leerer Ausgabeordner')
    p.add_argument('--clips',nargs='+',choices=[*GAITS,*ACTIONS])
    p.add_argument('--poses',type=Path,action='append',help='Zusätzliche Körper- und Handspuren, wiederholbar')
    p.add_argument('--paths',type=Path,action='append',help='Fußabdrücke und Gelände als JSON, wiederholbar')
    p.add_argument('--sequence',type=Path,action='append',help='Übergänge aus den ausgewählten Clips als JSON, wiederholbar')
    p.add_argument('--layers',type=Path,action='append',help='Oberkörper und Gesten auf vorhandenen Clips')
    p.add_argument('--only',nargs='+',help='Nur die genannten AN_Clips ausgeben')
    p.add_argument('--speed-mps',type=float,help='Mittlere Geschwindigkeit einer einzelnen Gangart')
    p.add_argument('--demo',action='store_true',help='Alle Standardclips, Griff- und Interaktionsbeispiele')
    p.add_argument('--library',action='store_true',help='Erweiterte Bibliothek inklusive Richtungswechsel, Stufen und Handwechsel')
    p.add_argument('--fps',type=int,choices=[24,25,30,48,50,60,90,120],default=120)
    p.add_argument('--preset',choices=list(forge.PRESETS),default='natural')
    for key,(a,b) in forge.RANGES.items(): p.add_argument('--'+key,type=type(a),help=f'{a} bis {b}')
    p.add_argument('--in-place',action='store_true')
    p.add_argument('--target',type=Path,help='Eigene FBX, GLB oder .blend mit FK-Skelett')
    p.add_argument('--mapping',type=Path)
    p.add_argument('--feet',type=Path)
    p.add_argument('--armature')
    p.add_argument('--inspect',action='store_true',help='Nur Inventar der Zielfigur')
    p.add_argument('--no-grip-fit',action='store_true',help='Übertragung mit den ursprünglichen Griffwinkeln')
    p.add_argument('--strict-contacts',action='store_true',help='Bei offenen Zielkontakten vor dem FBX-Export abbrechen')
    p.add_argument('--contact-limit-mm',type=float,help='Toleranz für Kontakte am Zielrig')
    p.add_argument('--blend',action='store_true',help='Blender-Datei mit allen Aktionen')
    p.add_argument('--blender',type=Path)
    p.add_argument('--subframes',type=int,choices=[1,2,4,8],default=2)
    p.add_argument('--fbx',action='store_true',help='Zusätzliche UE-FBX-Dateien')
    p.add_argument('--with-model',action='store_true',help='Bei externer --target-Datei das Zielmesh mitliefern')
    p.add_argument('--face',type=Path,help='Spuren für die Mimik')
    p.add_argument('--verify',action='store_true',help='Zusätzlich verformte Referenzgeometrie prüfen (NumPy, für Mimik auch Node.js)')
    p.add_argument('--face-glb',action='store_true',help='Animierte Büste als Face.glb erzeugen (Node.js)')
    p.add_argument('--video',action='store_true',help='Alle ausgegebenen Körperclips als lokalen MP4-Film prüfen und speichern')
    p.add_argument('--angle',type=float,help='Kamerawinkel des Films in Grad')
    p.add_argument('--rate',type=float,default=1.,help='Abspielfaktor des Films, z. B. 0.5')
    p.add_argument('--face-mesh',help='Eigenes UE-Mesh für die Mimik, auch vom Körper getrennt')
    p.add_argument('--head-bone',help='Name des Kopfknochens für die Gesichtsanimation')
    p.add_argument('--curve-map',type=Path,help='Abbildung von Gesichtskanälen auf Morph-Namen')
    p.add_argument('--project',type=Path)
    p.add_argument('--editor',type=Path)
    p.add_argument('--ue-mesh',help='Vorhandenes UE-Mesh als Retarget-Ziel, /Game/.../SK_Name')
    p.add_argument('--destination',help='Nur damit in UE importieren. Neuer Paketpfad /Game/.../Take01')
    p.add_argument('--root-motion',action='store_true',help='Root Motion in neu importierten UE-Sequenzen einschalten')
    return p

def run(a):
    root=a.out=a.out.resolve()
    check(not root.exists() or (root.is_dir() and not any(root.iterdir())),'Neuen oder leeren Ausgabeordner wählen.')
    if a.ue_mesh or a.destination or a.face_mesh: check(a.project,'Unreal-Pfad benötigt --project.')
    if a.destination: check(re.fullmatch('/Game(/[A-Za-z0-9_]+)+',a.destination),'Ungültiges /Game-Ziel.')
    if a.ue_mesh: check(not a.target and not a.with_model,'UE-Ziel bringt sein eigenes Modell mit.')
    if a.inspect: check(a.ue_mesh or a.target,'--inspect benötigt --ue-mesh oder --target.')
    if a.target and a.destination: check(a.with_model,'Für neues UE-Skelett --with-model angeben. Sonst --ue-mesh verwenden.')
    if a.head_bone or a.curve_map or a.face_mesh or a.face_glb: check(a.face,'--face fehlt.')
    check(a.video or (a.angle is None and a.rate==1.),'--angle und --rate benötigen --video.')
    check(0.<a.rate<=10. and (a.angle is None or -360.<=a.angle<=360.),'Kamera- oder Geschwindigkeitswert ungültig.')
    check(sum(map(bool,(a.demo,a.library,a.clips)))<=1,'Entweder --demo, --library oder --clips angeben.')
    check(not (a.root_motion and a.in_place),'In-Place lagert den Weg aus.')
    check(a.target or a.ue_mesh or not(a.mapping or a.feet or a.armature or a.no_grip_fit or a.strict_contacts or a.contact_limit_mm is not None),'Rig-Optionen erfordern ein Zielmodell.')
    check(a.contact_limit_mm is None or 0.<a.contact_limit_mm<float('inf'),'Kontaktgrenze muss positiv und endlich sein.')
    check(a.speed_mps is None or (a.tempo is None and a.stride is None),'--speed-mps bestimmt --tempo und --stride automatisch.')
    settings=forge.checked_style(forge.PRESETS[a.preset],
                 {key:getattr(a,key) for key in forge.RANGES if getattr(a,key) is not None})
    root.mkdir(exist_ok=True,parents=True)
    if a.ue_mesh:
        editor(a,'01-extract',dict(mesh=a.ue_mesh,export_mesh='Target.fbx'))
        a.target=root/'Target.fbx'
    if a.target: a.target=a.target.resolve(strict=True)
    rig=[]
    if a.armature: rig+=['--armature',a.armature]
    if a.mapping: rig+=['--mapping',a.mapping.resolve(strict=True)]
    if a.inspect:
        inventory=root/'Inventory.json'
        blender(a,'02-inventory','to_blender.py',a.target,inventory,'--inspect',*rig)
        info=json.loads(read(inventory))
        check(info['fk_checks_passed'],'Rig prüfen: '+' | '.join(info['issues']))
        print(inventory)
        return
    specs=library_examples(a.library) if a.library or a.demo else {}
    for key,extra in (('poses',a.poses),('paths',a.paths),('sequences',a.sequence),('layers',a.layers)):
        specs.setdefault(key,[]).extend(extra or [])
    clips=a.clips or ([*GAITS,*ACTIONS] if a.demo or a.library else [] if specs['poses'] or specs['paths'] else ['walk','run','idle'])
    glb=root/'Motion.glb'
    info=forge.generate(glb,clips,settings,a.fps,a.in_place,True,False,**specs,only=a.only,speed_mps=a.speed_mps)
    print('GLB und Studio erstellt:',len(info['clips']),'Clips',flush=True)
    if a.face: face.generate(a.face,root/'Face.json',a.fps,True)
    if a.face and (a.face_glb or a.verify):
        node=shutil.which("node")
        check(node is not None,'Für die animierte GLB-Büste wird Node.js benötigt.')
        execute(root,'face-glb',[node,HERE/'face_glb.cjs',root/'Face.json',root/'Face.glb'],{})
    is_props=any(c.get('prop') for c in info['clips'])
    if a.verify:verify_surfaces(root,glb,info,a.face)
    if a.video:
        movie=[sys.executable,'-B',HERE/'film'/'film.py',glb,root/'Preview.mp4',
               '--all','--fps',60,'--rate',a.rate,'--verify','--samples',8,'--preset','fast']
        if a.angle is not None:movie+=['--angle',a.angle]
        execute(root,'preview',movie,{})
    if a.blend or a.target:
        bake=['--report',root/'Bake.json','--subframes',a.subframes]
        if a.target: bake+=['--target',a.target,*rig]
        if a.no_grip_fit: bake+=['--no-grip-fit']
        if a.strict_contacts: bake+=['--strict-contacts']
        if a.contact_limit_mm is not None:bake+=['--contact-limit-mm',a.contact_limit_mm]
        if a.feet: bake+=['--feet',a.feet.resolve(strict=True)]
        if a.target or a.blend: bake+=['--check-mesh']
        blender(a,'03-bake','to_blender.py',glb,root/'Motion.blend',*bake)
    if a.fbx or a.destination:
        opts=[]
        if a.target:
            if a.with_model: opts+=['--with-model']
            if a.target.suffix.lower()=='.fbx': opts+=['--verify-target',a.target]
        blender(a,'04-fbx','to_fbx.py',root/'Motion.blend' if a.target else glb,root/'FBX','--profile','unreal',*opts)
        if is_props: blender(a,'05-props','props_fbx.py',root/'Props','--geometry',glb.with_suffix('.json'))
    if a.destination:
        job=dict(destination=a.destination,manifest='FBX/manifest.json',root_motion=a.root_motion,
                 demo_palette=not a.target)
        if a.ue_mesh: job['mesh']=a.ue_mesh
        if is_props: job['props']='Props/props.json'
        params={}
        if a.face:
            params['face']='Face.json'
            if a.head_bone: params['head_bone']=a.head_bone
            if a.curve_map: params['curve_map']=json.loads(read(a.curve_map))
            if not a.face_mesh: job.update(params)
        data=editor(a,'06-import',job)
        verify=dict(mesh=data['mesh'],verify=[v['asset'] for v in data['animations']],compressed=True)
        if not a.target: verify.update(compare_aero='Motion.glb')
        if a.face_mesh:
            face_out=editor(a,'07-face',dict(mesh=a.face_mesh,destination=a.destination+'/Face',**params))
            editor(a,'07-face-reload',dict(mesh=a.face_mesh,verify=[v['asset'] for v in face_out['animations']],
                     compare_face='Face.json',curve_map=params.get('curve_map',{}),compressed=True))
        elif a.face:
            verify.update(compare_face='Face.json',curve_map=params.get('curve_map',{}))
        reopen=editor(a,'08-reload',verify)
        check(len(reopen['animations'])==len(data['animations']),'Unvollständiger Rückimport.')
        if is_props:
            fit=['--retarget-report',root/'Bake.json'] if a.target else []
            blender(a,'09-sockets','props_fbx.py',root/'Props','--motion',glb,'--reference',
                    root/'06-import.result.json',*fit,'--replace')
    print('Fertig',root)

if __name__=='__main__':
    p=parser()
    try: run(p.parse_args())
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as e: p.error(str(e))
