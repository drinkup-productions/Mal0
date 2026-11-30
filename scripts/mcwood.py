#!/usr/bin/env python3
"""Trek west to trees, fell one for logs, return to river west bank."""
import json,time,urllib.request,math
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),
        headers={"Authorization":"Bearer "+d["token"],"Content-Type":"application/json"},method="POST")
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
def st(): return rpc('player.getState')
def cell(x,y,z):
    b=rpc('world.getBlock',{"x":x,"y":y,"z":z})
    return None if (not isinstance(b,dict) or b.get('air')) else b.get('id','').replace('minecraft:','')
def burst(yaw_deg,dur=0.5):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.2)
def walkA(x,z,y,t=9):
    rpc('nav.pathTo',{"x":x,"y":y,"z":z,"reachRadius":1.5,"timeoutSeconds":t})
    t0=time.time()
    while time.time()-t0<t+2:
        q=rpc('nav.status')
        if not (isinstance(q,dict) and q.get('active')): break
        time.sleep(0.45)
    rpc('nav.stop')
    return st()
def logs():
    inv=rpc('player.getInventory')
    return sum(i.get('count',1) for k in ('hotbar','main') for i in inv[k] if i['id'].endswith('_log'))
TREE=(-227,-46)   # 4-tall trunk per scan
s=st(); print("start %.0f %.0f %.0f"%(s['x'],s['y'],s['z']),flush=True)
for wx,wz in [(-190,-46),(-227,-46)]:
    s=walkA(wx,wz,72)
    if math.hypot(s['x']-wx,s['z']-wz)>4:
        yaw=math.degrees(math.atan2(-(wx-s['x']),wz-s['z']))%360
        for _ in range(5): burst(yaw,0.5)
    s=st(); print("hop -> %.0f %.0f %.0f hp %s"%(s['x'],s['y'],s['z'],s['health']),flush=True)
# fell tree: find nearest log column within 3
best=None
for dx in range(-3,4):
    for dz in range(-3,4):
        x,z=int(s['x'])+dx,int(s['z'])+dz
        for yy in range(74,65,-1):
            c=cell(x,yy,z)
            if c and c.endswith('_log'): best=(x,z); break
        if best: break
    if best: break
print("tree at",best,"logs so far:",logs(),flush=True)
if best:
    x,z=best
    for y in range(72,80):
        c=cell(x,y,z)
        if not c or not c.endswith('_log'): continue
        rpc('interact.breakBlock',{"x":x,"y":y,"z":z})
        t0=time.time()
        while time.time()-t0<12 and cell(x,y,z): time.sleep(0.5)
    for _ in range(8):
        r=rpc('perception.entities',{"radius":10})
        items=[e for e in r.get('entities',[]) if e.get('kind')=='item']
        if not items: break
        s=st(); e=min(items,key=lambda e:(e['x']-s['x'])**2+(e['z']-s['z'])**2)
        burst(math.degrees(math.atan2(-(e['x']-s['x']),e['z']-s['z']))%360,0.5)
print("LOGS:",logs(),flush=True)
