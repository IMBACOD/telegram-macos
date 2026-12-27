#!/usr/bin/env python3
"""Proposed no-build, offline Poll UI reproduction. Runtime not yet executed."""
import csv, io, json, os, re, subprocess, tempfile
from pathlib import Path
from PIL import Image

BINARY=Path("/app/Telegram-linux-x86_64/Telegram")
OUT=Path("/evidence")
OUT.mkdir(exist_ok=True)
REPORT={"source":"621d79db2bb90c9fd683ee9fe9f3e62583c0bc5a",
        "artifact_run":52173260138,"classification":"INCONCLUSIVE","captures":{}}

def capture(name, actions):
    """Each replay starts a fresh invented account; artifact evidence only."""
    with tempfile.TemporaryDirectory(prefix="telegram-synthetic-") as p:
        p=Path(p)
        environment=os.environ | {
            "HOME":str(p/"home"),"XDG_CONFIG_HOME":str(p/"config"),
            "XDG_DATA_HOME":str(p/"data"),"XDG_CACHE_HOME":str(p/"cache"),
            "XDG_RUNTIME_DIR":str(p/"runtime"),"TZ":"UTC",
            "TG_OFFLINE_SEED_MESSAGES":"1","LANG":"C.UTF-8"
        }
        for d in ("home","config","data","cache","runtime","account","seed"):
            (p/d).mkdir(mode=0o700)
        png=OUT/f"{name}.png"; tree=OUT/f"{name}.json"; log=OUT/f"{name}.log"
        cmd=["xvfb-run","-a","-s","-screen 0 1280x800x24","dbus-run-session","--",
             str(BINARY),"--root",str(p/"account"),"--sample",str(p/"seed"),"--day","--size","900x640",
             *actions,"--shot",str(png),"--tree",str(tree)]
        try:
            proc=subprocess.run(cmd,env=environment,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=70)
            log.write_bytes(proc.stdout)
            status=proc.returncode
        except subprocess.TimeoutExpired as e:
            log.write_bytes(e.stdout or b"")
            status=-1
        entry={"status":status,"steps":list(actions),"png":png.exists(),"tree":tree.exists()}
        REPORT["captures"][name]=entry
        if status or not png.exists() or not tree.exists(): return None
        # The screenshot, not only the tree, must prove controls visible.
        w,h=Image.open(png).size
        ocr=subprocess.run(["tesseract",str(png),"stdout","--psm","11","tsv"],capture_output=True,text=True,timeout=20,check=True)
        (OUT/f"{name}.tsv").write_text(ocr.stdout)
        rows=[r for r in csv.DictReader(io.StringIO(ocr.stdout),delimiter="\t",quoting=csv.QUOTE_NONE) if r.get("text","").strip()]
        entry["ocr_text"]=" ".join(r["text"] for r in rows)
        return json.loads(tree.read_text()),rows,(w,h)

def nodes(tree):
    if isinstance(tree,list):
        for x in tree: yield from nodes(x)
    elif isinstance(tree,dict):
        if "frame" in tree: yield tree
        for x in tree.values(): yield from nodes(x)
def visible(data,predicate):
    return [n for n in nodes(data[0]) if n.get("visible",True) and predicate(n)]
def require_screenshot_scale(data):
    # The verified 621d run captured 1800x1280 for --size 900x640.
    # Accept only equal integer 1x or 2x scales, never guessed pane geometry.
    W,H=data[2]
    if (W,H) not in ((900,640),(1800,1280)):
        raise RuntimeError(f"Unexpected screenshot dimensions {W}x{H}")
    return W/900,H/640
def ocr_point(data, word, region=(0,0,900,640)):
    sx,sy=require_screenshot_scale(data)
    points=[]
    for r in data[1]:
        if r.get("level")!="5" or r.get("text","").strip("()[]:,.").casefold()!=word.casefold():
            continue
        x,y,w,h=map(int,(r["left"],r["top"],r["width"],r["height"]))
        if w<=0 or h<=0:continue
        point=((x+w/2)/sx,(y+h/2)/sy)
        if region[0]<=point[0]<=region[2] and region[1]<=point[1]<=region[3]:
            points.append(point)
    if len(points)!=1: raise RuntimeError(f"Expected one visible OCR word {word!r} in {region}; got {len(points)}")
    x,y=points[0]
    return f"{round(x)},{round(y)}"
def click_node_global(node):
    x,y,w,h=node["frame"]
    if not (0<=x<x+w<=900 and 0<=y<y+h<=640):
        raise RuntimeError("Tree frame is not within logical full window")
    return f"{round(x+w/2)},{round(y+h/2)}"
def paperclip_point(data):
    # Real verified 621d tree: chat pane local x=0...600, host global x=300...900.
    require_screenshot_scale(data)
    root=visible(data,lambda n:n.get("depth")==0 and n.get("frame")==[0,0,900,640])
    pane=visible(data,lambda n:n.get("depth")==1 and n.get("frame")==[300,0,600,640])
    composer=visible(data,lambda n:n.get("id")=="screen.composer" and n.get("frame")==[0,0,600,640])
    attach=visible(data,lambda n:n.get("label")=="Send media" and n.get("role")=="button" and n.get("tappable") is True)
    glass=visible(data,lambda n:n.get("id")=="glass.attach")
    if not root or not pane or len(composer)!=1 or len(attach)!=1 or len(glass)!=1:
        raise RuntimeError("Cannot establish unique real attachment control and verified pane geometry")
    a,g,c=attach[0],glass[0],composer[0]
    if (a.get("frame")!=[12,588,40,40] or g.get("frame")!=a["frame"] or
        not a.get("path","").startswith(c["path"]+".") or not g.get("path","").startswith(c["path"]+".")):
        raise RuntimeError("Attachment button does not match verified chat-local glass control")
    point=(300+12+20,588+20)
    REPORT["attachment_control"]={"button":a,"glass":g,"composer":c,"pane_global":[300,0,600,640],"click":list(point)}
    return f"{point[0]},{point[1]}"
def poll_visible(data):
    if not data:return False
    text=" ".join(r["text"] for r in data[1]).casefold()
    return all(visible(data,lambda n:n.get("id")==i) for i in ("description","opt_1","opt_2","attach.opt_1")) and "new poll" in text and "description" in text

def route():
    # Report the exact requested direct route if it actually opens a visible modal.
    direct=["--open","poll.new","--wait","8"]
    data=capture("poll-direct",direct)
    if poll_visible(data):
        REPORT["route"]="direct --open poll.new (host binding must still be verified; no caller assumed)"
        return direct,data
    # Actual caller fallback: open a real sample chat instead of a mock document.
    steps=["--wait","8"]
    data=capture("sample-chat-list",steps)
    if not data:raise RuntimeError("Sample chat list failed")
    names=visible(data,lambda n:n.get("text")=="Message Lab")
    if len(names)!=1:raise RuntimeError("No unique Message Lab tree row")
    first=click_node_global(names[0])
    # Positive check screenshot visible at matching location.
    if "message lab" not in " ".join(x["text"] for x in data[1]).casefold():
        raise RuntimeError("Message Lab not visible in screenshot")
    steps+=["--click",first,"--wait","3"]
    data=capture("sample-message-lab",steps)
    if not data:raise RuntimeError("Real group chat failed")
    steps+=["--click",paperclip_point(data),"--wait","2"]
    data=capture("sample-attach-menu",steps)
    if not data:raise RuntimeError("Attachment menu not captured")
    # Menu point comes from actual screenshot, bounded right pane.
    menu_words={r.get("text","").strip("()[]:,.").casefold() for r in data[1] if r.get("level")=="5"}
    if not menu_words.intersection({"photo","photos","video","videos","file","files","location","article","checklist"}):
        raise RuntimeError("No corroborating attachment menu text in actual screenshot")
    steps+=["--click",ocr_point(data,"Poll",(300,0,900,640)),"--wait","3"]
    data=capture("poll-real-caller",steps)
    if not poll_visible(data):raise RuntimeError("Poll caller did not show visible complete form")
    REPORT["route"]="real Message Lab -> attachment menu -> Poll"
    return steps,data

def main():
    # Network-none Docker is the isolation boundary (also verify no external iface).
    ifaces=[x.name for x in Path("/sys/class/net").iterdir()]
    REPORT["network_interfaces"]=ifaces
    if set(ifaces)!={"lo"}: raise RuntimeError("Network isolation not verified")
    capture("network-longer-wait",["--open","settings.network_usage","--wait","12"])
    steps,data=route()
    # Confirm the description row is present in the tree, then derive click position
    # from that visible description label in the actual native screenshot.
    description=visible(data,lambda n:n.get("id")=="description")
    if len(description)!=1: raise RuntimeError("Description field ambiguous")
    REPORT["description_tree"]=description[0]
    point=ocr_point(data,"Description")
    REPORT["description_click"]=point
    seq=steps+["--click",point,"--wait","0.3","--key","tab","--wait","0.3","--type","Mon",
               "--wait","0.3","--key","return","--wait","0.3","--type","Tue","--wait","0.3",
               "--key","shift+tab","--wait","0.5"]
    # Stop BEFORE any next key and preserve focus screenshot.
    focus=capture("poll-stop-at-shift-tab",seq)
    if not focus:raise RuntimeError("Focus-stage replay did not complete")
    focus_text=REPORT["captures"]["poll-stop-at-shift-tab"]["ocr_text"]
    if "Mon" not in focus_text or "Tue" not in focus_text:
        raise RuntimeError("Positive control failed: Mon/Tue not both visible; don't interpret Space/Return")
    completed=[]
    for key,label in (("space","space"),("return","return"),("x","typed-x")):
        data=capture("poll-"+label,seq+(["--type",key] if label=="typed-x" else ["--key",key])+["--wait","1"])
        if not data:continue
        completed.append(label)
        txt=REPORT["captures"]["poll-"+label]["ocr_text"].casefold()
        REPORT["captures"]["poll-"+label]["menu_words"]=[w for w in ("photo","sticker","location") if w in txt]
        REPORT["captures"]["poll-"+label]["field_nodes"]=visible(data,lambda n:n.get("id") in ("description","opt_1","opt_2","attach.opt_1"))
    if len(completed)!=3:
        raise RuntimeError(f"Incomplete independent replays: {completed}")
    REPORT["classification"]="CAPTURED; inspect actual focus screenshot, menu screenshots and typed-x location before deciding bug; no automatic claim"

try: main()
except Exception as e: REPORT["reason"]=str(e)
finally:
    (OUT/"report.json").write_text(json.dumps(REPORT,indent=2,default=str))
    print(json.dumps(REPORT,indent=2,default=str))
