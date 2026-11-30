#!/usr/bin/env python3
"""Night survival patrol near world spawn: keep moving on high ground, scan sheep, never enter water."""
import json,time,urllib.request,math,random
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
random.seed()
t_end=time.time()+540   # ~9 min patrol; dawn sentinel handles the rest
base=st()
while time.time()<t_end:
    s=st()
    if s['health']<12: print("HP LOW %.0f %.0f %.0f"%(s['x'],s['y'],s['z']),flush=True)
    t=rpc('world.getTimeAndWeather')
    if t.get('dayTime',24000)<13000 and t.get('dayTime',0)>1000:
        print("DAYLIGHT, patrol done",flush=True); break
    r=rpc('perception.entities',{"radius":48})
    sh=[e for e in r.get('entities',[]) if 'sheep' in e.get('type','')]
    ho=[e for e in r.get('entities',[]) if 'phantom' in e.get('type','') or 'drowned' in e.get('type','')]
    if sh: print("SHEEP SPOTTED %d at %.0f %.0f %.0f"%(len(sh),s['x'],s['y'],s['z']),flush=True); break
    if ho: print("hostiles:%d (%.0f %.0f %.0f) keep moving"%(len(ho),s['x'],s['y'],s['z']),flush=True)
    # random walk on high ground; refuse water/ahead-low cells
    yaw=random.uniform(0,360)
    ax,az=int(s['x']+2*math.sin(math.radians(yaw))),int(s['z']-2*math.cos(math.radians(yaw)))
    ahead=cell(ax,int(s['y']),az); below=cell(ax,int(s['y'])-1,az)
    if (not ahead) and below:      # clear feet + solid ground = safe; water/void read as blocked
        burst(yaw,0.5)
    else:
        burst((yaw+180)%360,0.45)  # turn away from hazard
print("NIGHT_END %.0f %.0f %.0f hp %s"%(st()['x'],st()['y'],st()['z'],st()['health']),flush=True)
