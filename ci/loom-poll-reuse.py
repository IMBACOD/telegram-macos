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
        entry={"status":status,"steps":actions,"png":png.exists(),"tree":tree.exists()}
        REPORT["captures"][name]=entry
        if status or not png.exists() or not tree.exists(): return None
        # The screenshot, not only the tree, must prove controls visible.
        w,h=Image.open(png).size
        ocr=subprocess.run(["tesseract",str(png),"stdout","--psm","11","tsv"],capture_output=True,text=True,timeout=20,check=True)
        (OUT/f"{name}.tsv").write_text(ocr.stdout)
        rows=[r for r in csv.DictReader(io.StringIO(ocr.stdout),delimiter="\t") if r.get("text","").strip()]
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
def ocr_point(data, word):
    hits=[r for r in data[1] if r["text"].strip("()[]:,.").casefold()==word.casefold()]
    if len(hits)!=1: raise RuntimeError(f"Expected one visible OCR word {word!r}; got {len(hits)}")
    x,y,w,h=map(int,(hits[0]["left"],hits[0]["top"],hits[0]["width"],hits[0]["height"]))
    W,H=data[2]
    return f"{round((x+w/2)*900/W)},{round((y+h/2)*640/H)}"
def click_node_global(node):
    x,y,w,h=node["frame"]
    if not (0<=x<x+w<=900 and 0<=y<y+h<=640):
        raise RuntimeError("Tree frame is not within logical full window")
    return f"{round(x+w/2)},{round(y+h/2)}"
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
    attach=visible(data,lambda n:n.get("id")=="attach.button")
    # Do not assume pane-local frame positions are global; preserve evidence if uncertain.
    if len(attach)!=1:raise RuntimeError("No unique real attach.button tree control")
    x,y,w,h=attach[0]["frame"]
    if x<290 or y<300:raise RuntimeError("Attachment frame appears local/ambiguous; review actual screenshot before click")
    steps+=["--click",click_node_global(attach[0]),"--wait","2"]
    data=capture("sample-attach-menu",steps)
    if not data:raise RuntimeError("Attachment menu not captured")
    steps+=["--click",ocr_point(data,"Poll"),"--wait","3"]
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
    for key,label in (("space","space"),("return","return"),("x","typed-x")):
        data=capture("poll-"+label,seq+(["--type",key] if label=="typed-x" else ["--key",key])+["--wait","1"])
        if not data:continue
        txt=REPORT["captures"]["poll-"+label]["ocr_text"].casefold()
        REPORT["captures"]["poll-"+label]["menu_words"]=[w for w in ("photo","sticker","location") if w in txt]
        REPORT["captures"]["poll-"+label]["field_nodes"]=visible(data,lambda n:n.get("id") in ("description","opt_1","opt_2","attach.opt_1"))
    REPORT["classification"]="CAPTURED; inspect actual focus screenshot, menu screenshots and typed-x location before deciding bug; no automatic claim"

try: main()
except Exception as e: REPORT["reason"]=str(e)
finally:
    (OUT/"report.json").write_text(json.dumps(REPORT,indent=2,default=str))
    print(json.dumps(REPORT,indent=2,default=str))
