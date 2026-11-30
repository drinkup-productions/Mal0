#!/usr/bin/env python3
"""Crawler: 8-neighbor probe (floor() coords), step toward target via open cells, mine when boxed in."""
import json,time,urllib.request,math,sys
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),headers={'Authorization':'Bearer '+d['token'],'Content-Type':'application/json'},method='POST')
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
def st(): return rpc('player.getState')
F=math.floor
def cell(x,y,z):
    b=rpc('world.getBlock',{"x":x,"y":y,"z":z})
    return None if (not isinstance(b,dict) or b.get('air')) else b.get('id','').replace('minecraft:','')
def mine(x,y,z):
    c=cell(x,y,z)
    if not c: return True
    if any(h in c for h in ('water','lava')): return False
    rpc('interact.breakBlock',{"x":x,"y":y,"z":z})
    t0=time.time()
    while time.time()-t0<30 and cell(x,y,z)==c: time.sleep(0.4)
    return cell(x,y,z) is None
def burst(yaw_deg,dur=0.5):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.2)
def open_cell(x,y,z):   # standable: feet air, floor below; head may be low ceiling (crouch-walk)
    return (not cell(x,y,z)) and bool(cell(x,y-1,z))
TX,TZ=int(sys.argv[1]),int(sys.argv[2])
stuck=0; last=None; yaw=0
from collections import deque
visited=deque(maxlen=6)
t_end=time.time()+float(sys.argv[3] if len(sys.argv)>3 else 400)
while time.time()<t_end:
    s=st()
    if math.hypot(s['x']-TX,s['z']-TZ)<2.5: print("ARRIVED %.1f %.1f %.1f"%(s['x'],s['y'],s['z']),flush=True); break
    px,py,pz=F(s['x']),F(s['y']),F(s['z'])
    cands=[]
    for dx,dz in ((0,-1),(1,0),(0,1),(-1,0)):   # orthogonals only; diagonals need both walls open anyway
            x,z=px+dx,pz+dz
            dy=0
            if open_cell(x,py,z): dy=0
            elif open_cell(x,py-1,z): dy=-1
            else: continue
            dd=math.hypot(TX-(x+0.5),TZ-(z+0.5))
            if (x,z) in visited: dd+=12   # anti-oscillation: avoid recent cells
            cands.append((dd,x,py+dy,z))
    if cands:
        dd,x,y,z=min(cands)
        visited.append((x,z))
        yaw=math.degrees(math.atan2(-(x+0.5-s['x']),z+0.5-s['z']))%360
        burst(yaw,0.55)
    else:   # boxed in: mine the target-facing cell at feet+head then its floor-step
        yaw=math.degrees(math.atan2(-(TX-s['x']),TZ-s['z']))%360
        fx,fz=F(s['x']-math.sin(math.radians(yaw))),F(s['z']+math.cos(math.radians(yaw)))
        mine(fx,py+1,fz); ok=mine(fx,py,fz)
        if not ok:  # try digging a step down toward target
            mine(fx,py-1,fz) and cell(fx,py,fz)==None
        burst(yaw,0.55)
    s2=st()
    if last is not None and math.hypot(s2['x']-last['x'],s2['z']-last['z'])>8:
        print("prog %.0f %.0f %.0f d2t %d"%(s2['x'],s2['y'],s2['z'],math.hypot(TX-s2['x'],TZ-s2['z'])),flush=True)
    if math.hypot(s2['x']-s['x'],s2['z']-s['z'])<0.25:
        stuck+=1
        if stuck>=2:   # escape: burst perpendicular both ways, then reverse
            yaw2=(yaw+90)%360
            burst(yaw2,0.7); s3=st()
            if math.hypot(s3['x']-s2['x'],s3['z']-s2['z'])<0.25: burst((yaw+270)%360,0.7)
            stuck=0
    else: stuck=0; last=s
print("CRAWL_END %.1f %.1f %.1f hp %s"%(st()['x'],st()['y'],st()['z'],st()['health']),flush=True)
