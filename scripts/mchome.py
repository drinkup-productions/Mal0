#!/usr/bin/env python3
"""Walk from world spawn back to base, scanning for sheep en route."""
import json,time,urllib.request,math
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),
        headers={"Authorization":"Bearer "+d['token'],"Content-Type":"application/json"},method="POST")
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
def st(): return rpc('player.getState')
def burst(yaw_deg,dur=0.45):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.12)
def walkA(x,z,y,t=9):
    rpc('nav.pathTo',{"x":x,"y":y,"z":z,"reachRadius":1.5,"timeoutSeconds":t})
    t0=time.time()
    while time.time()-t0<t+2:
        q=rpc('nav.status')
        if not (isinstance(q,dict) and q.get('active')): break
        time.sleep(0.45)
    return st()
def scan_sheep():
    r=rpc('perception.entities',{"radius":48})
    return [e for e in r.get('entities',[]) if 'sheep' in e.get('type','')]
found=[]
for wx,wz,yh in [(-95,-70,72),(-80,-130,70),(-60,-190,70),(-35,-250,68),(-10,-300,66),(10,-340,70),(20,-370,74)]:
    s=walkA(wx,wz,yh)
    if math.hypot(s['x']-wx,s['z']-wz)>4:
        yaw=math.degrees(math.atan2(-(wx-s['x']),wz-s['z']))%360
        for _ in range(5): burst(yaw,0.5)
    s=st()
    if s['inWater']:
        print("water at %.0f %.0f %.0f - inland wiggle"%(s['x'],s['y'],s['z']),flush=True)
        for _ in range(4): burst(200,0.5)   # SW-ish back to land
    sh=scan_sheep()
    print("hop (%d,%d)->%.0f %.0f %.0f hp %s sheep:%d"%(wx,wz,s['x'],s['y'],s['z'],s['health'],len(sh)),flush=True)
    if len(sh)>=2: found=sh; break
    if s['health']<14: print("HP LOW pushing on, no water"); 
if found:
    killed=0
    for e in sorted(found,key=lambda e:(e['x']-st()['x'])**2+(e['z']-st()['z'])**2):
        if killed>=3: break
        for attempt in range(5):
            s=st(); dist=math.hypot(e['x']-s['x'],e['z']-s['z'])
            yaw=math.degrees(math.atan2(-(e['x']-s['x']),e['z']-s['z']))%360
            if dist>2.2: burst(yaw,min(dist*0.16,1.0))
            rpc('control.look',{"yaw":yaw,"pitch":0}); time.sleep(0.15)
            r=rpc('interact.attackEntity',{"targetUuid":e['uuid']})
            if isinstance(r,dict) and r.get('_err'): r=rpc('interact.attackEntity',{"uuid":e['uuid']})
            time.sleep(0.35)
            rr=rpc('perception.entities',{"radius":14})
            if not any(x.get('uuid')==e['uuid'] for x in rr.get('entities',[])):
                killed+=1; print("sheep",killed,flush=True); break
    for _ in range(8):
        r=rpc('perception.entities',{"radius":10})
        items=[e for e in r.get('entities',[]) if e.get('kind')=='item']
        if not items: break
        s=st(); e=min(items,key=lambda e:(e['x']-s['x'])**2+(e['z']-s['z'])**2)
        burst(math.degrees(math.atan2(-(e['x']-s['x']),e['z']-s['z']))%360,0.5)
    inv=rpc('player.getInventory')
    print("WOOL:",sum(i.get('count',1) for k in ('hotbar','main') for i in inv[k] if i['id']=='minecraft:wool'),flush=True)
print("HOME2_END %.0f %.0f %.0f"%tuple(st()[k] for k in ('x','y','z')),flush=True)
