"""Editor-only UE 5.9 bridge. Set MF_JOB to an absolute UTF-8 JSON job file.

Import only into fresh package names. Author curves or per-bone adjustments on
a new asset or a duplicate. Existing animations are never edited in place.
"""
import json, os, re, math, sys
from pathlib import Path
import unreal as ue

sys.path.insert(0,str(Path(__file__).resolve().parent))
from kinematics import curve, qmul, normalized, inv

AS=ue.get_editor_subsystem(ue.EditorAssetSubsystem)
AT=ue.AssetToolsHelpers.get_asset_tools()
AP=ue.AnimPoseExtensions
AL=ue.AnimationLibrary

def require(expr,reason):
    if not expr: raise ValueError(reason)

def name(s):
    require(isinstance(s,str) and re.fullmatch('[A-Za-z][A-Za-z0-9_]*',s),f'Invalid asset name: {s}')
    return s

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def load(path,kind):
    require(AS.does_asset_exist(path),f'Asset does not exist: {path}')
    obj=AS.load_asset(path)
    require(isinstance(obj,kind),f'Unexpected asset type at {path}, expected {kind}')
    return obj

def vector(v):
    return [v.x,v.y,v.z]

def quat(q):
    return [q.x,q.y,q.z,q.w]

def ref_data(skeleton,mesh):
    pose=skeleton.get_reference_pose()
    result={}
    for n in AP.get_bone_names(pose):
        x=AP.get_bone_pose(pose,n)
        w=AP.get_bone_pose(pose,n,ue.AnimPoseSpaces.WORLD)
        result[str(n)]={'translation_cm':vector(x.translation),'quat_xyzw':quat(x.rotation),
                        'world_cm':vector(w.translation),'world_quat':quat(w.rotation)}
        if mesh: result[str(n)]['parent']=str(mesh.get_bone_parent(n))
    require(result,'Empty skeleton')
    return result

def export_mesh(mesh,target):
    require(mesh and target.suffix.lower()=='.fbx' and not target.exists(),'Need a mesh and a new FBX path')
    target.parent.mkdir(exist_ok=True,parents=True)
    task=ue.AssetExportTask()
    opts=ue.FbxExportOption()
    for k,v in {'level_of_detail':False,'collision':False,'export_morph_targets':True}.items():
        opts.set_editor_property(k,v)
    for k,v in {'object':mesh,'filename':str(target),'automated':True,'prompt':False,
                'replace_identical':False,'options':opts}.items():
        task.set_editor_property(k,v)
    require(ue.Exporter.run_asset_export_task(task) and target.is_file(),'Mesh export failed')

def import_file(src,dest,sk=None,fps=0):
    require(src.is_file() and src.suffix.lower()=='.fbx',f'Missing FBX: {src}')
    expect=dest+'/'+name(src.stem)
    require(not AS.does_asset_exist(expect),f'Existing asset: {expect}')
    task=ue.AssetImportTask()
    opt=ue.FbxImportUI()
    kind=ue.FBXImportType.FBXIT_ANIMATION if sk else ue.FBXImportType.FBXIT_SKELETAL_MESH
    settings={'automated_import_should_detect_type':False,'mesh_type_to_import':kind,
              'import_as_skeletal':True,'import_mesh':not sk,'import_textures':False,
              'import_materials':False,'import_animations':bool(sk),'create_physics_asset':False}
    for k,v in settings.items(): opt.set_editor_property(k,v)
    if not sk:
        opt.get_editor_property('skeletal_mesh_import_data').set_editor_property('import_morph_targets',True)
        if src.stem=='SK_FaceRig':
            opt.get_editor_property('skeletal_mesh_import_data').set_editor_property(
                'vertex_color_import_option',ue.VertexColorImportOption.REPLACE)
    if sk:
        opt.set_editor_property('skeleton',sk)
        opts=opt.get_editor_property('anim_sequence_import_data')
        opts.set_editor_property('custom_sample_rate',fps)
        opts.set_editor_property('add_curve_metadata_to_skeleton',False)
    for k,v in {'automated':True,'save':False,'replace_existing':False,'filename':str(src),
                'destination_path':dest,'factory':ue.FbxFactory(),'options':opt}.items():
        task.set_editor_property(k,v)
    AT.import_asset_tasks([task])
    results=task.get_objects()
    objs=[o for o in results if isinstance(o,ue.AnimSequence if sk else ue.SkeletalMesh)]
    require(len(objs)==1 and objs[0].get_path_name().split('.')[0]==expect,
            f'FBX import did not produce the expected asset {expect}: {results}')
    if not sk:
        require(objs[0].skeleton and AS.save_loaded_asset(objs[0].skeleton,False),'Missing skeleton package')
        for obj in results: require(AS.save_loaded_asset(obj,False),f'Could not save {obj}')
    return objs[0]

def import_prop(src,dest,palette=False,prop_slots=None):
    expect=dest+'/'+name(src.stem)
    require(src.is_file() and src.suffix.lower()=='.fbx',f'Missing prop FBX: {src}')
    require(not AS.does_asset_exist(expect),f'Existing prop: {expect}')
    task=ue.AssetImportTask()
    opt=ue.FbxImportUI()
    settings={'automated_import_should_detect_type':False,'mesh_type_to_import':ue.FBXImportType.FBXIT_STATIC_MESH,
              'import_as_skeletal':False,'import_mesh':True,'import_textures':False,
              'import_materials':False,'import_animations':False}
    for k,v in settings.items(): opt.set_editor_property(k,v)
    data=opt.get_editor_property('static_mesh_import_data')
    for k,v in {'combine_meshes':True,'auto_generate_collision':False}.items():
        data.set_editor_property(k,v)
    for k,v in {'automated':True,'save':False,'replace_existing':False,'filename':str(src),
                'destination_path':dest,'factory':ue.FbxFactory(),'options':opt}.items():
        task.set_editor_property(k,v)
    AT.import_asset_tasks([task])
    objs=[o for o in task.get_objects() if isinstance(o,ue.StaticMesh)]
    require(len(objs)==1 and objs[0].get_path_name().split('.')[0]==expect,'Unexpected static mesh output')
    obj=objs[0]
    require(AS.save_loaded_asset(obj,False),'Prop save failed')
    bounds=obj.get_bounding_box()
    info={'asset':obj.get_path_name(),'min_cm':vector(bounds.min),'max_cm':vector(bounds.max)}
    if palette:
        import ue_palette
        info['palette']=ue_palette.apply(obj,dest+'/Materials',prop_slots=prop_slots)
    return info

def verify(anim,skeleton,count=None,fps=None):
    require(anim.get_skeleton()==skeleton,'Animation targets the wrong skeleton')
    model=anim.data_model_interface
    n=model.get_number_of_keys()
    fr=model.get_frame_rate()
    rate=fr.numerator/fr.denominator
    require(n>1 and (count is None or n==count),f'{anim.get_name()}: expected {count} keys, found {n}')
    require(fps is None or abs(rate-fps)<1.e-5,f'Wrong rate: {rate} instead of {fps}')
    require(abs((n-1)/rate-anim.get_play_length())<.0001,'Unexpected animation duration')
    names=list(map(str,model.get_bone_track_names()))
    opts=ue.AnimPoseEvaluationOptions()
    opts.extract_root_motion=False
    opts.incorporate_root_motion_into_pose=True
    opts.should_retarget=False
    base=next(iter(AP.get_bone_names(skeleton.get_reference_pose())))
    pos=[]
    for i in [0,n//2,n-1]:
        p=anim.get_anim_pose_at_frame(i,opts)
        require(AP.is_valid(p),'Invalid pose at frame '+str(i))
        pos.append(vector(AP.get_bone_pose(p,base,ue.AnimPoseSpaces.WORLD).translation))
    return {'asset':anim.get_path_name(),'keys':n,'fps':rate,'tracks':len(names),
            'root':str(base),'root_cm':pos,'seconds':anim.get_play_length(),
            'root_motion':bool(anim.get_editor_property('enable_root_motion'))}

def add_curves(seq,channels,fps):
    n=seq.data_model_interface.get_number_of_keys()
    times=[i/fps for i in range(n)]
    for key,values in channels.items():
        require(len(values)==n and all(math.isfinite(x) for x in values),f'Invalid curve {key}')
        require(not AL.does_curve_exist(seq,key,ue.RawCurveTrackTypes.RCT_FLOAT),f'Curve already present on copy: {key}')
        AL.add_curve(seq,key)
        AL.add_float_curve_keys(seq,key,times,values)
        keys,data=AL.get_float_keys(seq,key)
        require(len(data)==n and max(abs(x-y) for x,y in zip(values,data))<.0001,f'Invalid stored curve {key}')

def resample(keys,n,fps):
    require(keys and all(isinstance(a,list) and len(a)==4 for a in keys),'Expected [seconds,pitch,yaw,roll]')
    require(all(all(type(v) in (float,int) and math.isfinite(v) for v in a) for a in keys),'Non-finite pose keys')
    require(all(a[0]<b[0] for a,b in zip(keys,keys[1:])),'Unordered pose keys')
    require(0<=keys[0][0] and keys[-1][0]<=(n-1)/fps+.0001,'Key outside the clip')
    cols=[[(row[0],row[k]) for row in keys] for k in (1,2,3)]
    if len(keys)==n and all(abs(k[0]-i/fps)<1.e-6 for i,k in enumerate(keys)):
        return [k[1:] for k in keys]
    return [[curve(col,i/fps) for col in cols] for i in range(n)]

def native(spec,sk,mesh,dest,refs):
    """Local component offsets in UE bone space, in degrees. No scale animation."""
    ident=name(spec['name'])
    require(not AS.does_asset_exist(dest+'/'+ident),'Existing asset: '+ident)
    if 'base' in spec:
        source=load(spec['base'],ue.AnimSequence)
        require(source.get_skeleton()==sk,'Base animation uses a different skeleton')
        seq=AT.duplicate_asset(ident,dest,source)
        model=seq.data_model_interface
        rate=model.get_frame_rate()
        fps=rate.numerator/rate.denominator
        n=model.get_number_of_keys()
    else:
        fps=int(spec.get('fps',60))
        require(1<=fps<=240,'Unsupported FPS')
        n=1+round(float(spec['duration'])*fps)
        require(n>=2,'A pose clip needs at least two samples')
        factory=ue.AnimSequenceFactory()
        factory.set_editor_property('target_skeleton',sk)
        if mesh: factory.set_editor_property('preview_skeletal_mesh',mesh)
        seq=AT.create_asset(ident,dest,ue.AnimSequence,factory)
    require(seq,'Creation failed: '+ident)
    controller=seq.controller
    controller.open_bracket('Motion Forge',False)
    try:
        if 'base' not in spec:
            controller.set_frame_rate(ue.FrameRate(numerator=fps,denominator=1),False)
            controller.set_number_of_frames(ue.FrameNumber(value=n-1),False)
        existing=set(map(str,seq.data_model_interface.get_bone_track_names()))
        bones=dict(spec.get('bones',{}))
        if not existing and not bones: bones[next(iter(refs))]=[[0.,0.,0.,0.]]
        for bone,keys in bones.items():
            bone=next((k for k in refs if k.casefold()==bone.casefold()),bone)
            require(bone in refs,f'Unknown skeleton bone: {bone}')
            reference=AP.get_bone_pose(sk.get_reference_pose(),bone)
            pos=[reference.translation]*n
            rot=[reference.rotation]*n
            scale=[reference.scale3d]*n
            if seq.data_model_interface.is_valid_bone_track_name(bone):
                def expand(data,default):
                    if not data: return default
                    if len(data)==1: return [data[0]]*n
                    require(len(data)==n,'Unexpected source samples')
                    return data
                pos=expand(AL.get_raw_track_position_data(seq,bone),pos)
                rot=expand(AL.get_raw_track_rotation_data(seq,bone),rot)
                scale=expand(AL.get_raw_track_scale_data(seq,bone),scale)
            else:
                require(controller.add_bone_curve(bone,False),f'Could not add {bone}')
            adjusted=[]
            for r,(pitch,yaw,roll) in zip(rot,resample(keys,n,fps)):
                offset=ue.Rotator(roll=roll,pitch=pitch,yaw=yaw).quaternion()
                delta=quat(offset)
                if spec.get('actor_axes',False):
                    # UE actor space is X forward. The imported armature may use
                    # another reference facing and arbitrary local bone axes.
                    root=next(iter(refs.values()))['world_quat']
                    basis=qmul(inv(root),refs[bone]['world_quat'])
                    delta=qmul(qmul(inv(basis),delta),basis)
                q=normalized(qmul(quat(r),delta))
                if adjusted and sum(a*b for a,b in zip(quat(adjusted[-1]),q))<0:
                    q=tuple(-x for x in q)
                adjusted.append(ue.Quat(x=q[0],y=q[1],z=q[2],w=q[3]))
            require(controller.set_bone_track_keys(bone,pos,adjusted,scale,False),f'Invalid keys for {bone}')
    finally:
        controller.close_bracket(False)
    channels=spec.get('curves',{})
    add_curves(seq,channels,fps)
    result=verify(seq,sk,n,fps)
    result['curves']=list(channels)
    require(AS.save_loaded_asset(seq,False),'Save failed for '+ident)
    return result

def run(job_file):
    path=Path(job_file).resolve()
    job=read(path)
    def local(value): return (path.parent/value).resolve()
    output=local(job.get('report',path.stem+'.result.json'))
    require(not output.exists() and output.suffix.lower()=='.json','Choose a new report filename')
    dest=job.get('destination','/Game/MotionForge')
    require(re.fullmatch('/Game(/[A-Za-z0-9_]+)+',dest),'Invalid destination')
    mesh=load(job['mesh'],ue.SkeletalMesh) if job.get('mesh') else None
    sk=load(job['skeleton'],ue.Skeleton) if job.get('skeleton') else (mesh.skeleton if mesh else None)
    require(not mesh or mesh.skeleton==sk,'Mesh and skeleton do not correspond')
    manifest_path=local(job['manifest']) if 'manifest' in job else None
    manifest=read(manifest_path) if manifest_path else {}
    clips=manifest.get('clips',{})
    if 'only' in job: clips={key:clips[key] for key in job['only']}
    staged=list(job.get('native',[]))
    if 'face' in job:
        data=read(local(job['face']))
        for f in data['clips']:
            mapping=job.get('curve_map',{})
            pairs=[(mapping.get(n,n),v) for n,v in f['curves'].items() if mapping.get(n,n)]
            require(len({k.casefold() for k,v in pairs})==len(pairs),'Face channels collide after mapping')
            channels=dict(pairs)
            spec=dict(name=f['name'],duration=f['duration'],fps=data['fps'],curves=channels)
            if job.get('head_bone'):
                spec['actor_axes']=True
                spec['bones']={job['head_bone']:[[i/data['fps'],-p,-y,r]
                                 for i,(p,y,r) in enumerate(zip(*(f['head'][a] for a in ('pitch','yaw','roll'))))]}
            staged.append(spec)
    ids=[name(k) for k in clips]+[name(s['name']) for s in staged]
    require(len(set(k.casefold() for k in ids))==len(ids),'Duplicate clip name')
    for k in ids: require(not AS.does_asset_exist(dest+'/'+k),'Asset already exists: '+k)
    palette=None
    if not sk and manifest.get('model'):
        filename=manifest_path.parent/manifest['model']['file']
        for suffix in ('','_Skeleton','_PhysicsAsset'):
            require(not AS.does_asset_exist(dest+'/'+filename.stem+suffix),'Model target already exists')
        mesh=import_file(filename,dest)
        sk=mesh.skeleton
        if job.get('demo_palette') is True:
            import ue_palette
            palette=ue_palette.apply(mesh,dest+'/Materials')
    require(sk,'Provide mesh, skeleton or manifest with a model')
    refs=ref_data(sk,mesh)
    if 'export_mesh' in job: export_mesh(mesh,local(job['export_mesh']))
    log={'version':ue.SystemLibrary.get_engine_version(),'skeleton':sk.get_path_name(),
         'mesh':mesh.get_path_name() if mesh else None,'reference':refs,'animations':[],
         'morphs':list(map(str,mesh.get_all_morph_target_names())) if mesh else []}
    if palette: log['palette']=palette
    if job.get('require_morphs'):
        missing={k.casefold() for s in staged for k in s.get('curves',{})}-{k.casefold() for k in log['morphs']}
        require(not missing,'Morph targets absent: '+str(sorted(missing)))
    if clips:
        require(manifest.get('profile')=='unreal','Expected the Unreal FBX profile')
        for n,parent in manifest['parents'].items():
            n=next((k for k in refs if k.casefold()==n.casefold()),n)
            require(n in refs,'Source/target mismatch, retarget first: '+n)
            if mesh:
                require(str(parent).casefold()==refs[n]['parent'].casefold(),'Mismatched bone parent: '+n)
        for n,entry in clips.items():
            seq=import_file(manifest_path.parent/entry['file'],dest,sk,manifest['fps'])
            seq.set_editor_property('enable_root_motion',bool(job.get('root_motion',False) and not entry.get('in_place')))
            result=verify(seq,sk,entry['samples'],manifest['fps'])
            recorded=set(str(k).casefold() for k in seq.data_model_interface.get_bone_track_names())
            absent={k.casefold() for k in manifest['parents']}-recorded
            require(not absent,'Animation missing tracks: '+str(sorted(absent)))
            require(AS.save_loaded_asset(seq,False),'Save failed: '+n)
            log['animations'].append(result)
    for spec in staged: log['animations'].append(native(spec,sk,mesh,dest,refs))
    for item in job.get('verify',[]):
        log['animations'].append(verify(load(item,ue.AnimSequence),sk))
    if job.get('props'):
        index=local(job['props'])
        log['props']=[import_prop(index.parent/entry['file'],dest,job.get('demo_palette') is True,
                                  entry.get('materials'))
                      for entry in read(index)['props']]
    if job.get('compare_aero'):
        from ue_validate import compare_aero
        log['comparison']=compare_aero(local(job['compare_aero']),log['animations'],int(job.get('verify_step',1)))
        if job.get('compressed'):
            log['compressed_comparison']=compare_aero(local(job['compare_aero']),log['animations'],
                                                        int(job.get('verify_step',1)),compressed=True)
    if job.get('compare_face'):
        from ue_validate import compare_face
        log['face_comparison']=compare_face(read(local(job['compare_face'])),log['animations'],job.get('curve_map'))
        if job.get('compressed'):
            log['compressed_face_comparison']=compare_face(read(local(job['compare_face'])),log['animations'],
                                                            job.get('curve_map'),compressed=True)
    output.parent.mkdir(exist_ok=True,parents=True)
    output.write_text(json.dumps(log,indent=2,ensure_ascii=False),encoding='utf-8')
    ue.log(f"Motion Forge OK: {len(log['animations'])} sequences, {len(refs)} bones. {output}")

if __name__=='__main__':
    run(os.environ['MF_JOB'])
