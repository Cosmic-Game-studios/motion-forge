"""Place alternate steps along a directed lane, including rotated stair treads."""
import math
from kinematics import add, sub, dot, mul, lerp, mix, ease
from locomotion import plant
from paths_feet import across, forward, sole_panels


def _placement(ground,point,yaw):
    """Cost for a flat print, preferring intact heel and forefoot margins."""
    h=point[1]
    d=forward(yaw)
    if any(abs(h-ground.height(add(point,mul(d,z))))>1.e-6 for z in (-.072,.147,.195)):
        return math.inf
    sole=sole_panels(plant(point,yaw))
    if ground.clearance(sole,.002)>.0005:return math.inf
    for angle in (-18.,46.):
        if ground.clearance(sole_panels(plant(point,yaw,angle)),.004)>.0005:return math.inf
    cost=0.
    for reach in (.012,.024,.035):
        if ground.clearance(sole,reach)>.0005:cost+=.43
    for z in (-.098,.213):
        for x in (-.04,.04):
            p=add(point,add(mul(d,z),mul(across(yaw),x)))
            if abs(h-ground.height(p))>1.e-6:cost+=.16
    return cost


def _terrain_path(candidate,ground,first,count,dist,turn,sideways,backward,style,collect):
    """Shortest path over feasible left and right landing sites.

    A continuous time rescale cannot remove a footprint on a riser. Search
    spatially first. An edge pays for stride compression, crossing and height.
    The route's endpoints and any explicit 'at' rows remain untouched.
    """
    samples=max(count*6,math.ceil(dist/.014),math.ceil(abs(turn)/1.8))
    spacing=dist/samples
    stride=(.44 if backward else .55)*style.stride
    sites={}
    previous={}
    costs={}
    for side in (-first,first):
        p,h=candidate(0.,side)
        p=(p[0],ground.height(p),p[2])
        sites[0,side]=p,h
        costs[0,side]=0. if side==-first else math.inf
    for i in range(1,samples+1):
        for side in (first,-first):
            if i==samples and collect and sideways and side!=first:continue
            p,heading=candidate(i/samples,side)
            p=(p[0],ground.height(p),p[2])
            value=_placement(ground,p,heading+side*6.)
            if not math.isfinite(value):continue
            best,parent=math.inf,None
            for j in range(i-1,-1,-1):
                length=spacing*(i-j)
                if length>.78 or abs(turn)*(i-j)/samples>28.:break
                score=costs.get((j,-side),math.inf)
                if score>=best:continue
                anchor,yaw=sites[j,-side]
                dy=abs(p[1]-anchor[1])
                if dy>.236:continue
                stance=sub(p,anchor)
                axis=mix(yaw,heading,.5)
                opening=side*dot(stance,across(axis))
                lead=abs(dot(stance,forward(axis)))
                if (opening<.078 or (lead<.25 and opening<.144)
                        or opening>.61 or lead>.74 or (dy>.05 and lead>.535)):continue
                wanted=.178 if sideways else mix(stride,.385,ease(dy/.135))
                width=.061 if sideways else mix(.124,.079,ease(dy/.135))
                cost=score+.37+value+((length-wanted)/width)**2
                if cost>=best:continue
                # Prefer a complete landing on a tread. A low narrow lip can
                # be crossed if there is no room to put a shoe on its top.
                lip=ground.highest_between(anchor,p)-max(anchor[1],p[1])
                if lip>.20:continue
                if lip>.015:
                    cost+=2.45+(lip/.15)**2
                    if cost>=best:continue
                best,parent=cost,(j,-side)
            if parent is not None:
                costs[i,side]=best
                previous[i,side]=parent
                sites[i,side]=p,heading
    node=min(((samples,side) for side in (first,-first)),key=lambda k:costs.get(k,math.inf))
    if node not in previous:
        raise ValueError('Kein durchgehender Trittpfad. Ziel von der Kante abrücken oder einzelne at-Abdrücke setzen.')
    result=[]
    while node[0]:
        p,angle=sites[node]
        result.append((node[1],p,angle))
        node=previous[node]
    return result[::-1]


def _lane(start,end,face,goal,side,style,collect,ground):
    """Subdivide a directed arc. Side travel uses a wider step-together track."""
    delta=sub(end,start)
    dist=math.hypot(delta[0],delta[2])
    turn=goal-face
    if dist>.24 and abs(turn)>52. and dot(delta,forward(goal))>.93*dist:
        # A hard corner directly into a new lane needs a preparatory turn.
        # Keep the last part of the rotation in the first travelling step.
        pivot=goal-math.copysign(21.,turn)
        opening=_lane(start,start,face,pivot,side,style,False,ground)
        return opening+_lane(start,end,pivot,goal,-opening[-1][0],style,collect,ground)
    mid=mix(face,goal,.5)
    lateral=dot(delta,across(mid))
    ratio=abs(lateral)/max(1.e-8,dist)
    backward=dot(delta,forward(mid))<0.
    span=(.50 if backward else .62)*style.stride
    count=max(1,math.ceil(dist/span),math.ceil(abs(lateral)/.197),math.ceil(abs(turn)/24.))
    if count>4096:raise ValueError('Weg in kürzere Abschnitte aufteilen.')
    sideways=ratio>.56
    if sideways:
        # A leading foot opens the stance and the other follows. Finish
        # with the leading foot so the final collection cannot cross it.
        side=1 if lateral>0. else -1
        if collect and count%2==0:count+=1
    width=.074+.115*ratio+.028*ease(abs(turn)/count/17.)+.020*ease(1.-dist/count/.34)
    width=max(width,.5*(abs(lateral)/count+.099))
    width=min(.205,width)
    # Arc sagittas keep the stride axis close to the instantaneous heading.
    sagitta=.5*dist*math.tan(math.radians(turn)*.25)*ease(1.-ratio/.57)
    if backward:sagitta=-sagitta
    def candidate(u,s):
        pos=add(lerp(start,end,u),mul(across(mid),-4.*sagitta*u*(1.-u)))
        angle=mix(face,goal,u)
        last=u==1. and collect
        point=add(pos,mul(across(angle),s*(.112 if last or not u else width)))
        if last or not u:point=add(point,mul(forward(angle),s*.012))
        return point,angle
    if ground.boxes and dist>.12:
        n=max(count*2,math.ceil(dist/.07))
        if any(abs(ground.height(candidate(i/n,s)[0])-start[1])>1.e-6
               for i in range(n+1) for s in (-1,1)):
            return _terrain_path(candidate,ground,side,count,dist,turn,sideways,backward,style,collect)
    result=[]
    for i in range(1,count+1):
        result.append((side,*candidate(i/count,side)))
        side=-side
    return result


def _separate(rows,planted,collect,ground):
    """Reserve room between shins and for toes turning towards one another."""
    state={s:(a.position,a.facing,a.yaw,None) for s,a in planted.items()}
    out=[]
    for i,(side,p,heading) in enumerate(rows):
        fixed=i==len(rows)-1 and collect
        previous,angle,yaw,j=state[-side]
        mid=mix(heading,angle,.5)
        axis=mul(across(mid),side)
        gap=dot(sub(p,previous),axis)
        length=abs(dot(sub(p,previous),forward(mid)))
        close=ease((.39-length)/.26)
        inward=max(0.,-side*math.sin(math.radians(heading+6.*side-yaw)))
        need=.090+close*(.077+.2*inward)
        if gap<need:
            missing=need-gap
            if missing>.095:return
            if fixed:
                if j is None:return
                previous=sub(previous,mul(axis,missing))
                if ground.boxes and abs(ground.height(previous)-out[j][1][1])>.001:return
                out[j]=(-side,previous,angle)
                state[-side]=(previous,angle,yaw,j)
            else:
                adjusted=add(p,mul(axis,missing))
                if ground.boxes and abs(ground.height(adjusted)-ground.height(p))>.001:return
                p=adjusted
        state[side]=(p,heading,heading+6.*side,i)
        out.append((side,p,heading))
    state={s:a.position for s,a in planted.items()}
    for side,p,h in out:
        d=sub(p,state[-side])
        if math.hypot(d[0],d[2])>.81 or side*dot(d,across(h))>.69:return
        state[side]=p
    return out


def route(start,end,face,goal,side,style,collect,ground,planted):
    requested=_lane(start,end,face,goal,side,style,collect,ground)
    path=_separate(requested,planted,collect,ground)
    if path:return path
    # Sharp changes in direction can force the trailing leg across the lead
    # leg. Include a small turn in place before entering the next lane.
    prefix=[]
    if abs(goal-face)>.01:
        prefix=_lane(start,start,face,goal,side,style,False,ground)
        side=-prefix[-1][0]
    for first in (side,-side):
        lane=_lane(start,end,goal,goal,first,style,collect,ground)
        path=_separate(prefix+lane,planted,collect,ground)
        if path:return path
    raise ValueError('Kein kreuzungsfreier Schritt. Zwischenziel vor dem Richtungswechsel einfügen.')
