#!/usr/bin/env python3
"""Manual-only walker: never touches nav. Bursts + wiggle, water-refusal."""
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
def burst(yaw_deg,dur=0.7):
    rpc('control.look',{"yaw":yaw_deg%360,"pitch":0}); time.sleep(0.12)
    rpc('control.setInput',{"forward":True}); time.sleep(dur); rpc('control.stop'); time.sleep(0.25)
def safe(ax,az,y):
    x,z=math.floor(ax),math.floor(az)
    if cell(x,int(y),z): return False          # wall at feet
    return bool(cell(x,int(y)-1,z) or cell(x,int(y)-2,z))  # floor now or one step down
TX,TZ=int(sys.argv[1]),int(sys.argv[2])
t_end=time.time()+float(sys.argv[3] if len(sys.argv)>3 else 400)
stuck=0; last=st()
while time.time()<t_end:
    s=st(); dist=math.hypot(s['x']-TX,s['z']-TZ)
    if dist<2.5: print("ARRIVED %.1f %.1f %.1f"%(s['x'],s['y'],s['z']),flush=True); break
    yaw=math.degrees(math.atan2(-(TX-s['x']),TZ-s['z']))%360
    ax,az=s['x']-1.5*math.sin(math.radians(yaw)),s['z']+1.5*math.cos(math.radians(yaw))
    if not safe(ax,az,s['y']): yaw=(yaw+90)%360   # detour around hazard/wall
    burst(yaw,min(dist*0.25,0.8))
    s2=st()
    if math.hypot(s2['x']-s['x'],s2['z']-s['z'])<0.3:
        stuck+=1
        if stuck>3:   # desperate: accept a 2-step drop toward target
            burst(yaw,0.9)
            s2=st()
            if math.hypot(s2['x']-s['x'],s2['z']-s['z'])<0.3:
                for off in (100,-100,150): burst((yaw+off)%360,0.5)
        if stuck>8: print("GIVEUP %.1f %.1f %.1f"%(s2['x'],s2['y'],s2['z']),flush=True); break
    else: stuck=0
print("WALK_END %.1f %.1f %.1f hp %s"%(st()['x'],st()['y'],st()['z'],st()['health']),flush=True)
