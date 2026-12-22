"""Independently evaluate generated Aero tracks in a running UE editor."""
import json, math, hashlib
import unreal as ue
from compare import restore
from kinematics import JOINTS

def compare_face(data,records,curve_map=None,compressed=False):
    """Measure persisted *evaluated* curve values after an editor restart."""
    opts=ue.AnimPoseEvaluationOptions()
    opts.evaluation_type=ue.AnimDataEvalType.COMPRESSED if compressed else ue.AnimDataEvalType.RAW
    opts.extract_root_motion=False
    opts.incorporate_root_motion_into_pose=True
    # In UE 5.9 disabling retargeting forces raw evaluation even if
    # COMPRESSED was requested. Keep the rig's runtime behavior for this pass.
    opts.should_retarget=compressed
    opts.evaluate_curves=True
    api=ue.AnimPoseExtensions
    curve_map=curve_map or {}
    assets={record['asset'].split('.')[-1]:record for record in records}
    results={}
    for clip in data['clips']:
        name=clip['name']
        record=assets[name]
        obj=ue.load_asset(record['asset'])
        channels={curve_map.get(k,k):v for k,v in clip['curves'].items() if curve_map.get(k,k)}
        if record['keys']!=len(clip['head']['yaw']) or abs(record['fps']-data['fps'])>.0001:
            raise ValueError('Mismatched timing on '+name)
        err=0.
        for i in range(record['keys']):
            pose=obj.get_anim_pose_at_frame(i,opts)
            if not api.is_valid(pose): raise ValueError('Invalid pose on '+name)
            if i==0:
                present={str(k).casefold() for k in api.get_curve_names(pose)}
                absent=[k for k in channels if k.casefold() not in present]
                if absent: raise ValueError('Missing curves: '+str(sorted(absent)))
            for key,values in channels.items():
                val=api.get_curve_weight(pose,key)
                if not math.isfinite(val): raise ValueError('Invalid curve on '+name)
                err=max(err,abs(val-values[i]))
        if not compressed and err>1.e-4: raise ValueError('Mismatched face curves on '+name)
        results[name]={'channels':len(channels),'samples':record['keys']*len(channels),'max_abs':err}
    return results

def compare_aero(path,records,step=1,compressed=False):
    """The Aero animation has +X forward in an evaluated non-extracted UE pose.

    This diagnostic is deliberately limited to the canonical unretargeted mesh.
    A foreign character can have different joint locations or reference rotation.
    """
    if step<1: raise ValueError('verify_step must be >= 1')
    report=json.loads(path.with_suffix('.json').read_text(encoding='utf-8-sig'))
    if report['glb_sha256']!=hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError('Mismatched GLB and metadata')
    clips={c.name:c for c in restore(path,report)}
    opts=ue.AnimPoseEvaluationOptions()
    opts.evaluation_type=ue.AnimDataEvalType.COMPRESSED if compressed else ue.AnimDataEvalType.RAW
    opts.extract_root_motion=False
    opts.incorporate_root_motion_into_pose=True
    # In UE 5.9 disabling retargeting forces raw evaluation even if
    # COMPRESSED was requested. Keep the rig's runtime behavior for this pass.
    opts.should_retarget=compressed
    results={}
    for record in records:
        name=record['asset'].split('.')[-1]
        if name not in clips: continue
        c=clips[name]
        obj=ue.load_asset(record['asset'])
        if record['keys']!=len(c.frames) or abs(record['fps']-c.fps)>.0001:
            raise ValueError('Mismatched timing on '+name)
        samples=list(range(0,len(c.frames),step))
        if samples[-1]!=len(c.frames)-1: samples.append(len(c.frames)-1)
        peak=total=0.
        worst=(0,'Root')
        group={'shoes':0.,'hands':0.,'root':0.}
        for i in samples:
            pose=obj.get_anim_pose_at_frame(i,opts)
            if not ue.AnimPoseExtensions.is_valid(pose): raise ValueError('Empty pose')
            positions=c.frames[i].fk()[0]
            for bone in JOINTS:
                t=ue.AnimPoseExtensions.get_bone_pose(pose,bone,ue.AnimPoseSpaces.WORLD).translation
                x,y,z=positions[bone]
                error=10.*math.dist((t.x,t.y,t.z),(100.*z,-100.*x,100.*y))
                if not math.isfinite(error): raise ValueError('Invalid transform in '+name)
                if error>peak: peak=error; worst=(i,bone)
                if bone=='Root': group['root']=max(error,group['root'])
                if bone.endswith(('Toes','Foot')): group['shoes']=max(error,group['shoes'])
                if bone.endswith('Hand') or bone[-1].isdigit(): group['hands']=max(error,group['hands'])
                total+=error**2
        n=len(samples)*len(JOINTS)
        results[name]={'positions':n,'frames':len(samples),'max_mm':round(peak,6),
                       'rms_mm':round(math.sqrt(total/n),6),'worst':worst,
                       'max_by_group_mm':{k:round(v,6) for k,v in group.items()}}
    if not results: raise ValueError('No matching Aero takes')
    return results
