#!/usr/bin/env python3
"""BFS crawler: cached-block local pathfinding, follows path to target or explores farthest cell."""
import json,time,urllib.request,math,sys
from collections import deque
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),headers={'Authorization':'Bearer '+d['token'],'Content-Type':'application/json'},method='POST')
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
F=math.floor
def st(): return rpc('player.getState')
BC={}
import os
BADF="/tmp/mcbfs_bad.json"
BAD=set(tuple(v) for v in (json.load(open(BADF)) if os.path.exists(BADF) else []))
def cell(x,y,z):
    k=(x,y,z)
    if k not in BC:
        b=rpc('world.getBlock',{"x":x,"y":y,"z":z})
        BC[k]=None if (not isinstance(b,dict) or b.get('air')) else b.get('id','').replace('minecraft:','')
    return BC[k]
def open_cell(x,y,z):
    if (x,z) in BAD: return False
    c=cell(x,y,z)
    if c and 'water' in c: return False
    return (not c) and (not cell(x,y+1,z)) and bool(cell(x,y-1,z))
def burst(yaw_deg,dur=0.45,jump=True):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True})
    if jump: rpc('control.jumpOnce')
    time.sleep(dur); rpc('control.stop'); time.sleep(0.25)
def bfs(sx,sy,sz,TX,TZ,R=20,cap=1600):
    start=(sx,sy,sz); prev={start:None}; dq=deque([start]); best=start; bd=math.hypot(TX-sx,TZ-sz); n=0
    while dq and n<cap:
        x,y,z=dq.popleft(); n+=1
        for dx,dz in ((0,-1),(1,0),(0,1),(-1,0)):
            for dy in (0,-1,1):
                nx,ny,nz=x+dx,y+dy,z+dz
                if abs(nx-sx)>R or abs(nz-sz)>R: continue
                k=(nx,ny,nz)
                if k in prev or not open_cell(nx,ny,nz): continue
                prev[k]=(x,y,z)
                dd=math.hypot(TX-nx,TZ-nz)
                if dd<bd-0.5: best,bd=k,dd
                dq.append(k)
        if math.hypot(TX-x,TZ-z)<2.5 and (sx-TX)**2+(sz-TZ)**2>6:   # reached target cell region
            path=[]; c=(x,y,z)
            while c: path.append(c); c=prev[c]
            return list(reversed(path)),True
    path=[]; c=best
    while c: path.append(c); c=prev[c]
    return list(reversed(path)),False
TX,TZ=int(sys.argv[1]),int(sys.argv[2])
t_end=time.time()+float(sys.argv[3] if len(sys.argv)>3 else 600)
steps=0; last=st()
sm=st(); last_land=(F(sm['x']),F(sm['y']),F(sm['z']))
while time.time()<t_end:
    s=st()
    if math.hypot(s['x']-TX,s['z']-TZ)<2.5: print("ARRIVED %.1f %.1f %.1f"%(s['x'],s['y'],s['z']),flush=True); break
    sx,sy,sz=F(s['x']),F(s['y']),F(s['z'])
    if not s.get('inWater') and cell(sx,sy-1,sz): last_land=(sx,sy,sz)
    if not open_cell(sx,sy,sz):   # head just got blocked or standing odd; try y+1/y-1
        for yy in (sy+1,sy-1):
            if open_cell(sx,yy,sz): sy=yy; break
    path,reached=bfs(sx,sy,sz,TX,TZ)
    if len(path)<2: print("STUCK at",sx,sy,sz,"cache",len(BC),flush=True); break
    hop=path[min(5,len(path)-1)]
    r=rpc('nav.pathTo',{"x":hop[0],"y":hop[1],"z":hop[2],"reachRadius":1.4,"timeoutSeconds":8})
    if isinstance(r,dict) and r.get('_err'):
        nx,ny,nz=path[1]
        burst(math.degrees(math.atan2(-(nx+0.5-s['x']),nz+0.5-s['z']))%360,0.45)
    else:
        t0=time.time()
        while time.time()-t0<10:
            q=rpc('nav.status')
            if not (isinstance(q,dict) and q.get('active')): break
            time.sleep(0.4)
        rpc('nav.stop')
    steps+=1
    s2=st()
    if s2.get('inWater') or (cell(F(s2['x']),F(s2['y']),F(s2['z'])) or '').startswith('water') or s2['y']<last_land[1]-4:
        BAD.add((F(s2['x']),F(s2['z'])))
        json.dump(sorted(BAD),open(BADF,"w"))
        print("WATER GUARD at %.0f %.0f BLACKLISTED, back to %s bad=%d"%(s2['x'],s2['y'],last_land,len(BAD)),flush=True)
        rpc('nav.stop')
        rpc('nav.pathTo',{"x":last_land[0],"y":last_land[1],"z":last_land[2],"reachRadius":1.5,"timeoutSeconds":8})
        t0=time.time()
        while time.time()-t0<11:
            q=rpc('nav.status')
            if not (isinstance(q,dict) and q.get('active')): break
            time.sleep(0.4)
        rpc('nav.stop')
        s3=st()
        if s3.get('inWater') or math.hypot(s3['x']-last_land[0],s3['z']-last_land[2])>4:
            yaw=(math.degrees(math.atan2(-(last_land[0]+0.5-s3['x']),last_land[2]+0.5-s3['z']))+180)%360
            for off in (0,90,-90,180):
                burst((yaw+off)%360,0.7)
                s3=st()
                if not s3.get('inWater') and math.hypot(s3['x']-last_land[0],s3['z']-last_land[2])<4: break
            if s3.get('inWater'): print("CANT ESCAPE WATER",flush=True); break
    if math.hypot(s2['x']-s['x'],s2['z']-s['z'])<0.2:
        print("no-move step to (%d,%d,%d), retrying"%(nx,ny,nz),flush=True); time.sleep(0.4)
    if steps%8==0: print("step%d %.0f %.0f d2t %d cache %d%s"%(steps,s2['x'],s2['z'],math.hypot(TX-s2['x'],TZ-s2['z']),len(BC),"" if reached else " EXPLORE"),flush=True)
print("BFS_END %.1f %.1f %.1f hp %s"%(st()['x'],st()['y'],st()['z'],st()['health']),flush=True)
