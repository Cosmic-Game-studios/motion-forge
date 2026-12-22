"""Camera trajectories, Motion Forge showcase and arbitrary ordered clip selections."""
from dataclasses import dataclass
from copy import copy
import math
import numpy as np
from render import Camera


SHOWCASE = {"AN_Walk", "AN_Run", "AN_Sprint", "AN_Sneak", "AN_Jump", "AN_Turn", "AN_StopGo", "AN_Idle"}


def ease(t):
    a=min(max(t,0.),1.)
    return a*a*(3.-2.*a)

def dec(x,n=2):
    return f'{x:.{n}f}'.replace('.',',')

def blend(a,b,t):
    return (1-t)*a+t*b

@dataclass
class Take:
    clip: str
    title: str
    seconds: float
    a: Camera
    b: Camera
    rate: float = 1.
    start: float = 0.
    hold_in: float = 0.
    hold_out: float = 0.
    camera_timing: tuple = (0.,1.)
    shutter: float = .31
    caption: str = ''
    offset: tuple = (0.,0.,0.)
    focus: str = ''
    tracking: object = None
    arc: float = 0.
    chapter: str = ''
    path: object = None

    def at(self,t):
        x=max(self.start,self.start+(t-self.hold_in)*self.rate)
        p=t/self.seconds
        if self.path is not None:
            return x,self.path(x,p)
        s,e=self.camera_timing
        u=ease((p-s)/(e-s))
        cam=Camera(**{k:blend(v,getattr(self.b,k),u) for k,v in vars(self.a).items()})
        cam.angle += (u-.5)*self.arc
        if self.tracking is not None:
            cam.x, cam.target, cam.z = self.tracking(x)
        return x,cam

def showcase(actor,fps):
    """Nine editorial takes covering all eight built-in motion types."""
    takes=[]
    def add(clip,title,camera_a,camera_b,seconds,**kwargs):
        if clip not in actor.clips:return
        duration=round(seconds*fps)/fps
        m=actor.details[clip]
        if not kwargs.get('caption'):
            speed=m.get('speed',0.)
            if kwargs.get('rate',1.)!=1.:
                ratio=kwargs['rate']
                rate=dec(ratio).rstrip('0').rstrip(',')
                kwargs['caption']=f'Zeitlupe   /   {rate}×'
            elif m.get('loop',False) and speed>.05:
                kwargs['caption']=f'Echtzeit   /   {dec(speed)} m/s'
            else: kwargs['caption']='Echtzeit'
        takes.append(Take(clip,title,duration,camera_a,camera_b,**kwargs))
    if 'AN_Walk' in actor.clips:
        stride=actor.clips['AN_Walk']['duration']
        lead=.386*stride
        add('AN_Walk','Gehen',
            Camera(-24.,6.9,2.24,.915,lens=53.,lead=.015),
            Camera(-87.,4.2,2.14,.905,lens=53.,lead=.09),
            5.34,start=lead,camera_timing=(.022,.88),shutter=.34)
        add('AN_Walk','Abrollen',
            Camera(-73.,10.,.924,.20,lens=78.,lead=.03),
            Camera(-78.,7.,.904,.195,lens=78.,lead=.065),
            4.27,rate=.25,start=lead+takes[-1].seconds,shutter=.36)
    if 'AN_Run' in actor.clips:
        add('AN_Run','Laufen',
            Camera(-92.,3.6,2.14,.907,lens=61.,lead=.11),
            Camera(-132.,7.1,2.25,.875,lens=61.,lead=.086),
            5.60,start=.138,camera_timing=(.17,1.04),shutter=.31)
    if 'AN_Sprint' in actor.clips:
        add('AN_Sprint','Sprint',
            Camera(-55.,2.8,2.18,.896,lens=64.,lead=.116),
            Camera(-84.,3.8,2.12,.889,lens=64.,lead=.15),
            3.5,start=.158,shutter=.26)
    if 'AN_Sneak' in actor.clips:
        add('AN_Sneak','Schleichen',
            Camera(-73.,7.1,2.01,.795,lens=57.,lead=.12),
            Camera(-37.,9.1,2.075,.82,lens=57.,lead=.084),
            2.87,start=.262,shutter=.35)
    if 'AN_Jump' in actor.clips:
        duration=actor.clips['AN_Jump']['duration']
        bones=(actor.pose('AN_Jump',t)[1] for t in np.linspace(0,duration,91))
        peak=max(max(b['Head'][1]+.214,b['LeftHand'][1]+.117,b['RightHand'][1]+.117) for b in bones)
        add('AN_Jump','Sprung',
            Camera(-59.,4.,peak+.45,peak*.5,lens=58.,lead=.034),
            Camera(-59.,4.,peak+.45,peak*.5,lens=58.,lead=.034),
            duration+.08,hold_out=.08,shutter=.30)
    if 'AN_Turn' in actor.clips:
        duration=actor.clips['AN_Turn']['duration']
        yaw=actor.pose('AN_Turn',duration*.55)[0][0]
        angle=math.degrees(math.atan2(yaw[0,2],yaw[2,2]))-10.
        add('AN_Turn','Linksdrehung',
            Camera(angle,9.,2.16,.90,lens=62.),
            Camera(angle,9.,2.16,.90,lens=62.),
            duration+.15,hold_in=.045,hold_out=.105,caption='Echtzeit   /   90°')
    if 'AN_StopGo' in actor.clips:
        duration=actor.clips['AN_StopGo']['duration']
        pad=.0 if 'AN_Idle' in actor.clips else .34
        add('AN_StopGo','Start und Stopp',
            Camera(-83.,5.7,2.22,.91,lens=58.,lead=.08),
            Camera(-39.,5.6,2.17,.92,lens=58.,lead=.02),
            duration+pad,hold_out=pad,camera_timing=(.1,.992),shutter=.35)
    if 'AN_Idle' in actor.clips:
        connected=bool(takes and takes[-1].clip=='AN_StopGo')
        origin=tuple(actor.pose('AN_StopGo',actor.clips['AN_StopGo']['duration'])[2]) if connected else (0.,0.,0.)
        start=takes[-1].b if connected else Camera(-32.,5.6,2.17,.92,lens=58.)
        add('AN_Idle','Gewichtswechsel',start,Camera(-30.,5.2,2.105,.912,lens=58.),
            3.68,offset=origin,shutter=.31)
    if not takes: raise ValueError('Keine passenden Animationen gefunden.')
    return takes


def run_study(actor, fps):
    """Keep the original cadence and hold one camera height per gait."""
    if "AN_Run" not in actor.clips:
        raise ValueError("Für die Laufstudie ist AN_Run erforderlich.")
    takes = []

    def add(name, title, first, last, tilt, height, target, lead, rate=1., chapter="Profil"):
        if name not in actor.clips:
            return
        meta = actor.details[name]
        source = actor.clips[name]["duration"]
        contacts = meta.get("contacts", {}).get("left", [])
        strides = sum(end-start > .015 for start, end in contacts)
        if contacts and contacts[0][0] == 0. and contacts[-1][1]-contacts[-1][0] > .015:
            if abs(contacts[-1][1]-source) < .0001:
                strides -= 1
        repeats = math.ceil(4./max(1, strides)) if meta["loop"] and strides else 1
        duration = max(1, round(source*repeats/rate*fps))/fps
        start = .17*source/max(1, strides) if meta["loop"] else 0.
        caption = "Zeitlupe   /   0,5×" if rate < 1. else f"Echtzeit   /   {dec(meta['speed'])} m/s"
        def camera(angle):
            return Camera(angle, tilt, height, target, lens=64., lead=lead)
        takes.append(Take(name, title, duration, camera(first), camera(last), rate=rate,
                          start=start, caption=caption, shutter=.33 if rate < 1. else .37,
                          chapter=f"{title} · {chapter}"))

    add("AN_Run", "Laufen", -90., -90., 3.8, 2.15, .898, .112)
    add("AN_Run", "Laufen", -47., -32., 5.2, 2.16, .90, .072, chapter="Dreiviertelansicht")
    add("AN_Run", "Laufen", -87., -93., 4.1, 2.12, .89, .115, .5, "Zeitlupe")
    add("AN_Sprint", "Sprint", -52., -84., 3.4, 2.19, .90, .112)
    add("AN_Sprint", "Sprint", -90., -79., 4.2, 2.15, .885, .13, .5, "Zeitlupe")
    add("AN_Walk", "Gehen", -39., -78., 5.2, 2.18, .915, .072)
    add("AN_Walk", "Gehen", -87., -103., 4.6, 2.14, .91, .073, .5, "Zeitlupe")
    return takes


def skin_groups(actor, model=None):
    """Prepare a CPU equivalent of GPU skinning for shot fitting."""
    vertices = actor.visible_vertices(model)
    positions = np.column_stack((vertices[:, :3], np.ones(len(vertices), dtype="f4")))
    joints, weights = vertices[:, 6:10], vertices[:, 10:14]
    groups = []
    for joint in range(actor.nj):
        indices, slots = np.where((joints == joint) & (weights > 0.))
        if len(indices):
            weighted = positions[indices] * weights[indices, slots, None]
            groups.append((joint, indices, weighted))
    return len(vertices), groups


def fit_camera(actor, geometry, clip, angle, clean):
    """Fit a single stable camera to a sampled envelope of the deformed body.

    Reserve space for the title and meters on each side. Fit against the
    perspective frustum planes, so a moving hand near the lens stays in frame.
    """
    cam = Camera(angle=angle, tilt=5.5, lens=61.)
    _, view, _, (tx, ty), _ = cam.matrices(16/9, (0., 0.))
    scale_x = 1. / (tx * (.82 if clean else .37))
    scale_y = 1. / (ty * .84)
    length = actor.clips[clip]["duration"]
    sample_count = min(len(actor.clips[clip]["times"]), 140)
    maxima = np.full(8, -np.inf)
    vertex_count, groups = geometry
    positions = np.empty((vertex_count, 3), dtype="f4")
    for t in np.linspace(0., length, sample_count):
        matrices = actor.pose(clip, t)[0].astype("f4")
        positions.fill(0.)
        for joint, indices, weighted in groups:
            positions[indices] += weighted @ matrices[joint, :3].T
        x, y, z = (positions @ view.T).T
        maxima = np.maximum(maxima, [
            x.max(), -x.min(), y.max(), -y.min(),
            (z + scale_x*x).max(), (z - scale_x*x).max(),
            (z + scale_y*y).max(), (z - scale_y*y).max(),
        ])
    cx = (maxima[0] - maxima[1]) * .5
    cy = (maxima[2] - maxima[3]) * .5
    cam.target = cy / view[1, 1]
    cam.lead = cx
    distance = max(maxima[4] - scale_x*cx, maxima[5] + scale_x*cx,
                   maxima[6] - scale_y*cy, maxima[7] + scale_y*cy)
    cam.height = 2.*ty*(distance - cam.target * view[2, 1]) * 1.025
    if not clean:
        cam.lead -= .022 * cam.height * 16./9.
    return cam


def select(actor, options, baseline=None):
    """Explicit selection always preserves user order and repeated clips."""
    names = options.clip or list(actor.clips)
    for name in names:
        if name not in actor.clips:
            raise ValueError(f"Unbekannter Clip {name!r}. Namen mit --list anzeigen.")
    if options.title and len(options.title) != len(names):
        raise ValueError("Für jeden ausgewählten Clip genau einen --title angeben.")
    complete = SHOWCASE.issubset(actor.clips)
    custom = (options.clip or options.all or options.title or options.rate != 1. or
              options.angle is not None or options.repeats is not None or
              baseline or options.detail or options.replay)
    if options.run_study:
        if custom:
            raise ValueError("--run-study legt Clips, Kameras und Tempo selbst fest.")
        return run_study(actor, options.fps)
    if options.action_study:
        if custom:
            raise ValueError("--action-study legt Clips, Kameras und Tempo selbst fest.")
        from action import action_study
        return action_study(actor, options.fps)
    if options.showcase and (not complete or custom):
        raise ValueError("--showcase benötigt die acht Standardclips ohne Einzelauswahl.")
    if complete and (options.showcase or set(actor.clips) == SHOWCASE) and not custom:
        return showcase(actor, options.fps)

    # User-defined clips play in the selected order. No title is a reserved key.
    geometry = {}
    result = []
    cameras = {}
    angle = -58. if options.angle is None else options.angle
    for i, name in enumerate(names):
        meta = actor.details[name]
        d = actor.clips[name]["duration"] / options.rate
        repetitions = (options.repeats or max(1, round(3.6 / d))) if meta["loop"] else 1
        padding = 0. if meta["loop"] else .22
        duration = max(1, round((d*repetitions + padding)*options.fps)) / options.fps
        label = options.title[i] if options.title else meta.get("label") or name
        label = " ".join(str(label).split()) or f"Clip {i+1}"
        if options.rate != 1.:
            speed_label = "Zeitlupe" if options.rate < 1. else "Zeitraffer"
            ratio = dec(options.rate, 3).rstrip("0").rstrip(",")
            caption = f"{speed_label}   /   {ratio}×"
        elif meta["loop"] and meta["speed"] > .05:
            caption = f"Echtzeit   /   {dec(meta['speed'])} m/s"
        else:
            caption = "Echtzeit"
        # Rounding to video frames must not trigger the next cycle's impact.
        hold_out = max(0., duration-d*repetitions) if meta["loop"] else padding
        for replay in range(2 if options.replay else 1):
            focus = options.detail or ("auto" if replay else None)
            if baseline or focus:
                from compare import checked_pair, choose_focus, matched_camera
                if baseline:
                    checked_pair(actor, baseline, name)
                focus = choose_focus(actor, name, focus)
                camera_options = copy(options)
                if replay and options.replay_angle is not None:
                    camera_options.angle = options.replay_angle
                if replay and options.replay_tilt is not None:
                    camera_options.tilt = options.replay_tilt
                key = (name, focus, camera_options.angle, camera_options.tilt)
                if key not in cameras:
                    cameras[key] = matched_camera(actor, baseline, name, focus, camera_options)
                camera, tracking = cameras[key]
            else:
                if name not in cameras:
                    model = actor.clips[name]["model"]
                    if model not in geometry:
                        geometry[model] = skin_groups(actor, model)
                    cameras[name] = fit_camera(actor, geometry[model], name, angle, options.clean)
                camera, tracking = cameras[name], None
            speed = options.rate * (.5 if replay else 1.)
            if replay:
                duration = max(1, round((2*d + padding)*options.fps)) / options.fps
                hold_out = max(0., duration-2*d) if meta["loop"] else padding
                tag = "Zeitlupe" if speed < 1. else "Wiedergabe"
                caption = f"{tag}   /   {dec(speed, 4).rstrip('0').rstrip(',')}×"
            title = label
            arc = 0.
            if focus:
                detail = {"hands": "Hände", "feet": "Füße", "right-hand": "Rechte Hand",
                          "left-hand": "Linke Hand"}[focus]
                title += " · " + detail
                arc = options.arc if options.arc is not None else (14. if focus.endswith("-hand") else 0.)
            result.append(Take(name, title, duration, camera, camera, rate=speed,
                               hold_out=hold_out, caption=caption, tracking=tracking, focus=focus or "", arc=arc))
    return result
