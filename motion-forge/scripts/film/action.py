"""A short action reel. Each camera is a dolly move through the original 3D set."""
import numpy as np
from PIL import Image, ImageDraw

from render import Camera
from shots import Take, ease, dec, skin_groups
from titles import system_font


def action_card(take, number, count, size):
    """Keep the contact area visible during low angles and close tracking shots."""
    scale = 2
    image = Image.new("RGBA", (1920*scale, 1080*scale))
    draw = ImageDraw.Draw(image)
    white, muted, accent = "#F3F7F9", "#D5E4E9", "#FF794D"

    def text(x, y, value, pixels, color=white, family="ui", align="ls", tracking=0):
        font = system_font(family, round(pixels*scale))
        if tracking:
            for char in value:
                draw.text((x*scale, y*scale), char, font=font, anchor=align, fill=color)
                x += font.getlength(char)/scale + tracking
        else:
            draw.text((x*scale, y*scale), value, font=font, anchor=align, fill=color)

    if take.rate == 1.:
        for i in range(3):
            pts = [(0, 26), (9, 2), (16, 2), (7, 26)]
            draw.polygon([((80+(10*i+x)*1.12)*scale, (61+y*1.12)*scale) for x, y in pts], fill=accent)
        text(138, 88, "Motion Forge", 35, tracking=-1.)
        text(1840, 86, f"{(number+1)//2:02d}  /  {(count+1)//2:02d}", 24, muted, "mono", "rs")
    text(78, 938, take.title, 64, tracking=-1.85)
    draw.rectangle((82*scale, 972*scale, 130*scale, 976*scale), fill=accent)
    text(150, 982, take.caption, 24, muted, "mono", tracking=1.2)
    return image.resize(size, Image.Resampling.LANCZOS)


class _Curve:
    """Cubic camera rails with zero end velocity and monotone component slopes."""
    def __init__(self, rows):
        data = np.asarray(rows, dtype="f8")
        self.times, self.values = data[:, 0], data[:, 1:]
        h = np.diff(self.times)
        if np.any(h <= 0):
            raise ValueError("Kamerapunkte müssen zeitlich geordnet sein.")
        v = np.diff(self.values, axis=0)/h[:, None]
        self.tangents = np.zeros_like(self.values)
        a, b = v[:-1], v[1:]
        np.divide(2.*a*b, a+b, out=self.tangents[1:-1], where=a*b > 0.)

    def __call__(self, x):
        i = min(max(int(np.searchsorted(self.times, x))-1, 0), len(self.times)-2)
        h = self.times[i+1]-self.times[i]
        f = max(0., min((x-self.times[i])/h, 1.))
        k = f*f*(3.-2.*f)
        return (self.values[i]*(1.-k)+self.values[i+1]*k +
                h*f*(1.-f)*((1.-f)*self.tangents[i]-f*self.tangents[i+1]))


class _Path:
    """Columns are normalised time, yaw, tilt, height, aim Y, lens, lead, X, Z."""
    def __init__(self, rows, follow=None):
        self.curve = _Curve(rows)
        self.follow = follow
        self.factor = 1.

    def __call__(self, t, p):
        yaw, tilt, height, target, lens, lead, x, z = self.curve(p)
        if self.follow:
            dx, dy, dz = self.follow(t)
            x, target, z = x+dx, target+dy, z+dz
        return Camera(yaw, tilt, height*self.factor, target, x, z, lens, lead)


def _event(actor, name, key, fallback):
    return next((float(e["time"]) for e in actor.details[name].get("events", [])
                 if e["event"] == key), fallback)


def action_preview(actor, shot):
    """Choose the closest film frame to the defining event of each action."""
    clip = shot.clip
    if clip == "AN_Burst":
        brake = _event(actor, clip, "brake", 2.9)
        t = brake-.74 if shot.rate == 1. else brake+.26
    elif clip == "AN_SkaterBound":
        off = _event(actor, clip, "takeoff", 1.0167)
        land = _event(actor, clip, "land", 1.3667)
        t = (off+land)*.5 if shot.rate == 1. else land+.104
    elif clip == "AN_Retrieve":
        t = _event(actor, clip, "grab", 1.78)
    else:
        t = 1.21
    return max(.18, min(.80, (t-shot.start)/(shot.seconds*shot.rate)))


def _follow(actor, name, prop=None, blur=.0):
    """Retain world-space travel, or follow a local point of a moving prop."""
    clip = actor.clips[name]
    times = np.linspace(0., clip["duration"], min(720, len(clip["times"])))
    if prop is not None:
        prop_index = int(np.flatnonzero(actor.joints == actor.prop_node)[0])
    samples = []
    for t in times:
        skin, _, root = actor.pose(name, t, wrap=False)
        if prop is None:
            samples.append(-root)
        else:
            samples.append(skin[prop_index, :3, :3] @ prop + skin[prop_index, :3, 3])
    samples = np.asarray(samples)
    if blur > 0.:
        w = np.exp(-.5*((times[:, None]-times[None, :])/blur)**2)
        samples = (w/w.sum(axis=1, keepdims=True)) @ samples
    return _Curve(np.column_stack((times, samples)))


def _full_body(actor, take):
    """Test the actual moving silhouette, then apply a single stable framing margin."""
    n, groups = skin_groups(actor, actor.clips[take.clip]["model"])
    points = np.empty((n, 3), dtype="f4")
    factor = 1.
    for p in np.linspace(0., 1., 110):
        t, cam = take.at(take.seconds*p)
        skin = actor.pose(take.clip, t)[0].astype("f4")
        points.fill(0.)
        for joint, indices, weighted in groups:
            points[indices] += weighted @ skin[joint, :3].T
        _, view, _, (tx, ty), _ = cam.matrices(16/9, (0., 0.))
        points -= np.array((cam.x, cam.target, cam.z))+view[0]*cam.lead
        x, y, z = (points @ view.T).T
        distance = max((z+abs(y)/(.882*ty)).max(), (z+abs(x)/(.795*tx)).max())
        factor = max(factor, 2.*ty*distance/cam.height)
    take.path.factor = factor


def action_study(actor, fps):
    names = ("AN_Burst", "AN_SkaterBound", "AN_Retrieve", "AN_Ready")
    missing = [k for k in names if k not in actor.clips]
    if missing:
        raise ValueError("Für den Actionschnitt fehlen " + ", ".join(missing))
    if (actor.clips["AN_Retrieve"]["model"] != "device" or
            actor.clips["AN_Ready"]["model"] != "carbine"):
        raise ValueError("Der Actionschnitt benötigt die passende JSON-Datei mit den Objektspuren.")
    takes = []

    def add(clip, title, rows, start=0., end=None, rate=1., follow=None, full=False, shutter=.33):
        duration = actor.clips[clip]["duration"]
        end = min(end, duration) if end is not None else duration
        start = max(start, 0.)
        if end <= start:
            raise ValueError(f"Unpassende Aktionsdauer für {clip!r}.")
        seconds = max(1, round((end-start)/rate*fps))/fps
        path = _Path(rows, follow)
        caption = "ECHTZEIT" if rate == 1. else f"ZEITLUPE   /   {dec(rate).rstrip('0')}×"
        take = Take(clip, title, seconds, path(start, 0.), path(end, 1.), rate=rate,
                    start=start, caption=caption, path=path, shutter=shutter)
        if full:
            _full_body(actor, take)
        takes.append(take)

    # 01. Enter directly on a poised athlete. The camera overtakes the run.
    burst, bound, lift, ready = names
    add(burst, "Antritt", [
        (0., -32., 6., 2.26, .91, 48., .08, 0., .05),
        (.27, -67., 1.6, 2.16, .90, 55., .19, 0., .02),
        (.58, -89., 1.3, 2.13, .89, 61., .14, 0., .00),
        (1., -118., 5.2, 2.18, .90, 57., .04, 0., .00),
    ], full=True, shutter=.38)
    brake = _event(actor, burst, "brake", 2.9)
    add(burst, "Abbremsen", [
        (0., -68., 6.4, 1.12, .344, 56., .11, 0., .00),
        (1., -41., 3.2, 1.30, .406, 53., .06, 0., .00),
    ], start=brake-.255, end=brake+.995, rate=.4, shutter=.29)

    # 02. Keep most of the lateral travel in frame. A low reverse angle
    # isolates the transfer to the support leg without altering the movement.
    add(bound, "Seitwärtssprung", [
        (0., -16., 5.6, 2.23, .914, 56., 0., .34, .02),
        (.35, -8., 4.5, 2.22, .90, 57., 0., .34, .02),
        (.64, 5., 3.8, 2.23, .90, 56., 0., .78, .02),
        (1., 11., 4.5, 2.15, .91, 55., 0., .85, .02),
    ], follow=_follow(actor, bound), full=True)
    land = _event(actor, bound, "land", 1.3667)
    off = _event(actor, bound, "takeoff", 1.0167)
    add(bound, "Landung", [
        (0., 49., 7.5, 1.46, .563, 55., .086, .11, .0),
        (.43, 35., 5., 1.33, .515, 60., .052, .10, .0),
        (1., 12., 1.0, 1.46, .580, 60., .00, .07, .0),
    ], start=off-.16, end=land+.69, rate=.30)

    # 03. Descend with the kneel. The insert tracks the device, not the wrist.
    add(lift, "Aufheben", [
        (0., -31., 6.2, 2.25, .92, 54., .05, -.055, .22),
        (.105, -36., 7.3, 2.13, .865, 53., .055, -.04, .20),
        (.205, -48., 11., 1.76, .68, 51., .052, -.055, .14),
        (.303, -58., 13., 1.30, .465, 49., .045, -.06, .115),
        (.345, -59., 12.5, 1.31, .495, 50., .04, -.055, .10),
        (.45, -64., 9., 1.75, .68, 52., .04, -.03, .078),
        (.54, -68., 8., 1.85, .715, 53., .042, -.03, .13),
        (.71, -78., 5., 2.21, .91, 55., .045, -.02, .275),
        (1., -91., 4.1, 2.13, .90, 62., .06, -.01, .266),
    ], full=True)
    grab = _event(actor, lift, "grab", 1.78)
    add(lift, "Zugreifen", [
        (0., -43., 19., .45, .046, 63., .00, .018, .0),
        (.42, -55., 11., .34, .028, 73., .00, .013, .0),
        (1., -71., 4.5, .415, .012, 70., .00, .012, .0),
    ], start=grab-.43, end=grab+.77, rate=.3,
        follow=_follow(actor, lift, np.array((0., .029, .012)), .044), shutter=.27)

    # 04. Show the complete stance, then finish at eye level.
    add(ready, "Zweihandgriff", [
        (0., -73., 6., 2.13, .875, 61., .09, 0., .078),
        (.50, -49., 3.2, 2.10, .86, 56., .10, .00, .09),
        (1., -29., 1.8, 2.11, .87, 52., .10, .00, .10),
    ], full=True)
    add(ready, "Bereitschaft", [
        (0., -71., 3., .994, 1.31, 74., .05, .0, .20),
        (1., -39., -3.2, .838, 1.36, 68., .03, -.012, .185),
    ], start=.44, end=1.99, rate=.5, shutter=.27)
    return takes
