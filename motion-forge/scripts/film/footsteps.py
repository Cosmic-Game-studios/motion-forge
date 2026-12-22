"""Deterministic, contact-driven sneaker foley on a firm indoor floor.

The sound is synthesized from scratch. No recording, time-stretched sample,
music, background loop or stock sound is used.
"""
import math
import wave
import numpy as np
from scipy import signal

SR=48000

def samples(seconds):
    return int(round(seconds*SR))

def unit_rms(x):
    return x/max(1e-10,np.sqrt(np.mean(np.square(x))))

def band(x,lo,hi,order=2):
    return signal.sosfilt(signal.butter(order,[lo,hi],btype='bandpass',fs=SR,output='sos'),x)

def thud(rng,scale,fore=False,soft=False):
    # A sole is compliant, with brief sharp impacts from tread followed by
    # the slower, much broader thump of the body and rubber compression.
    pitch=rng.uniform(.91,1.085)*scale*(1.135 if fore else 1.)
    t=np.arange(samples(.35/scale))/SR
    u=t*scale*rng.uniform(.9,1.13)
    if soft: u*=.78
    def noise(lo,hi):return unit_rms(band(rng.standard_normal(len(t)),lo*pitch,hi*pitch))
    def env(attack,decay):
        rise=(1.-np.exp(-u/attack))
        return (rise*np.exp(-u/decay))
    bed=noise(43.,161.)*env(.0045,.035)*.42
    body=noise(120.,325.)*env(.0028,.02)*.37
    rubber=noise(300.,790.)*env(.0017,.017)*rng.uniform(.235,.38)
    edge=noise(620.,2760.)*env(.0012,.015)*rng.uniform(.19,.35)
    texture=noise(1600.,7300.)*env(.00075,.019)*rng.uniform(.17,.28)
    snap=noise(3300.,7800.)*env(.00034,.0042)*.155
    # A small onset grouping of rubber lugs. The onset times vary per hit.
    grit=np.zeros_like(t)
    for k in range(13):
        onset=rng.exponential(.0042)
        p=np.maximum(u-onset,0.)
        grit+=(1.-np.exp(-p/.000075))*np.exp(-p/.00067)*rng.uniform(.2,1.1)
    texture*=.37+.53*grit
    # Short, broad resonances prevent a pure pitched "kick-drum" tone.
    modal=np.zeros_like(t)
    for k,f in enumerate((84.,118.,186.,258.,346.,463.,578.)):
        hz=f*pitch*rng.uniform(.93,1.065)
        phase=rng.uniform(-2.2,2.2)
        modal+=np.sin(2.*math.pi*hz*t+phase)*env(.00121,.018/(1.+k*.256))*rng.uniform(.035,.081)
    core=bed+body+rubber+modal
    bright=edge+texture+snap
    if soft: bright*=.62
    if fore:
        core*=.79
        bright*=1.24
    dry=core+bright
    # Stabilize energy over many steps, then vary load in the outer model.
    return dry/(1.e-6+np.sqrt(np.mean(dry[:samples(.08/scale)]**2)))


def brush(rng,scale,width=.11,cloth=False):
    count=samples(width/scale)
    t=np.arange(count)/(count-1)
    low,high=(480.,2900.) if cloth else (930.,4700.)
    n=unit_rms(band(rng.standard_normal(count),low*scale,high*scale))
    n+=unit_rms(band(rng.standard_normal(count),135.*scale,690.*scale))*.68
    w=np.sin(t*math.pi)**1.85
    waviness=rng.uniform(.52,1.18,13)
    n*=np.interp(t,np.linspace(0,1,len(waviness)),waviness)
    return n*w


def rasp(rng,scale,duration,amount=1.):
    # Imperfect and uneven contact of rubber tread, gravitating to the
    # first contact but broadening on slower rolls. No tonal oscillator.
    n=samples(duration)
    t=np.arange(n)/SR
    p=np.zeros(n)
    count=int(rng.uniform(8.,18.)*amount)
    for i in range(count):
        begin=rng.beta(1.63,2.95)*duration
        end=rng.uniform(.00045,.0022)/scale
        level=rng.uniform(.11,.85)
        p+=level*np.exp(-np.abs(t-begin)/end)
    material=rng.uniform(.68,1.3)*scale
    scrape=unit_rms(band(rng.standard_normal(n),760*material,3840*material))
    scrape+=unit_rms(band(rng.standard_normal(n),2180*material,7270*material))*.61
    return (p+.125)*scrape*np.sin(np.pi*t/duration)**.74


def ambience(rng):
    # Short rectangular practice room. Distant reflections lose treble.
    t=np.arange(samples(.62))/SR
    early=np.zeros_like(t)
    for time,weight in ((.0061,.16),(.0115,-.102),(.0162,.093),(.0244,.081),
                        (.0307,-.064),(.0351,.051),(.0469,.036)):
        early[samples(time+rng.uniform(-.00068,.00068))]=weight
    early=signal.sosfilt(signal.butter(2,6800.,fs=SR,output='sos'),early)
    tail=unit_rms(band(rng.standard_normal(len(t)),140.,5300.))
    tail+=unit_rms(band(rng.standard_normal(len(t)),60.,1280.))
    tail*=np.minimum(1.,np.maximum(0.,(t-.013)*83.))*np.exp(-t/.072)
    return 1.28*early+.282*tail/np.linalg.norm(tail)


def intervals(meta):
    length=meta['duration']
    cyc=meta.get('loop',False)
    for side in ('left','right'):
        seq=[tuple(it) for it in meta.get('contacts',{}).get(side,[])]
        if not seq: continue
        if cyc and seq[0][0]<1.e-5 and abs(seq[-1][1]-length)<1.e-5:
            if len(seq)==1: continue
            seq=seq[1:-1]+[(seq[-1][0],length+seq[0][1])]
        for a,b in seq:
            if b-a>.015: yield side,a,b


def events(actor,film):
    offset=0.
    for index,take in enumerate(film):
        clip=take.clip
        meta=actor.details[clip]
        dur=meta['duration']
        loop=meta.get('loop',False)
        end=take.start+max(0.,take.seconds-take.hold_in-take.hold_out)*take.rate
        repeats=range(-1,int(math.floor(end/dur))+2) if loop else [0]
        for side,a,b in intervals(meta):
            for rep in repeats:
                scene_a=a+dur*rep
                scene_b=b+dur*rep
                if scene_b<take.start or scene_a>end: continue
                for event,scene in [('land',scene_a),('release',scene_b)]:
                    if scene<take.start-1.e-6 or scene>=end-1.e-6: continue
                    if not loop and (scene<1.e-5 or scene>dur-1.e-5): continue
                    t=(scene-take.start)/take.rate+take.hold_in
                    _,cam=take.at(t)
                    angle=math.radians(cam.angle)
                    joint=side.capitalize()+'Foot'
                    pos=actor.pose(clip,scene)[1][joint]
                    pan=float(np.clip((math.cos(angle)*(pos[0]-cam.x)-math.sin(angle)*(pos[2]-cam.z)-cam.lead)
                                      *.40/cam.height,-.17,.17))
                    delay=.0
                    heel=True
                    if event=='land':
                        idx=list(actor.joints).index(actor.bones[joint])
                        def height(at):
                            matrices,bones,origin=actor.pose(clip,at)
                            heel=bones[joint][1]+(matrices[idx,:3,:3]@np.array([0.,-.086,-.072]))[1]
                            ball=bones[side.capitalize()+'Toes'][1]
                            return heel,ball
                        h0,b0=height(scene)
                        heel=bool(h0<b0-.001)
                        if abs(h0-b0)>.004:
                            for step in np.arange(.006,min(.164,(b-a)*.49),.004):
                                h,q=height(scene+step)
                                if abs(h-q)<.003:
                                    delay=float(step)
                                    break
                    yield dict(time=offset+t,event=event,clip=clip,side=side,rate=take.rate,
                               pan=pan,heel=heel,delay=delay,shot=index)
        offset+=take.seconds


def sound(actor,film,path):
    rng=np.random.default_rng(12607)
    seconds=sum(t.seconds for t in film)
    buffer=np.zeros((samples(seconds),2))
    def place(x,t,weight,pan=0.):
        at=samples(t)
        i=max(0,at)
        j=min(len(buffer),at+len(x))
        if j<=i:return
        stereo=np.sqrt(np.array([1.-pan,1.+pan]))
        buffer[i:j]+=x[i-at:j-at,None]*weight*stereo
    levels={'AN_Walk':.63,'AN_Run':.87,'AN_Sprint':1.,'AN_Sneak':.27,
            'AN_StopGo':.56,'AN_Turn':.43,'AN_Jump':.9,'AN_Burst':.83,
            'AN_SkaterBound':.62,'AN_Retrieve':.43}
    schedule=sorted(events(actor,film),key=lambda e:e['time'])
    for e in schedule:
        t=e['time']
        clip=e['clip']
        velocity=levels.get(clip,.55)
        if clip=='AN_SkaterBound' and e['event']=='land' and e['side']=='left':
            velocity=1.02
        pan=e['pan']
        # Keep the transient filters below Nyquist at high playback rates.
        scale=min(1.7,max(.32,e['rate']**.37))
        gain=velocity*rng.uniform(.86,1.13)
        if e['side']=='left':gain*=.92
        if e['rate']<1.: gain*=.96
        soft=clip in ('AN_Turn','AN_Sneak')
        jump=clip=='AN_Jump'
        if e['event']=='release':
            # Sole peels away, then clothing swishes very quietly during swing.
            impact=.15 if jump else .068
            place(brush(rng,scale,.087),t-.05/scale,gain*impact,pan)
            place(rasp(rng,scale,rng.uniform(.07,.114)/scale),t-.068/scale,gain*.082,pan)
            place(brush(rng,scale,.248,cloth=True),t+.003/scale,gain*.039,pan*.7)
            continue
        heel=e['heel']
        # A compact heel strike precedes the lower forefoot transient.
        if jump and e['side']=='right': t+=.004
        x=thud(rng,scale,fore=not heel,soft=soft)
        place(x,t,gain,pan)
        place(brush(rng,scale,.082),t-.04/scale,gain*.14,pan)
        place(rasp(rng,scale,rng.uniform(.067,.093)/scale),t-.029/scale,gain*rng.uniform(.165,.32),pan)
        roll=e['delay']
        if roll>.008:
            y=thud(rng,scale*1.1,fore=heel,soft=True)
            second=t+roll/e['rate']
            place(band(y,205.,6200.),second,gain*rng.uniform(.174,.336),pan*.88)
            place(rasp(rng,scale,.077+roll/e['rate'],1.32),t+.008,gain*.111,pan)
    # Reflections are decorrelated across stereo channels. The dry impact
    # remains mostly centred, even with both feet visible in close-up.
    feed=buffer.mean(axis=1)
    for channel in range(2):
        buffer[:,channel]+=signal.fftconvolve(feed,ambience(rng))[:len(feed)]
        buffer[:,channel]=band(buffer[:,channel],42.,13100.)
    fade=samples(min(seconds*.18,.26))
    buffer[-fade:]*=np.cos(np.linspace(0,math.pi*.5,fade))[:,None]**2
    # Conservative headroom, with equal gain across the complete reel.
    rms=np.sqrt(np.mean(buffer**2))
    gain=min(.51/max(1.e-8,np.max(abs(buffer))),.032/max(1.e-8,rms))
    stereo=buffer*gain
    print(f'{len(schedule)} Fußereignisse, RMS {20.*np.log10(max(1.e-9,rms*gain)):.1f} dBFS',flush=True)
    with wave.open(str(path),'wb') as wav:
        wav.setparams((2,2,SR,0,'NONE','not compressed'))
        wav.writeframes(np.rint(stereo*32767.).astype('<i2').tobytes())
