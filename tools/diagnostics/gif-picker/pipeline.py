#!/usr/bin/env python3
"""GIF picker targeted Linux diagnostic. Only execute on a disposable pinned checkout.
No GitHub actions/dispatch, packaging or public write. Actual builds require --execute.
"""
import argparse,contextlib,hashlib,json,os,pathlib,re,shutil,signal,subprocess,sys,time
import net_guard
HERE=pathlib.Path(__file__).resolve().parent
PINS=json.loads((HERE/'pins.json').read_text())
BASE=PINS['fresh']['app']
GIF_PATHS=list(PINS['swiftBlobs'])
SOURCE_MATCH=json.loads((HERE/'source-snapshots.json').read_text())
PKG='packages/AppWiring/Package.swift'
DRIVER='packages/AppWiring/Tests/AppWiringTests/GifDecodedPickerDriverTests.swift'
FRAMES='packages/Loom/Sources/LoomUI/Portable/ScreenFrames.swift'
PROFILE=PINS['swift_image']
SIDES=('base','v6','candidate')
GIB=1<<30
def sha(path):
    h=hashlib.sha256()
    with pathlib.Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''): h.update(chunk)
    return h.hexdigest()
def engine_source_digest(engine):
    result=hashlib.sha256()
    roots=['Package.swift','.cargo','Sources','Tests','native','engine']
    files=[]
    for name in roots:
        root=engine/name
        if root.is_file() or root.is_symlink(): files.append(root)
        elif root.exists(): files.extend(x for x in root.rglob('*') if (x.is_file() or x.is_symlink()) and not any(part in ('target','.build','cache') for part in x.relative_to(root).parts))
    for p in sorted(files,key=lambda x:str(x.relative_to(engine))):
        name=str(p.relative_to(engine));result.update(name.encode()+b'\0')
        if p.is_symlink():result.update(os.readlink(p).encode()+b'\0')
        if p.is_file():result.update(bytes.fromhex(sha(p)))
    return result.hexdigest()
def directory_digest(folder):
    result=hashlib.sha256()
    for p in sorted(folder.rglob('*')):
        if p.is_file(): result.update(str(p.relative_to(folder)).encode()+b'\0'+bytes.fromhex(sha(p)))
    return result.hexdigest()
def git(tree,*args):
    return subprocess.check_output(['git','-C',str(tree),*args],text=True).strip()
def expected_path(tree,rev,path,expected):
    actual=git(tree,'rev-parse',rev+':'+path)
    if actual!=expected: raise ValueError(f'wrong source object {path}: {actual}, expected {expected}')
def audit(tree):
    for path,blob in PINS['swiftBlobs'].items(): expected_path(tree,BASE,path,blob)
    for path,obj in PINS['fresh']['objects'].items(): expected_path(tree,BASE,path,obj)
    print(f'AUDIT_OK exact tree {BASE}: {len(PINS["swiftBlobs"])} Swift blobs + {len(PINS["fresh"]["objects"])} native/source objects')
def fixture_hashes():
    for line in (HERE/'SHA256SUMS').read_text().splitlines():
        digest,name=line.split('  ',1)
        if sha(HERE/name)!=digest: raise ValueError('diagnostic asset hash mismatch '+name)
def check_snapshot(tree,side):
    expected=SOURCE_MATCH[side]
    actual={p:sha(tree/p) if (tree/p).is_file() else None for p in GIF_PATHS}
    if expected!=actual: raise ValueError(f'{side} source snapshot mismatch: {[(p,actual[p],expected[p]) for p in actual if actual[p]!=expected[p]]}')
    return actual
def check_clean(tree):
    if git(tree,'rev-parse','HEAD')!=BASE: raise ValueError('actual checkout HEAD is not pinned app')
    if git(tree,'status','--porcelain','--untracked-files=normal','--ignore-submodules=all'): raise ValueError('require fresh disposable checkout with no pre-existing modifications')
    for path,expected in PINS['submodules'].items():
        if git(tree/path,'rev-parse','HEAD')!=expected: raise ValueError('wrong public submodule '+path)
        if path!='submodules/telegram-ios' and git(tree/path,'status','--porcelain','--untracked-files=normal','--ignore-submodules=all'): raise ValueError('dirty submodule '+path)
    for path,expected in PINS['engineChildren'].items():
        ep=tree/'submodules/telegram-ios'/path
        if git(ep,'rev-parse','HEAD')!=expected or git(ep,'status','--porcelain','--untracked-files=normal','--ignore-submodules=all'): raise ValueError('wrong or dirty engine submodule '+path)
    if git(tree/'submodules/telegram-ios','status','--porcelain','--untracked-files=normal','--ignore-submodules=all'): raise ValueError('dirty public engine checkout')
    if (tree/DRIVER).exists(): raise ValueError('diagnostic driver already exists')
    if sha(tree/PKG)!=sha(HERE/'AppWiring.Package.upstream.swift') or sha(tree/FRAMES)!=sha(HERE/'ScreenFrames.upstream.swift'): raise ValueError('manifest or Loom clock source changed')
    check_snapshot(tree,'base')
def requirements(tree,work,*,native_reuse):
    commands=('swift','cargo','rustup','git','gcc','g++','clang-18','clang++-18','ld.lld-18','llvm-ar-18','cmake','ninja','nasm','make','meson','gperf','pkg-config','readelf','ldd','python3','perl','timeout')
    missing=[c for c in commands if shutil.which(c) is None]
    if missing: raise RuntimeError('BLOCKED missing required compiler/tools: '+', '.join(missing))
    swift=subprocess.check_output(['swift','--version'],text=True)
    if not re.search(r'Swift version 6\.4\.4\b',swift): raise RuntimeError('BLOCKED Swift 6.4.4 required; found '+swift.splitlines()[0])
    if sys.platform!='linux' or os.uname().machine!='x86_64': raise RuntimeError('BLOCKED must be Linux x86_64 same as baseline')
    if os.environ.get('GIF_SWIFT_IMAGE')!=PROFILE: raise RuntimeError('BLOCKED export GIF_SWIFT_IMAGE with documented pinned official Swift image in actual container')
    try:
        from PIL import Image
    except ImportError as e: raise RuntimeError('BLOCKED Python Pillow needed to verify actual pixel rasters') from e
    need=(20 if native_reuse else 32)*GIB
    for place in (tree,work):
        free=shutil.disk_usage(place).free
        if free<need: raise RuntimeError(f'BLOCKED {place} has {free/GIB:.1f} GiB free, need planning guard {need/GIB:.0f} GiB')
    return swift
class Pipeline:
    def __init__(self,a,resume=False):
        self.a=a;self.tree=a.tree.resolve();self.work=a.work.resolve();self.deadline=time.monotonic()+a.budget_seconds
        self.work.mkdir(parents=True,exist_ok=resume)
        self.logs=self.work/'logs';self.logs.mkdir(exist_ok=resume)
        if resume:
            saved=json.loads((self.work/'run-state.json').read_text())
            if saved.get('pin')!=BASE or saved.get('profile')!=a.profile: raise RuntimeError('resume pin/profile mismatch')
            self.events=saved['events']
        else: self.events=[]
        self.engine=self.work/'engine' if not a.reuse_native else a.reuse_native.resolve()/'engine'
        self.helpers=self.work/'helpers' if not a.reuse_native else a.reuse_native.resolve()/'helpers'
        self.bridge=self.tree/'rust/app/build/libloom_bridge.a'
        self.calls=self.tree/'core-xprojects/calls/build/x64/lib'
        self.ffmpeg=self.tree/'core-xprojects/ffmpeg/build/x64'
        self.cache=self.work/'appwiring-build'
        self.env=os.environ.copy()
        for key in ('TELEGRAM_ENGINE','TELEGRAM_RUST_STANDALONE','LOOM_HOST_LIBRARY','CLIENT_CALLS_LIBRARY','VOICE_OPUS_LIBRARY','CARGO_BUILD_TARGET','CARGO_TARGET_DIR','LD_LIBRARY_PATH','SWIFT_EXEC','SWIFT_DRIVER_SWIFT_FRONTEND_EXEC'): self.env.pop(key,None)
        self.runtime_prefix=net_guard.PREFIX if a.runtime_mode=='unshare' else []
        self.log_state('resumed' if resume else 'created')
    def log_state(self,state):
        (self.work/'run-state.json').write_text(json.dumps({'state':state,'events':self.events,'pin':BASE,'profile':self.a.profile,'budget_seconds':self.a.budget_seconds},indent=2))
    def run(self,name,argv,*,cwd=None,env=None,limit=1800,heavy=True):
        if heavy:
            for place in (self.tree,self.work):
                if shutil.disk_usage(place).free<4*GIB: raise RuntimeError(f'STOP before {name}: below 4 GiB disk guard in {place}')
        remain=int(self.deadline-time.monotonic()); timeout=min(remain,limit)
        if timeout<1: raise RuntimeError('STOP global time budget exhausted before '+name)
        path=self.logs/f'{len(self.events):02d}-{name}.log'
        argv=list(map(str,argv));began=time.monotonic()
        event={'stage':name,'argv':argv,'timeout_seconds':timeout,'log':str(path)}
        self.events.append(event);self.log_state('running:'+name)
        with path.open('w') as f:
            f.write('COMMAND '+json.dumps(argv)+'\n');f.flush()
            p=subprocess.Popen(argv,cwd=cwd or self.tree,env=env or self.env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
            try: code=p.wait(timeout)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid,signal.SIGTERM)
                try:p.wait(5)
                except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
                code=124
        event.update(exit=code,seconds=round(time.monotonic()-began,3),log_sha256=sha(path))
        self.log_state('passed:'+name if code==0 else 'failed:'+name)
        if code:
            print('\n'.join(path.read_text(errors='replace').splitlines()[-80:]),file=sys.stderr)
            raise RuntimeError(f'{name} failed exit {code}; preserved {path}')
        return path
    def native_artifacts(self):
        found={
            'engine_manifest':self.engine/'Package.swift',
            'engine_native':self.engine/'native/target/release/libclient_native.so',
            'bridge':self.bridge,'call_engine':self.calls/'libcall_engine.so',
            'ffmpeg_header':self.ffmpeg/'include/libavformat/avformat.h',
            'helper_media':self.helpers/'MediaDecodeService','helper_standby':self.helpers/'MediaDecodeStandbyService',
            **{f'ffmpeg_{lib}':self.ffmpeg/'lib'/f'lib{lib}.a' for lib in ('avformat','avcodec','avutil','swresample','vpx','opus','dav1d','openh264')},
        }
        for name,path in found.items():
            if not path.is_file() or path.stat().st_size==0: raise RuntimeError(f'missing actual native artifact {name} {path}')
            if name.startswith('helper_') and not os.access(path,os.X_OK): raise RuntimeError(f'not executable: {path}')
        return {name:{'path':str(path.resolve()),'sha256':sha(path),'bytes':path.stat().st_size} for name,path in found.items()}
    def native(self):
        if self.a.reuse_native:
            passfile=self.a.reuse_native/'native-provenance.json'
            old=json.loads(passfile.read_text())
            if old['pin']!=BASE or old['sourceObjects']!=PINS['fresh']['objects'] or old['image']!=PROFILE or old['publicEngine']!=PINS['publicEngine'] or old['swift']!=self.swift: raise RuntimeError('native reuse refused: pin or toolchain differs')
            now=self.native_artifacts()
            if now!=old['artifacts'] or engine_source_digest(self.engine)!=old.get('engineSourceDigest') or directory_digest(self.helpers)!=old.get('helperDirectoryDigest'): raise RuntimeError('native reuse refused: staged engine or local artifacts differ in path/hash/size')
            self.native_proof=old
        else:
            self.run('stage-engine',['python3','-B',self.tree/'tools/engine/stage.py',self.engine,'--jobs',self.a.jobs],limit=1800)
            self.run('engine-native',['cargo','build','--release','--jobs',self.a.jobs,'--target-dir',self.engine/'native/target'],cwd=self.engine/'native',limit=2400)
            # Official build.py functions; never invoke its full app/GUI/packager main().
            code='import sys,importlib.util; from pathlib import Path; p=Path(sys.argv[1]); spec=importlib.util.spec_from_file_location("telegram_build",p); b=importlib.util.module_from_spec(spec); spec.loader.exec_module(b); jobs=int(sys.argv[2]); mode=sys.argv[3]; '+ 'b.call_engine(jobs) if mode=="calls" else b.build_ffmpeg(jobs) if mode=="ffmpeg" else b.rust_library(*b.BRIDGE)'
            for mode,limit in [('bridge',2400),('calls',3600),('ffmpeg',2400)]:
                self.run('native-'+mode,['python3','-B','-c',code,self.tree/'packages/TelegramHost/build.py',self.a.jobs,mode],limit=limit)
            self.helpers.mkdir()
            helperenv={**self.env,'TELEGRAM_RUST_STANDALONE':'1'}
            helperpkg=self.tree/'packages/MediaDecodeXPC';scratch=self.work/'helper-build'
            flags=['--package-path',helperpkg,'--scratch-path',scratch,'--configuration','release','--manifest-cache','none','--disable-build-manifest-caching','--jobs',self.a.jobs]
            manifest=self.run('helper-manifest',['swift','package','--package-path',helperpkg,'--scratch-path',scratch,'dump-package'],env=helperenv,limit=120,heavy=False)
            declared=json.loads(manifest.read_text().split('\n',1)[1]); products={p['name'] for p in declared.get('products',[])}
            if not {'MediaDecodeService','MediaDecodeStandbyService'}<=products or not any(t['name']=='MediaDecodeSession' for t in declared.get('targets',[])): raise RuntimeError('real media decoder executable targets absent; check FFmpeg headers/path')
            for product in ('MediaDecodeService','MediaDecodeStandbyService'):
                self.run(product,['swift','build',*flags,'--product',product],env=helperenv,limit=1800)
            log=self.run('helper-bin-path',['swift','build',*flags,'--show-bin-path'],env=helperenv,limit=60,heavy=False)
            dest=pathlib.Path(log.read_text().splitlines()[-1].strip())
            for product in ('MediaDecodeService','MediaDecodeStandbyService'):
                source=dest/product
                if not source.is_file() or not os.access(source,os.X_OK): raise RuntimeError('helper build omitted executable '+product)
                shutil.copy2(source,self.helpers/product)
            # Preserve helper bundles next to executables if any.
            for pattern in ('*.so','*.bundle','*.resources'):
                for path in dest.glob(pattern):
                    out=self.helpers/path.name
                    if out.exists(): continue
                    shutil.copytree(path,out) if path.is_dir() else shutil.copy2(path,out)
            self.native_proof={'pin':BASE,'sourceObjects':PINS['fresh']['objects'],'image':PROFILE,'publicEngine':PINS['publicEngine'],'swift':self.swift,'engineSourceDigest':engine_source_digest(self.engine),'helperDirectoryDigest':directory_digest(self.helpers),'artifacts':self.native_artifacts()}
        (self.work/'native-provenance.json').write_text(json.dumps(self.native_proof,indent=2))
        # Verify current actual helper and native engine ELF link dependencies. No stand-ins permitted.
        ld=self.runtime_env()
        for key,record in self.native_proof['artifacts'].items():
            if key.startswith('helper_') or key in ('engine_native','call_engine'):
                path=record['path']
                self.verify_elf(key,path,ld)
    def verify_elf(self,key,path,env):
        head=self.run('elf-'+key,['readelf','-h',path],env=env,limit=30,heavy=False)
        if 'Advanced Micro Devices X86-64' not in head.read_text(): raise RuntimeError('wrong ELF architecture in '+key)
        dyn=self.run('dyn-'+key,['readelf','-d',path],env=env,limit=30,heavy=False)
        if 'There is no dynamic section' in dyn.read_text(): return
        ld=self.run('ldd-'+key,['ldd',path],env=env,limit=30,heavy=False)
        if 'not found' in ld.read_text(): raise RuntimeError('unresolved runtime library in actual '+key)
    def runtime_env(self):
        return {**self.env,'TELEGRAM_ENGINE':str(self.engine),'CLIENT_CALLS_LIBRARY':str(self.calls),'VOICE_OPUS_LIBRARY':str(self.calls.parent),'LD_LIBRARY_PATH':os.pathsep.join([str(self.engine/'native/target/release'),str(self.calls),str(self.helpers),self.env.get('LD_LIBRARY_PATH','')]).rstrip(':')}
    def source_manifest(self,side):
        paths=GIF_PATHS+[PKG,DRIVER,FRAMES]
        return {'side':side,'pin':BASE,'profile':self.a.profile,'files':{p:sha(self.tree/p) if (self.tree/p).is_file() else None for p in paths}}
    def build_side(self,side,previous):
        source=check_snapshot(self.tree,'base')
        if self.native_artifacts()!=self.native_proof['artifacts'] or engine_source_digest(self.engine)!=self.native_proof['engineSourceDigest'] or directory_digest(self.helpers)!=self.native_proof['helperDirectoryDigest']: raise RuntimeError('native artifacts drifted before '+side)
        if side!='base':
            name=side+'-swift.patch'; patch=HERE/name
            self.run(side+'-apply-check',['git','apply','--check',patch],limit=30,heavy=False)
            self.run(side+'-apply',['git','apply',patch],limit=30,heavy=False)
        target=check_snapshot(self.tree,side)
        self.run(side+'-stage-driver',['python3','-B',HERE/'install_driver.py',self.tree,side,'--minimal','--specialize',*(['--profile'] if self.a.profile else [])],limit=30,heavy=False)
        manifest=self.source_manifest(side);manifest['unprofiled_snapshot']=target
        folder=self.work/side;folder.mkdir()
        (folder/'sources-before.json').write_text(json.dumps(manifest,indent=2,sort_keys=True))
        flags=['--package-path',self.tree/'packages/AppWiring','--scratch-path',self.cache,'--configuration','release','--manifest-cache','none','--disable-build-manifest-caching','--jobs',self.a.jobs,'-Xswiftc','-enable-testing','-Xlinker',self.bridge]
        env=self.runtime_env()
        manifestlog=self.run(side+'-manifest',['swift','package','--package-path',self.tree/'packages/AppWiring','--scratch-path',self.cache,'dump-package'],env=env,limit=120,heavy=False)
        declared=json.loads(manifestlog.read_text().split('\n',1)[1])
        tests=[t for t in declared.get('targets',[]) if t['name']=='AppWiringTests']
        if len(tests)!=1 or set(tests[0].get('sources') or [])!={'WiringHosts.swift','GifDecodedPickerDriverTests.swift'}: raise RuntimeError('minimal AppWiring test target not selected')
        pathlog=self.run(side+'-bin-path',['swift','build',*flags,'--show-bin-path'],env=env,limit=60,heavy=False)
        products=pathlib.Path(pathlog.read_text().splitlines()[-1].strip()).resolve()
        if self.cache.resolve() not in products.parents: raise RuntimeError('unexpected product output outside isolated scratch')
        candidates=lambda: [p for p in [*products.glob('AppWiring*test-runner'),*products.glob('AppWiring*.xctest')] if p.is_file() and os.access(p,os.X_OK)]
        for old in candidates():
            # Only known test executable in our newly created scratch; force relink,
            # preserve previous verified copy and do not clear objects/modules.
            if not previous: raise RuntimeError('unexpected stale runner in new scratch before stock build')
            old.unlink()
        began=time.time_ns()
        self.run(side+'-build',['swift','build','--build-tests',*flags],env=env,limit=5400 if side=='base' else 2700)
        runners=candidates()
        if len(runners)!=1: raise RuntimeError(f'expected one actual AppWiring executable, got {runners}')
        runner=runners[0]
        if runner.stat().st_mtime_ns<began-2_000_000_000: raise RuntimeError('runner stale mtime after forced relink')
        digest=sha(runner)
        if digest in previous: raise RuntimeError('different source snapshot produced same runner digest; reject stale binary')
        after=self.source_manifest(side);after['unprofiled_snapshot']=target
        if after!=manifest: raise RuntimeError('source changed while compiling')
        (folder/'sources-after.json').write_text(json.dumps(after,indent=2,sort_keys=True))
        program=folder/'program';program.mkdir()
        copied=shutil.copy2(runner,program/runner.name)
        for pattern in ('*.so','*.bundle','*.resources'):
            for path in products.glob(pattern):
                out=program/path.name
                if out.exists():continue
                shutil.copytree(path,out) if path.is_dir() else shutil.copy2(path,out)
        copied=pathlib.Path(copied)
        if sha(copied)!=digest: raise RuntimeError('snapshot copy changed binary')
        proof={'runner':str(copied),'runner_sha256':digest,'runner_bytes':copied.stat().st_size,'built_ns':runner.stat().st_mtime_ns,'source_manifest_sha256':sha(folder/'sources-before.json'),'helpers':str(self.helpers),'ld_library_path':env['LD_LIBRARY_PATH'],'runtime_prefix':self.runtime_prefix}
        (folder/'build-proof.json').write_text(json.dumps(proof,indent=2))
        self.verify_elf(side+'-runner',copied,env)
        return proof
    def restore(self,backup):
        for path,content in backup.items():
            target=self.tree/path
            if content is None:
                if target.exists(): target.unlink()
            else:
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content)
        check_snapshot(self.tree,'base')
        for path,content in backup.items():
            target=self.tree/path
            if (target.read_bytes() if target.is_file() else None)!=content: raise RuntimeError('restore failed '+path)
    def smoke(self,side,proof):
        # A stock positive real decoder/geometry run before touching v6/candidate.
        # It executes actual XCTest only. Output is always preserved.
        config={**proof}
        env={**self.runtime_env(),'GIF_TEST_HELPER_DIR':str(self.helpers),'GIF_FIXTURE_DIR':str(HERE/'fixtures')}
        import fixture,run_cases
        folder=self.work/side/'visual';folder.mkdir()
        env['GIF_CAPTURE_DIR']=str(folder)
        log=self.run(side+'-real-visual',net_guard.command(self.runtime_prefix,proof['runner'],'AppWiringTests.GifDecodedPickerDriverTests/testDecodedResizeReopenAndFlightSource'),cwd=pathlib.Path(proof['runner']).parent,env=env,limit=140,heavy=False)
        text=log.read_text(errors='replace')
        if 'NETWORK_ISOLATION_OK' not in text or 'GIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE' not in text or re.search(r'with [1-9]\d* failures?',text): raise RuntimeError('no actual decoded raster/flight completion marker or XCTest failure')
        (folder/'validation.json').write_text(json.dumps({'snapshots':fixture.validate(folder),'flightSource':run_cases.flight(folder)},indent=2))
        log=self.run(side+'-real-pause',net_guard.command(self.runtime_prefix,proof['runner'],'AppWiringTests.GifDecodedPickerDriverTests/testRealDecodedPauseTimings'),cwd=pathlib.Path(proof['runner']).parent,env=env,limit=140,heavy=False)
        text=log.read_text(errors='replace');rows=run_cases.parse(text)
        if 'NETWORK_ISOLATION_OK' not in text: raise RuntimeError('missing runtime net namespace proof')
        if self.a.profile and not all(re.search(r'^'+key+r' ',text,re.M) for key in ('GIFPauseProbe','GIFClockProbe')): raise RuntimeError('profile did not actually execute')
        (folder/'smoke-timing.json').write_text(json.dumps(rows,indent=2))
    def execute(self):
        audit(self.tree);fixture_hashes();check_clean(self.tree)
        self.swift=requirements(self.tree,self.work,native_reuse=bool(self.a.reuse_native))
        (self.work/'swift-version.txt').write_text(self.swift)
        self.run('runtime-network-proof',[*self.runtime_prefix,sys.executable,HERE/'net_guard.py'],limit=30,heavy=False)
        self.native()
        backup={p:(self.tree/p).read_bytes() if (self.tree/p).is_file() else None for p in GIF_PATHS+[PKG,DRIVER,FRAMES]}
        prior=[];config={};status={}
        try:
            for side in SIDES:
                self.restore(backup)
                proof=self.build_side(side,prior)
                prior.append(proof['runner_sha256']);config[side]=proof
                try:self.smoke(side,proof);status[side]='positive-real-data-smoke'
                except Exception as e:
                    status[side]='failed:'+str(e)
                    (self.work/'smoke-status.json').write_text(json.dumps(status,indent=2))
                    if side!='v6': raise
                    # v6 is known historical regression; still test candidate independently.
                (self.work/'smoke-status.json').write_text(json.dumps(status,indent=2))
        finally:self.restore(backup)
        (self.work/'config.json').write_text(json.dumps(config,indent=2))
        if any(s!='positive-real-data-smoke' for s in status.values()): raise RuntimeError('v6 smoke failed; preserved comparison; no green claim or final timing')
        self.run('paired-comparison',['python3','-B',HERE/'run_cases.py',self.work/'config.json','--out',self.work/'paired','--rounds',self.a.rounds,*(['--profile'] if self.a.profile else [])],limit=max(240,self.a.rounds*3*140+420))
        self.log_state('diagnostic-complete-not-PR-ready')
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--tree',required=True,type=pathlib.Path);p.add_argument('--work',type=pathlib.Path)
    p.add_argument('--audit-source',action='store_true');p.add_argument('--preflight',action='store_true')
    p.add_argument('--execute',action='store_true',help='allow actual bounded builds on dedicated pinned source tree')
    p.add_argument('--profile',action='store_true');p.add_argument('--runtime-mode',choices=['unshare','preisolated'],default='unshare');p.add_argument('--jobs',type=int,default=4);p.add_argument('--rounds',type=int,default=4)
    p.add_argument('--budget-seconds',type=int,default=10800);p.add_argument('--reuse-native',type=pathlib.Path)
    a=p.parse_args()
    if sum((a.audit_source,a.preflight,a.execute))!=1: p.error('choose exactly one of --audit-source/--preflight/--execute')
    if not 1<=a.jobs<=8 or not 1<=a.rounds<=30 or a.budget_seconds<1: p.error('invalid bounded jobs/rounds/budget')
    if a.audit_source: audit(a.tree);fixture_hashes();return
    if a.preflight:
        try:
            audit(a.tree);fixture_hashes();requirements(a.tree,a.work or a.tree,native_reuse=bool(a.reuse_native));prefix=net_guard.PREFIX if a.runtime_mode=='unshare' else [];subprocess.run([*prefix,sys.executable,str(HERE/'net_guard.py')],check=True,timeout=30);print('PREFLIGHT_OK toolchain/disk/network isolation only')
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as e:
            print('PREFLIGHT_BLOCKED:',e,file=sys.stderr);sys.exit(2)
        return
    if not a.work: p.error('--execute requires fresh --work directory outside tree')
    if a.work.resolve()==a.tree.resolve() or a.tree.resolve() in a.work.resolve().parents: p.error('--work must be outside source checkout')
    pipeline=Pipeline(a)
    try:pipeline.execute()
    except Exception as e:
        pipeline.log_state('BLOCKED_OR_FAILED:'+str(e));print(str(e),file=sys.stderr);sys.exit(2)
if __name__=='__main__':main()
