#!/usr/bin/env python3
"""Dig out of a slot: break foot-level block ahead(+down), step in, repeat. Soft terrain only."""
import json,time,urllib.request,math,sys
d=json.load(open('/home/labs/.mcpfabric/bridge.json'))
def rpc(m,p=None):
    req=urllib.request.Request(d['url']+'/rpc',data=json.dumps({"method":m,"params":p or {}}).encode(),headers={'Authorization':'Bearer '+d['token'],'Content-Type':'application/json'},method='POST')
    o=json.load(urllib.request.urlopen(req,timeout=15))
    return o.get('result') if o.get('ok') else {'_err':o.get('error')}
def st(): return rpc('player.getState')
def cell(x,y,z):
    b=rpc('world.getBlock',{"x":x,"y":y,"z":z})
    return None if (not isinstance(b,dict) or b.get('air')) else b.get('id','').replace('minecraft:','')
def burst(yaw_deg,dur=0.5):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.2)
def mine(x,y,z):
    c=cell(x,y,z)
    if not c: return True
    if any(h in c for h in ('water','lava')): return False
    rpc('interact.breakBlock',{"x":x,"y":y,"z":z})
    t0=time.time()
    while time.time()-t0<25 and cell(x,y,z)==c: time.sleep(0.4)
    return cell(x,y,z) is None
TX,TZ=int(sys.argv[1]),int(sys.argv[2])   # escape target (ruins)
t_end=time.time()+float(sys.argv[3] if len(sys.argv)>3 else 400)
while time.time()<t_end:
    s=st()
    if math.hypot(s['x']-TX,s['z']-TZ)<2.5: print("ARRIVED %.1f %.1f %.1f"%(s['x'],s['y'],s['z']),flush=True); break
    px,py,pz=s['x'],s['y'],s['z']
    yaw=math.degrees(math.atan2(-(TX-px),TZ-pz))%360
    fx,fz=math.floor(px-math.sin(math.radians(yaw))),math.floor(pz+math.cos(math.radians(yaw)))
    fy=math.floor(py)
    if cell(math.floor(px),fy+1,math.floor(pz)): mine(math.floor(px),fy+1,math.floor(pz))  # headroom first
    ok=mine(fx,fy,fz) or mine(fx,fy-1,fz)                          # tunnel forward, then down-step
    if not cell(fx,fy,fz): mine(fx,fy+1,fz)                        # clear next cell ceiling too
    burst(yaw,0.5)
    s2=st()
    if math.hypot(s2['x']-px,s2['z']-pz)<0.3 and not ok:
        for off in (90,-90,180):
            fx2,fz2=math.floor(px-math.sin(math.radians((yaw+off)%360))),math.floor(pz+math.cos(math.radians((yaw+off)%360)))
            if mine(fx2,fy,fz2) or mine(fx2,fy-1,fz2): burst((yaw+off)%360,0.5); break
    if s2['health']<14: print("HP LOW",s2['health'],flush=True)
print("DIG_END %.1f %.1f %.1f hp %s"%(st()['x'],st()['y'],st()['z'],st()['health']),flush=True)
