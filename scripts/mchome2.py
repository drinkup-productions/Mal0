#!/usr/bin/env python3
"""Desert->base trek: short A* hops, nav.stop + manual bursts when refused."""
import json,time,urllib.request,math
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),
        headers={"Authorization":"Bearer "+d['token'],"Content-Type":"application/json"},method="POST")
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
def st(): return rpc('player.getState')
def burst(yaw_deg,dur=0.6):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.15)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.25)
HOME=(20,-377)
t_end=time.time()+1400
last=st()
while time.time()<t_end:
    s=st()
    dist=math.hypot(s['x']-HOME[0],s['z']-HOME[1])
    if dist<8: print("REACHED HOME %.0f %.0f %.0f"%(s['x'],s['y'],s['z']),flush=True); break
    r=rpc('perception.entities',{"radius":48})
    sh=[e for e in r.get('entities',[]) if 'sheep' in e.get('type','')]
    if len(sh)>=2: print("SHEEP %d at %.0f %.0f %.0f"%(len(sh),s['x'],s['y'],s['z']),flush=True); break
    tx=s['x']+(HOME[0]-s['x'])*min(1.0,14/max(dist,1)); tz=s['z']+(HOME[1]-s['z'])*min(1.0,14/max(dist,1))
    rpc('nav.pathTo',{"x":int(tx),"y":72,"z":int(tz),"reachRadius":1.5,"timeoutSeconds":8})
    t0=time.time()
    while time.time()-t0<10:
        q=rpc('nav.status')
        if not (isinstance(q,dict) and q.get('active')): break
        time.sleep(0.45)
    rpc('nav.stop')
    s2=st(); moved=math.hypot(s2['x']-s['x'],s2['z']-s['z'])
    if moved<2:
        yaw=math.degrees(math.atan2(-(HOME[0]-s2['x']),HOME[1]-s2['z']))%360
        for _ in range(4): burst(yaw,0.6)
        s3=st()
        if math.hypot(s3['x']-s2['x'],s3['z']-s2['z'])<0.5:
            burst((yaw+70)%360,0.6); burst(yaw,0.8)   # obstacle wiggle
    s=st()
    if math.hypot(s['x']-last['x'],s['z']-last['z'])>15:
        print("%.0f %.0f %.0f hp %s d2home %d"%(s['x'],s['y'],s['z'],s['health'],dist),flush=True)
        last=s
    if s['inWater']:
        for _ in range(3): burst(math.degrees(math.atan2(-(s['x']-last['x']),s['z']-last['z']))%360,0.5)
s=st(); print("TREK_END %.0f %.0f %.0f hp %s"%(s['x'],s['y'],s['z'],s['health']),flush=True)
