#!/usr/bin/env python3
"""Shared structural proof validation for split build/runtime; no Docker or API invocation."""
import hashlib,json,pathlib,re
from fixture import validate
from run_cases import parse,flight
def sha(p):
    h=hashlib.sha256()
    with pathlib.Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()
def inventory(folder,exclude=()):
    folder=pathlib.Path(folder);result={}
    for path in sorted(folder.rglob('*')):
        if path.is_symlink(): raise ValueError(f'kit/program may not contain symlink: {path.name}')
        if path.is_file():
            name=path.relative_to(folder).as_posix()
            if name in exclude:continue
            result[name]={'sha256':sha(path),'bytes':path.stat().st_size}
    return result
def write_manifest(folder,name,meta):
    folder=pathlib.Path(folder);manifest={**meta,'files':inventory(folder,(name,))}
    path=folder/name;path.write_text(json.dumps(manifest,indent=2,sort_keys=True));return sha(path)
def verify_manifest(folder,name):
    folder=pathlib.Path(folder);p=folder/name;manifest=json.loads(p.read_text())
    if manifest.get('files')!=inventory(folder,(name,)):raise ValueError(f'manifest files differ: {name}')
    return manifest,sha(p)
def verify_program_kit(program,kit,side):
    pm,ph=verify_manifest(program,'program-manifest.json');km,kh=verify_manifest(kit,'kit-manifest.json')
    if pm['side']!=side or pm['kitManifestSHA256']!=kh or pm['pin']!=km['pin'] or pm['imageId']!=km['imageId'] or pm['profile']!=km['profile']:raise ValueError('program/kit binding mismatch')
    runner=pathlib.Path(program)/pm['runner']
    if runner.parent.resolve()!=pathlib.Path(program).resolve() or sha(runner)!=pm['runnerSHA256']:raise ValueError('runner digest/path mismatch')
    return pm,ph,km,kh,runner
def release_times(text):
    idle=re.findall(r'^GIF_DECODER_IDLE_RELEASE_SECONDS ([0-9.]+)$',text,re.M);data=re.findall(r'^GIF_PANEL_DATA_RELEASE_SECONDS ([0-9.]+)$',text,re.M)
    if len(idle)!=1 or len(data)!=1:raise ValueError('missing/duplicate real release interval evidence')
    idle,data=float(idle[0]),float(data[0])
    if not 4.7<=idle<=7.5 or not 11.7<=data<=16:raise ValueError('release interval outside fixture contract')
    return {'decoderIdleSeconds':idle,'dataLifecycleSeconds':data}
def final_visual_timing(evidence,profile):
    folder=pathlib.Path(evidence);visual=folder/'visual';timing=folder/'timing'
    v=(visual/'runner.log').read_text(errors='replace');t=(timing/'runner.log').read_text(errors='replace')
    if 'NETWORK_ISOLATION_OK' not in v or 'NETWORK_ISOLATION_OK' not in t or 'GIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE' not in v:raise ValueError('missing actual visual/network completion')
    if re.search(r'with [1-9]\d* failures?',v+'\n'+t):raise ValueError('XCTest failure')
    if profile and not all(re.search(r'^'+key+r' ',t,re.M) for key in ('GIFPauseProbe','GIFClockProbe')):raise ValueError('missing real profile evidence')
    return {'visual':{'snapshots':validate(visual),'flightSource':flight(visual),'release':release_times(v)},'timing':parse(t)}
def verify_runtime_proof(program,kit,evidence,side,allow_failed=False):
    pm,ph,km,kh,runner=verify_program_kit(program,kit,side)
    ev,eh=verify_manifest(evidence,'runtime-proof.json')
    if ev['side']!=side or ev['programManifestSHA256']!=ph or ev['kitManifestSHA256']!=kh or ev['runnerSHA256']!=pm['runnerSHA256'] or ev['pin']!=pm['pin'] or ev['profile']!=pm['profile'] or ev['sourceManifestSHA256']!=pm['sourceManifestSHA256']:raise ValueError('runtime proof does not bind exact executable/source/kit')
    if ev['status']=='passed':
        report=final_visual_timing(evidence,pm['profile'])
        if ev.get('report')!=report:raise ValueError('runtime report differs from independently parsed evidence')
    elif allow_failed and side=='v6' and ev['status']=='failed':
        # Known historical v6 may fail visually or in actual decoder path; do not call it green.
        logs=list(pathlib.Path(evidence).glob('*/runner.log'))
        if not logs or not any('NETWORK_ISOLATION_OK' in p.read_text(errors='replace') for p in logs):raise ValueError('v6 infrastructure failure before actual isolated test; stop')
    else:raise ValueError('stock/candidate runtime not positively validated')
    return {'proofSHA256':eh,'status':ev['status'],'programManifestSHA256':ph}
