#!/usr/bin/env python3
"""Build one side in network-enabled pinned container. Never runs app/XCTest or Docker/API.
Stock runtime proof must be present and independently validated before any later build.
"""
import argparse,json,os,pathlib,re,shutil,sys,time
from pipeline import Pipeline,BASE,GIF_PATHS,PKG,DRIVER,FRAMES,PROFILE,PINS,SOURCE_MATCH,audit,fixture_hashes,check_clean,requirements
from split_common import sha,write_manifest,verify_manifest,verify_runtime_proof
HERE=pathlib.Path(__file__).parent
def project_dynamic_libs(pipe,proof):
    paths=[pathlib.Path(proof['runner'])]
    paths += [pathlib.Path(r['path']) for key,r in pipe.native_proof['artifacts'].items() if key.startswith('helper_') or key in ('engine_native','call_engine')]
    found={}
    roots=[pipe.tree.resolve(),pipe.work.resolve(),pipe.engine.resolve(),pipe.helpers.resolve()]
    for i,program in enumerate(paths):
        # Actual ldd output captured from freshly built ELF; collect only project-local dynamic libs.
        dynamic=pipe.run('kit-dyn-'+proof['runner_sha256'][:8]+'-'+str(i),['readelf','-d',program],env=pipe.runtime_env(),limit=30,heavy=False)
        if 'There is no dynamic section' in dynamic.read_text(): continue
        log=pipe.run('kit-ldd-'+proof['runner_sha256'][:8]+'-'+str(i),['ldd',program],env=pipe.runtime_env(),limit=30,heavy=False)
        text=log.read_text()
        if 'not found' in text:raise RuntimeError('unresolved runtime library in actual '+str(program))
        for name,path in re.findall(r'^\s*(\S+)\s+=>\s+(/\S+)',text,re.M):
            if '/' in name or name in ('.','..'): raise RuntimeError('invalid ldd dependency basename')
            file=pathlib.Path(path).resolve()
            if pipe.cache.resolve() in file.parents:
                # Variant-specific SwiftPM dynamic libraries belong beside this runner, not shared kit.
                dest=pathlib.Path(proof['runner']).parent/name
                if dest.exists() and sha(dest)!=sha(file):raise RuntimeError('conflicting variant dynamic library '+name)
                if not dest.exists():shutil.copy2(file,dest)
                continue
            if any(r in file.parents for r in roots):
                if not file.is_file() or '/' in name:raise RuntimeError('invalid project-local ldd dependency')
                if name in found and sha(found[name])!=sha(file):raise RuntimeError('conflicting dynamic library '+name)
                found[name]=file
    for key,name in [('engine_native','libclient_native.so'),('call_engine','libcall_engine.so')]:
        file=pathlib.Path(pipe.native_proof['artifacts'][key]['path'])
        if name in found and sha(found[name])!=sha(file):raise RuntimeError('native dependency differs from provenance '+name)
        found[name]=file
    return found
def runtime_kit(pipe,proof,image,side):
    kit=pipe.work/'runtime-shared'
    libs=project_dynamic_libs(pipe,proof)
    if side=='base':
        kit.mkdir(exist_ok=False);(kit/'lib').mkdir()
        for name,path in libs.items():shutil.copy2(path,kit/'lib'/name)
        shutil.copytree(pipe.helpers,kit/'helpers',symlinks=False)
        # WiringTestCase's exact #filePath English strings lookup; not a user account.
        english=pipe.tree/'Telegram-Mac/en.lproj'
        if not english.is_dir():raise RuntimeError('missing current English fixture resources')
        shutil.copytree(english,kit/'en.lproj',symlinks=False)
        meta={'pin':BASE,'profile':pipe.a.profile,'imageId':image,'swiftImage':PROFILE,'swiftVersion':pipe.swift,'nativeProvenanceSha256':sha(pipe.work/'native-provenance.json'),'runtimeLibs':{name:sha(path) for name,path in libs.items()}}
        kh=write_manifest(kit,'kit-manifest.json',meta)
    else:
        km,kh=verify_manifest(kit,'kit-manifest.json')
        if km['pin']!=BASE or km['imageId']!=image or km['profile']!=pipe.a.profile:raise RuntimeError('shared kit identity mismatch')
        if {name:sha(path) for name,path in libs.items()}!=km['runtimeLibs']:raise RuntimeError('variant dynamic dependency set differs; rebuild stock kit first')
        if sha(pipe.work/'native-provenance.json')!=km['nativeProvenanceSha256']:raise RuntimeError('native provenance drift')
    # Bind independent exact executable + source proof to one shared immutable kit.
    runner=pathlib.Path(proof['runner']);program=runner.parent
    meta={'side':side,'pin':BASE,'profile':pipe.a.profile,'imageId':image,'swiftImage':PROFILE,'runner':runner.name,'runnerSHA256':proof['runner_sha256'],'sourceManifestSHA256':proof['source_manifest_sha256'],'kitManifestSHA256':kh,'buildProofSHA256':sha(pipe.work/side/'build-proof.json')}
    ph=write_manifest(program,'program-manifest.json',meta)
    (pipe.work/side/'runtime-evidence').mkdir(exist_ok=False)
    if side=='base':(pipe.work/'paired-evidence').mkdir(exist_ok=False)
    print('STAGED_PROGRAM_READY',side,'programManifestSHA256='+ph,'kitManifestSHA256='+kh,'runnerSHA256='+proof['runner_sha256'],flush=True)
def verified_source_and_runtime(work,side):
    folder=work/side
    build=json.loads((folder/'build-proof.json').read_text());source=json.loads((folder/'sources-before.json').read_text())
    pm,_=verify_manifest(folder/'program','program-manifest.json')
    if pm['buildProofSHA256']!=sha(folder/'build-proof.json') or build['source_manifest_sha256']!=sha(folder/'sources-before.json') or sha(folder/'sources-before.json')!=sha(folder/'sources-after.json') or pm['runnerSHA256']!=build['runner_sha256'] or source['unprofiled_snapshot']!=SOURCE_MATCH[side] or source['side']!=side or source['pin']!=BASE:raise RuntimeError('independent source/build proof mismatch '+side)
    return verify_runtime_proof(folder/'program',work/'runtime-shared',folder/'runtime-evidence',side,allow_failed=(side=='v6'))
def main():
    p=argparse.ArgumentParser();p.add_argument('--tree',required=True,type=pathlib.Path);p.add_argument('--work',required=True,type=pathlib.Path);p.add_argument('--stage',choices=('base','v6','candidate'),required=True)
    p.add_argument('--jobs',type=int,default=4);p.add_argument('--profile',action='store_true');p.add_argument('--budget-seconds',type=int,default=10800);p.add_argument('--execute',action='store_true');a=p.parse_args()
    if not a.execute:p.error('explicit --execute required after separate approval')
    if not 1<=a.jobs<=8 or a.budget_seconds<1:p.error('invalid bounded jobs/budget')
    a.tree=a.tree.resolve();a.work=a.work.resolve();a.rounds=4;a.runtime_mode='preisolated'
    if a.tree==a.work or a.tree in a.work.parents:p.error('work must be outside dedicated source checkout')
    image=os.environ.get('GIF_RUNTIME_IMAGE_ID','')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',image):raise RuntimeError('set actual docker image ID from host inspect, same image required for runtime')
    resume=a.stage!='base';session=a.work/'staged-session.json'
    if resume:
        old=json.loads(session.read_text())
        if old['tree']!=str(a.tree) or old['pin']!=BASE or old['profile']!=a.profile or old['imageId']!=image or old['jobs']!=a.jobs:raise RuntimeError('staged build identity changed')
        if (a.work/a.stage).exists():raise RuntimeError('side already built; do not overwrite existing output')
        # Base MUST pass real runtime before any expensive migrated side build.
        for side in ('base',) if a.stage=='v6' else ('base','v6'):
            verified=verified_source_and_runtime(a.work,side)
            print('VERIFIED_PREVIOUS_RUNTIME_GATE',side,verified,flush=True)
        a.budget_seconds=min(a.budget_seconds,int(old['deadlineEpoch']-time.time()))
        if a.budget_seconds<=0:raise RuntimeError('STOP global staged budget exhausted')
        a.reuse_native=a.work
    else:
        if a.work.exists():raise RuntimeError('refusing existing staged output root')
        a.reuse_native=None
    pipe=Pipeline(a,resume=resume)
    if not resume:session.write_text(json.dumps({'pin':BASE,'tree':str(a.tree),'profile':a.profile,'imageId':image,'jobs':a.jobs,'deadlineEpoch':time.time()+a.budget_seconds},indent=2))
    try:
        audit(a.tree);fixture_hashes();check_clean(a.tree)
        pipe.swift=requirements(a.tree,a.work,native_reuse=resume)
        (a.work/'swift-version.txt').write_text(pipe.swift)
        pipe.native()
        backup={p:(a.tree/p).read_bytes() if (a.tree/p).is_file() else None for p in GIF_PATHS+[PKG,DRIVER,FRAMES]}
        prior=[json.loads((a.work/side/'build-proof.json').read_text())['runner_sha256'] for side in ('base','v6') if (a.work/side/'build-proof.json').is_file()]
        try:
            proof=pipe.build_side(a.stage,prior)
            runtime_kit(pipe,proof,image,a.stage)
        finally:pipe.restore(backup)
        pipe.log_state('staged-build-ready-awaiting-isolated-runtime:'+a.stage)
    except Exception as e:
        pipe.log_state('BLOCKED_OR_FAILED:'+str(e));print(str(e),file=sys.stderr);sys.exit(2)
if __name__=='__main__':main()
