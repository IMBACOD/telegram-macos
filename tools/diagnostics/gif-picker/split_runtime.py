#!/usr/bin/env python3
"""Actual offline test runtime only. Invoke inside separate --network none --read-only
container with exact RO program/kit/assets and writable evidence + tmpfs HOME.
No build, Docker/API invocation, real account or external network.
"""
import argparse,json,os,pathlib,re,signal,subprocess,sys
import net_guard,run_cases
from split_common import sha,inventory,verify_program_kit,verify_runtime_proof,write_manifest,final_visual_timing
HERE=pathlib.Path(__file__).parent.resolve()
def mounts():
    result=[]
    for line in pathlib.Path('/proc/self/mountinfo').read_text().splitlines():
        left,right=line.split(' - ',1);fields=left.split();mount=fields[4].replace('\\040',' ').replace('\\011','\t')
        result.append((pathlib.Path(mount),set(fields[5].split(',')),right.split()[0]))
    return result
def mount_for(path,table):
    path=pathlib.Path(path).resolve()
    found=[item for item in table if path==item[0] or item[0] in path.parents]
    if not found:raise RuntimeError('mountinfo missing '+str(path))
    return max(found,key=lambda item:len(item[0].parts))
def security(kit,programs,evidence,proofs=None,english_required=True):
    net_guard.verify()
    table=mounts()
    def require(path,mode,fstype=None):
        m,opts,kind=mount_for(path,table)
        if mode not in opts or (fstype is not None and kind!=fstype):raise RuntimeError(f'RUNTIME_SECURITY_FAIL {path}: expected {mode}/{fstype}, found {opts}/{kind}')
        return {'mount':str(m),'mode':mode,'filesystem':kind}
    checks={'root':require('/','ro'),'driver':require(HERE,'ro'),'kit':require(kit,'ro'),'evidence':require(evidence,'rw')}
    for side,program in programs.items(): checks['program-'+side]=require(program,'ro')
    if proofs:
        for side,proof in proofs.items():checks['proof-'+side]=require(proof,'ro')
    home=pathlib.Path(os.environ.get('HOME','/nonexistent'))
    checks['home']=require(home,'rw','tmpfs');checks['tmp']=require('/tmp','rw','tmpfs')
    for key in ('XDG_CACHE_HOME','XDG_DATA_HOME','XDG_CONFIG_HOME'):
        path=pathlib.Path(os.environ.get(key,'/nonexistent'))
        if home.resolve() not in path.resolve().parents:raise RuntimeError('XDG dirs must be under ephemeral HOME')
    status=dict(line.split(':',1) for line in pathlib.Path('/proc/self/status').read_text().splitlines() if ':' in line)
    if status.get('NoNewPrivs','').strip()!='1' or int(status.get('CapEff','1').strip(),16)!=0 or status.get('Seccomp','').strip()!='2':raise RuntimeError('RUNTIME_SECURITY_FAIL expected no-new-privileges, no effective caps and seccomp filter')
    if english_required:
        english=pathlib.Path('/src-gif/Telegram-Mac/en.lproj')
        checks['english']=require(english,'ro')
        if inventory(english)!=inventory(pathlib.Path(kit)/'en.lproj'):raise RuntimeError('English resource mount does not match exact kit')
    return {'checks':checks,'noNewPrivileges':1,'effectiveCapabilities':0,'seccomp':2,'network':'loopback-only'}
def config_for(program,kit,side):
    pm,ph,km,kh,runner=verify_program_kit(program,kit,side)
    if os.environ.get('GIF_RUNTIME_IMAGE_ID')!=km['imageId'] or os.environ.get('GIF_SWIFT_IMAGE')!=km['swiftImage']:raise RuntimeError('runtime container image provenance differs')
    swift=subprocess.check_output(['swift','--version'],text=True,timeout=20)
    if swift!=km['swiftVersion']:raise RuntimeError('runtime Swift toolchain differs from actual build')
    conf={'runner':str(runner),'helpers':str(pathlib.Path(kit)/'helpers'),'ld_library_path':str(pathlib.Path(kit)/'lib')+os.pathsep+str(pathlib.Path(kit)/'helpers')+os.pathsep+str(program),'runtime_prefix':[]}
    return pm,ph,km,kh,runner,conf
def ldd_check(conf,kit,evidence):
    paths=[pathlib.Path(conf['runner']),pathlib.Path(conf['helpers'])/'MediaDecodeService',pathlib.Path(conf['helpers'])/'MediaDecodeStandbyService',pathlib.Path(kit)/'lib/libclient_native.so',pathlib.Path(kit)/'lib/libcall_engine.so']
    env={**os.environ,'LD_LIBRARY_PATH':conf['ld_library_path']}
    records={}
    for path in paths:
        header=subprocess.run(['readelf','-h',str(path)],capture_output=True,text=True,timeout=20,check=True)
        if 'Advanced Micro Devices X86-64' not in header.stdout:raise RuntimeError('runtime ELF architecture mismatch')
        dyn=subprocess.run(['readelf','-d',str(path)],capture_output=True,text=True,timeout=20,check=True)
        if 'There is no dynamic section' in dyn.stdout:records[path.name]='static';continue
        ld=subprocess.run(['ldd',str(path)],env=env,capture_output=True,text=True,timeout=30)
        records[path.name]=ld.stdout+ld.stderr
        if ld.returncode or 'not found' in records[path.name]:raise RuntimeError('runtime missing real library for '+path.name)
    (pathlib.Path(evidence)/'ldd-checks.json').write_text(json.dumps(records,indent=2))
def one(args):
    kit=args.kit.resolve();program=args.program.resolve();evidence=args.evidence.resolve();side=args.side
    if not evidence.is_dir() or any(evidence.iterdir()):raise RuntimeError('evidence bind mount must be fresh empty writable dir')
    sec=security(kit,{side:program},evidence);(evidence/'runtime-security.json').write_text(json.dumps(sec,indent=2))
    pm,ph,km,kh,runner,conf=config_for(program,kit,side)
    meta={'side':side,'pin':pm['pin'],'profile':pm['profile'],'programManifestSHA256':ph,'kitManifestSHA256':kh,'runnerSHA256':pm['runnerSHA256'],'sourceManifestSHA256':pm['sourceManifestSHA256']}
    try:
        ldd_check(conf,kit,evidence)
        run_cases.run(conf,'testDecodedResizeReopenAndFlightSource',evidence/'visual')
        run_cases.run(conf,'testRealDecodedPauseTimings',evidence/'timing')
        report=final_visual_timing(evidence,pm['profile']);meta.update(status='passed',report=report)
    except Exception as e:
        meta.update(status='failed',reason=str(e));write_manifest(evidence,'runtime-proof.json',meta);print('REAL_RUNTIME_FAILED',side,str(e),file=sys.stderr);raise SystemExit(2)
    digest=write_manifest(evidence,'runtime-proof.json',meta)
    print('REAL_RUNTIME_POSITIVE',side,'proofSHA256='+digest,flush=True)
def paired(args):
    kit=args.kit.resolve();evidence=args.evidence.resolve()
    sides=('base','v6','candidate')
    programs={s:(args.program_root/s).resolve() for s in sides};proofs={s:(args.proof_root/s).resolve() for s in sides}
    if not evidence.is_dir() or any(evidence.iterdir()):raise RuntimeError('paired evidence mount must be fresh empty dir')
    sec=security(kit,programs,evidence,proofs);(evidence/'runtime-security.json').write_text(json.dumps(sec,indent=2))
    config={};profile=None
    for side in sides:
        verify_runtime_proof(programs[side],kit,proofs[side],side)
        pm,ph,km,kh,runner,conf=config_for(programs[side],kit,side)
        config[side]=conf
        if profile is not None and profile!=pm['profile']:raise RuntimeError('mixed profile and normal binary')
        profile=pm['profile']
    (evidence/'config.json').write_text(json.dumps(config,indent=2))
    # No nested container/network; run existing paired runner in same verified namespace.
    argv=[sys.executable,'-B',str(HERE/'run_cases.py'),str(evidence/'config.json'),'--out',str(evidence/'paired'),'--rounds',str(args.rounds),*(['--profile'] if profile else [])]
    with (evidence/'paired-run.log').open('w') as log:
        proc=subprocess.Popen(argv,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try: returncode=proc.wait(timeout=args.rounds*3*140+450)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(8)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            raise RuntimeError('paired run timeout; logs retained')
    if returncode:raise RuntimeError('paired run failed; preserved logs')
    write_manifest(evidence,'paired-proof.json',{'status':'diagnostic-complete-not-PR-ready','profile':profile,'rounds':args.rounds})
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--kit',required=True,type=pathlib.Path);p.add_argument('--evidence',required=True,type=pathlib.Path)
    p.add_argument('--side',choices=('base','v6','candidate'));p.add_argument('--program',type=pathlib.Path);p.add_argument('--paired',action='store_true');p.add_argument('--security-probe',action='store_true');p.add_argument('--program-root',type=pathlib.Path);p.add_argument('--proof-root',type=pathlib.Path);p.add_argument('--rounds',type=int,default=4);a=p.parse_args()
    if a.security_probe:
        if a.side or a.paired:p.error('security probe cannot run tests')
        sec=security(a.kit,{'probe':HERE},a.evidence,english_required=False)
        print('SECURITY_PROBE_OK',json.dumps(sec,sort_keys=True));sys.exit(0)
    if a.paired:
        if a.side or not a.program_root or not a.proof_root or not 1<=a.rounds<=30:p.error('paired mode needs --program-root/--proof-root and rounds')
        paired(a)
    else:
        if not a.side or not a.program:p.error('single-side mode requires --side/--program')
        one(a)
