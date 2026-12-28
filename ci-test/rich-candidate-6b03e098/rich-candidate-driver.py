#!/usr/bin/env python3
"""Bounded replay of one invented Rich Export Lab. Real app only; no mocks.
Any ambiguous visual/accessibility state stops INCONCLUSIVE. Self-tests are guard tests, not app proof.
"""
import argparse, csv, io, json, os, re, shutil, signal, subprocess, sys, tempfile
from pathlib import Path
from dataclasses import dataclass
from PIL import Image

SIZE=(900,640); SCREEN=(0,0,*SIZE); CHAT=(300,0,600,640); LEFT=(0,0,300,640)
REPORT={'classification':'INCONCLUSIVE','diagnostic':'candidate-only real Linux HTML; not same-pin A/B, not speed','source':'6b03e09881da28914149402ee0d0fa8c43116260','captures':{},'actions':[]}
SEED_RE=re.compile(r'RichExportFixture: seeded peer [0-9]+ with 2 rich messages')
MARKER_RE=re.compile(r'RichExportDiagnostic: (?:rust answer mode=[012] complete=[01]|fallback mode=[012] complete=[01]|safe synthetic destination (?:initialized|accepted)|unsafe synthetic (?:destination|export options) refused)')
class Stop(RuntimeError): pass

def need(ok,reason):
    if not ok: raise Stop(reason)
def norm(s): return re.sub(r'[^a-z0-9]+',' ',str(s).casefold()).strip()
def compact(s): return re.sub(r'[^a-z0-9]','',str(s).casefold())
def frame(n):
    f=n.get('frame'); need(isinstance(f,list) and len(f)==4 and all(isinstance(v,(int,float)) and -10000<v<10000 for v in f),'invalid node frame'); return tuple(f)
def inrect(p,b): x,y,w,h=b; return x<=p[0]<=x+w and y<=p[1]<=y+h
def fits(a,b): return a[2]>0 and a[3]>0 and inrect(a[:2],b) and inrect((a[0]+a[2],a[1]+a[3]),b)
def center(a): return (round(a[0]+a[2]/2),round(a[1]+a[3]/2))
def move(a,o): return (a[0]+o[0],a[1]+o[1],a[2],a[3])
def click(a): return f'{a[0]},{a[1]}'

def group_nodes(tree):
    need(isinstance(tree,list) and all(isinstance(n,dict) for n in tree),'unexpected accessibility tree schema')
    groups=[]
    for n in tree:
        if n.get('depth')==0: groups.append([])
        need(bool(groups),'tree starts without a root')
        groups[-1].append(n)
    return groups
@dataclass
class Seen:
    tree:list; words:list; size:tuple
    def __post_init__(self):
        need(self.size in (SIZE,(1800,1280)), 'unexpected screenshot scale')
        self.scale=self.size[0]/SIZE[0]
        self.groups=group_nodes(self.tree)
    def nodes(self,pred): return [(g,n) for g in self.groups for n in g if n.get('visible') is True and pred(n)]
    def one(self,pred,reason):
        x=self.nodes(pred); need(len(x)==1,reason);return x[0]
    def lines(self,region):
        lines={}
        for r in self.words:
            if r.get('level')!='5' or not r.get('text','').strip():continue
            try:
                x,y,w,h=(int(r[k])/self.scale for k in ('left','top','width','height'))
                confidence=float(r.get('conf','-1'))
            except (ValueError,TypeError,KeyError):continue
            if confidence<25 or w<=0 or h<=0 or not inrect((x+w/2,y+h/2),region):continue
            key=tuple(r.get(k) for k in ('page_num','block_num','par_num','line_num'))
            lines.setdefault(key,[]).append((x,r['text']))
        return [' '.join(t for _,t in sorted(v)) for v in lines.values()]
    def has(self,phrase,region=SCREEN):
        p=compact(phrase); return any(p in compact(line) for line in self.lines(region))
    def anytext(self,phrase): return any(compact(phrase) in compact(str(n.get('text') or '')+' '+str(n.get('label') or '')) for n in self.tree)
    def root_size(self,g): return frame(g[0])
    def global_wrappers(self,w,h):
        points=set()
        for g in self.groups:
            if frame(g[0])!=SCREEN:continue
            for n in g:
                if n.get('depth')!=1 or n.get('visible') is not True: continue
                f=n.get('frame')
                if isinstance(f,list) and len(f)==4 and f[2:]==[w,h] and fits(tuple(f),CHAT):points.add(tuple(f))
        return points

def row_point(s, label='Rich Export Lab'):
    g,n=s.one(lambda n: norm(n.get('label'))==norm(label) and n.get('role')=='button' and n.get('tappable') is True,'expected unique real sample chat row')
    b=frame(n); need(fits(b,LEFT) and s.root_size(g) in (LEFT,SCREEN) and s.has(label,b),'sample row not corroborated in left pane'); return center(b)
def chat_verified(s):
    g,n=s.one(lambda n:n.get('id')=='glass.pill' and norm(n.get('label'))=='rich export lab' and n.get('role')=='button' and n.get('tappable') is True,'unique real Rich Export Lab header not found')
    b=move(frame(n),CHAT[:2]); need(fits(b,CHAT) and s.root_size(g)==(0,0,600,640) and s.has('Rich Export Lab',b),'rich header not corroborated')
    # First chat preview may show the preview sentinel instead of full title (the output must not).
    first=('RICH_EXPORT_FULL','PARTIAL_PREVIEW_MUST_NOT_EXPORT')
    need(any(s.anytext(t) for t in first) and s.anytext('RICH_EXPORT_INCOMPLETE'),'both synthetic messages not confirmed by actual chat tree')
    need(any(s.has(t,CHAT) for t in (*first,'RICH_EXPORT_INCOMPLETE')),'no visible rich fixture marker in chat screenshot')
def more_point(s):
    g,n=s.one(lambda n:n.get('id')=='cluster|menu' and norm(n.get('label'))=='more' and n.get('role')=='button' and n.get('tappable') is True,'unique actual More control unavailable')
    need(frame(n)==(544,12,44,40) and s.root_size(g)==(0,0,600,640) and s.has('Rich Export Lab',(300,0,600,80)),'More button geometry/header mismatch'); return center(move(frame(n),CHAT[:2]))
def menu_point(s,labels=('Export Chat History','Export History')):
    labels={norm(x) for x in labels}
    g,n=s.one(lambda n:norm(n.get('label')) in labels and n.get('role')=='menuItem' and n.get('tappable') is True,'unique accessible Export history menu item unavailable')
    rg=frame(g[0]);f=frame(n);need(rg[:2]==(0,0) and fits(f,rg),'native menu local geometry mismatch')
    hits=[]
    for b in s.global_wrappers(*rg[2:]):
        z=move(f,b[:2]);
        if fits(z,b) and s.has(n.get('label'),z): hits.append(center(z))
    need(len(set(hits))==1,'menu item global wrapper not uniquely corroborated by OCR')
    return hits[0]

def modal(s,titles=('Export Chat',)):
    g,r=s.one(lambda n:n.get('id')=='modal.root','expected unique modal root')
    need(frame(r)==SCREEN and s.root_size(g)==SCREEN,'unexpected modal root')
    container=[n for n in g if n.get('id')=='modal.container' and n.get('visible') is True]
    title=[n for n in g if n.get('id')=='modal.title' and n.get('visible') is True]
    need(len(container)==len(title)==1,'modal container/title ambiguous')
    box=frame(container[0]); t=title[0]; title_name=str(t.get('text') or t.get('label') or '')
    need(norm(title_name) in {norm(v) for v in titles} and fits(box,SCREEN) and fits(frame(t),box) and s.has(title_name,frame(t)),'actual export modal title and geometry unconfirmed')
    return g,box

def modal_node(s,id,roles):
    g,box=modal(s)
    h,n=s.one(lambda n:n.get('id')==id and n.get('role') in roles and n.get('tappable') is True,'unique accessible export control missing: '+id)
    f=frame(n)
    if h is g: b=f
    else:
        need(frame(h[0])==(0,0,box[2],box[3]) and fits(f,frame(h[0])),'form-local geometry unconfirmed: '+id); b=move(f,box[:2])
    need(fits(b,box),'export control outside modal: '+id);return n,b,box

def state(n):
    v=n.get('value')
    if v is True or v==1 or v=='true' or v=='on':return True
    if v is False or v==0 or v=='false' or v=='off':return False
    raise Stop('unconfirmed accessible switch state')
def switch_point(s,id,want):
    n,b,box=modal_node(s,id,('switch',))
    on=state(n); label=str(n.get('label') or '')
    row=(box[0],max(box[1],b[1]-12),box[2],min(box[1]+box[3],b[1]+b[3]+12)-max(box[1],b[1]-12))
    if id=='allMedia':
        need(('7/7' if on else '0/7') in label and s.has('7/7' if on else '0/7',row),'media count/state not corroborated')
        title=label.rsplit(',',1)[0].strip();need(bool(title) and s.has(title,row),'media label not corroborated')
    else:
        need('encrypt' in norm(label) and s.has(label,row),'encryption switch label not corroborated')
    return None if on==want else center(b)
def destination(s,markers):
    _,box=modal(s)
    need('RichExportDiagnostic: safe synthetic destination initialized' in markers and not any('unsafe synthetic' in x for x in markers),'debug safe synthetic destination initialization not seen')
    need(s.anytext('RichDiagnosticExport') and s.has('RichDiagnosticExport',box),'explicit expected destination basename not visible in export modal')
    need(len(s.nodes(lambda n:n.get('id')=='folder' and n.get('tappable') is True))==1,'folder row missing or ambiguous')
def export_point(s):
    n,b,_=modal_node(s,'modal.accept',('button',));need(norm(n.get('label'))=='export' and s.has('Export',b),'actual Export primary unconfirmed');return center(b)

def safe_markers(raw):
    out=[]
    for line in raw.decode('utf-8','replace').splitlines():
        if SEED_RE.search(line):out.append('RichExportFixture: seeded invented peer with 2 rich messages')
        for m in MARKER_RE.finditer(line):out.append(m.group(0))
    return out

def run_process(cmd,env,timeout):
    p=subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    try: data,_=p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid,signal.SIGKILL);data,_=p.communicate();return -1,data
    try: os.killpg(p.pid,0)
    except ProcessLookupError:return p.returncode,data
    # The replay must not leave a process using the disposable account.
    try: os.killpg(p.pid,signal.SIGKILL)
    except ProcessLookupError: pass
    return -2,data

class Replay:
    def __init__(self,outer,binary,out):self.outer=outer;self.session=outer/'session';self.binary=binary;self.out=out;self.seq=['--wait','8'];self.count=0
    def step(self,point,wait=3):
        need(inrect(point,SCREEN),'click outside full screenshot'); self.seq+=['--click',click(point),'--wait',str(wait)];REPORT['actions'].append(list(point))
    def capture(self,name,final=False):
        self.count+=1;need(self.count<=8,'bounded replay count exceeded')
        p=self.session
        if p.exists():shutil.rmtree(p)
        p.mkdir(mode=0o700)
        for n in ('home','config','data','cache','runtime','account','seed','capture'):(p/n).mkdir(mode=0o700)
        target=p/'home'/'Downloads'/'RichDiagnosticExport';target.mkdir(parents=True,mode=0o700)
        (p/'config'/'user-dirs.dirs').write_text('XDG_DOWNLOAD_DIR="$HOME/Downloads"\n')
        env=os.environ.copy(); env.update({'HOME':str(p/'home'),'XDG_CONFIG_HOME':str(p/'config'),'XDG_DATA_HOME':str(p/'data'),'XDG_CACHE_HOME':str(p/'cache'),'XDG_RUNTIME_DIR':str(p/'runtime'),'TZ':'UTC','LANG':'C.UTF-8','TMPDIR':str(p/'runtime'),'TG_OFFLINE_SEED_RICH_EXPORT':'1','TG_OFFLINE_RICH_EXPORT_DIR':str(target)})
        # No inherited sample-control override, private network runtime, only the sample fixture.
        for k in list(env):
            if k.startswith('TG_OFFLINE_SEED_') and k!='TG_OFFLINE_SEED_RICH_EXPORT':env.pop(k,None)
        png=p/'capture'/'view.png';tree=p/'capture'/'tree.json'
        cmd=['xvfb-run','-a','-s','-screen 0 1280x800x24','dbus-run-session','--',str(self.binary),'--root',str(p/'account'),'--sample',str(p/'seed'),'--day','--size','900x640',*self.seq,'--shot',str(png),'--tree',str(tree)]
        status,raw=run_process(cmd,env,85);marks=safe_markers(raw)
        entry={'status':status,'seeded':marks.count('RichExportFixture: seeded invented peer with 2 rich messages')==1,'markers':marks,'actions':list(self.seq)};REPORT['captures'][name]=entry
        log=self.out/(name+'.log');log.write_text('\n'.join(marks)+'\n')
        need(entry['seeded'],'invented fixture creation could not be established')
        # Only selected fake-sample capture; do not copy private raw log/tree or any profile files.
        if png.is_file() and not png.is_symlink():
            with Image.open(png) as im: im.verify()
            shutil.copyfile(png,self.out/(name+'.png'))
        need(status==0 and png.is_file() and tree.is_file(),'app replay did not complete with screenshot/tree')
        data=json.loads(tree.read_text());w,h=Image.open(png).size
        o=subprocess.run(['tesseract',str(png),'stdout','--psm','11','tsv'],capture_output=True,text=True,timeout=20,check=True)
        rows=list(csv.DictReader(io.StringIO(o.stdout),delimiter='\t',quoting=csv.QUOTE_NONE));seen=Seen(data,rows,(w,h))
        # Preserve only narrowly selected synthetic control metadata. Never dump a raw tree or OCR output.
        fields=[]
        for n in data:
            ident=n.get('id');label=n.get('label',''); role=n.get('role','')
            if ident in ('glass.pill','cluster|menu','modal.root','modal.container','modal.title','allMedia','encrypted','folder','modal.accept') or role=='menuItem':
                fields.append({k:(n[k].replace(str(p),'[SYNTHETIC]') if isinstance(n[k],str) else n[k]) for k in ('id','label','role','frame','visible','tappable','value') if k in n})
        entry['selected_controls']=fields[:40]
        if final:
            need(marks.count('RichExportDiagnostic: safe synthetic destination accepted')==1,'export selected options/destination not accepted by diagnostic guard')
            expected=target/'ChatExport_Rich Export Lab'/'messages.html'
            need(expected.resolve()==expected and expected.is_file() and not expected.is_symlink() and 0<expected.stat().st_size<=8*1024*1024,'exact new synthetic export HTML not created')
            body=expected.read_bytes();need(body.rstrip().endswith(b'</html>'),'export HTML footer absent');need(str(p).encode() not in body and b'Rich Export Lab' in body,'unexpected private path or missing synthetic chat title in actual export')
            # Validator reads only this actual synthetic output, not DB, profile, or other files.
            tempdir=p/'capture'/'check';tempdir.mkdir(mode=0o700);(tempdir/'messages.html').write_bytes(body)
            v=subprocess.run([sys.executable,'-E',str(Path(__file__).with_name('verify_candidate.py')),str(tempdir),str(log)],capture_output=True,text=True,timeout=10)
            need(v.returncode==0,'actual HTML/accepted Rust marker validation failed')
            (self.out/'messages.html').write_bytes(body);entry['validator']=v.stdout.strip();
            entry['completion_visible']=any(seen.has(q) for q in ('Chat history exported successfully',))
            REPORT['classification']='CANDIDATE_ACTUAL_RUST_HTML_CONFIRMED';REPORT['limitations']='Actual two-page candidate export; completion toast may be absent after wait. No same-pin whole-app parity, speed or JSON UI claim.'
        return seen,marks

def main(args):
    out=Path(args.out);binary=Path(args.binary);need(out==Path('/evidence') and binary==Path('/app/Telegram-linux-x86_64/Telegram'),'unexpected mounted executable/evidence path');need(out.is_dir() and not out.is_symlink() and not any(out.iterdir()),'evidence directory must be empty and safe');need(binary.is_file() and os.access(binary,os.X_OK),'candidate executable missing');need(set(x.name for x in Path('/sys/class/net').iterdir())=={'lo'},'runtime network isolation missing')
    with tempfile.TemporaryDirectory(prefix='rich-candidate-',dir='/tmp') as tmp:
        r=Replay(Path(tmp),binary,out)
        s,_=r.capture('01-seeded');r.step(row_point(s));s,_=r.capture('02-chat');chat_verified(s);r.step(more_point(s),2);s,_=r.capture('03-more');r.step(menu_point(s),3);s,m=r.capture('04-export-form');destination(s,m)
        q=switch_point(s,'allMedia',False)
        if q is not None:r.step(q,1);s,m=r.capture('05-no-media')
        need(switch_point(s,'allMedia',False) is None,'all media still enabled');destination(s,m)
        q=switch_point(s,'encrypted',False)
        if q is not None:r.step(q,1);s,m=r.capture('06-plain-html')
        need(switch_point(s,'encrypted',False) is None and switch_point(s,'allMedia',False) is None,'export option guard failed');destination(s,m)
        r.step(export_point(s),8);r.capture('07-export-result',final=True)

def fixture(path,name):
    p=Path(path); tree=json.loads((p/(name+'.json')).read_text()); png=p/(name+'.png'); size=Image.open(png).size;rows=list(csv.DictReader(io.StringIO((p/(name+'.tsv')).read_text()),delimiter='\t',quoting=csv.QUOTE_NONE));return Seen(tree,rows,size)
def selftest(path):
    # Positive prior **real** Poll screenshot/tree demonstrates geometry guard, not Rich functionality.
    s=fixture(path,'sample-attach-menu'); q=menu_point(s,('Poll',));need(inrect(q,(334,386,140,234)),'actual prior Poll menu point out of expected real wrapper')
    n=next(n for n in s.tree if n.get('label')=='Poll' and n.get('role')=='menuItem');orig=n['tappable']; n['tappable']=False
    try:menu_point(s,('Poll',));raise AssertionError('non-tappable menu accepted')
    except Stop:pass
    n['tappable']=orig
    try:menu_point(s,('Nonexistent',));raise AssertionError('absent control accepted')
    except Stop:pass
    g=next(g for g in s.groups if n in g); g.append(dict(n))
    try:menu_point(s,('Poll',));raise AssertionError('duplicate accessible item accepted')
    except Stop:pass
    g.pop()
    old=s.words;s.words=[]
    try:menu_point(s,('Poll',));raise AssertionError('unconfirmed OCR accepted')
    except Stop:pass
    s.words=old
    need(safe_markers(b'junk secret\nRichExportDiagnostic: fallback mode=1 complete=0 path=/private\n')==['RichExportDiagnostic: fallback mode=1 complete=0'],'marker sanitization failed')
    for raw in (b'RichExportFixture: seeded peer 7770400 with 2 rich messages',b'RichExportFixture: seeded peer 7770400 with 3 rich messages'):
        marks=safe_markers(raw);need(bool(marks)==(b'with 2' in raw),'seed check failed')
    r=fixture(path,'sample-chat-list');need(row_point(r,'Message Lab')==(150,125),'actual prior sample row map failed')
    m=fixture(path,'poll-real-caller');_,box=modal(m,('New Poll',));need(box==(280,37,340,566),'actual modal container not mapped')
    try:modal(m);raise AssertionError('wrong modal title accepted')
    except Stop:pass
    print('PASS: prior actual sample row, menu and modal geometry; non-tappable, absent, duplicate, missing OCR, wrong modal/seed and log sanitization reject; not Rich execution')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--binary',default='/app/Telegram-linux-x86_64/Telegram');p.add_argument('--out',default='/evidence');p.add_argument('--self-test');a=p.parse_args()
    if a.self_test:selftest(a.self_test);sys.exit(0)
    try:main(a)
    except (Stop,subprocess.SubprocessError,OSError,ValueError,TypeError,AssertionError) as e:
        REPORT['reason']=str(e) if isinstance(e,Stop) else type(e).__name__
    finally:
        # Output path validated before writing a report; no guessing alternate destination.
        out=Path(a.out)
        if out==Path('/evidence') and out.is_dir() and not out.is_symlink() and not (out/'report.json').exists():(out/'report.json').write_text(json.dumps(REPORT,indent=2))
        print(json.dumps(REPORT,indent=2))
        sys.exit(0 if REPORT['classification']=='CANDIDATE_ACTUAL_RUST_HTML_CONFIRMED' else 1)
