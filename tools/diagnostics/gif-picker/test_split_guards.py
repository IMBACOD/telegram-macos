#!/usr/bin/env python3
"""Synthetic split-proof and mount guards only; no real AppWiring runner."""
import json,pathlib,tempfile,types,sys
from split_common import sha,write_manifest,verify_manifest,verify_program_kit,verify_runtime_proof,final_visual_timing,release_times
from split_runtime import mount_for
from test_guards import make_snapshots,reject
from pipeline import Pipeline,BASE
HERE=pathlib.Path(__file__).parent
def set_runtime(folder,side,pm,ph,kh,*,failed=False):
    ev=folder/'runtime-evidence';ev.mkdir();visual=ev/'visual';visual.mkdir();timing=ev/'timing';timing.mkdir()
    make_snapshots(visual)
    (visual/'runner.log').write_text('NETWORK_ISOLATION_OK synthetic\nGIF_DECODER_IDLE_RELEASE_SECONDS 5.017\nGIF_PANEL_DATA_RELEASE_SECONDS 12.02\nGIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE\n')
    text='\n'.join(f'REAL_GIF_STEP {state} round={i} wallCallNs=100000 mainCallNs=70000 wallDrainNs=20200000 mainDrainNs=180000 processDrainNs=220000' for state in ('pause','resume') for i in range(12))
    (timing/'runner.log').write_text('NETWORK_ISOLATION_OK synthetic\n'+text+'\nGIF_REAL_PAUSE_DONE\n')
    meta={'side':side,'pin':BASE,'profile':False,'programManifestSHA256':ph,'kitManifestSHA256':kh,'runnerSHA256':pm['runnerSHA256'],'sourceManifestSHA256':pm['sourceManifestSHA256'],'status':'failed' if failed else 'passed'}
    if failed:meta['reason']='synthetic known regression'
    else:meta['report']=final_visual_timing(ev,False)
    write_manifest(ev,'runtime-proof.json',meta)
    return ev
def proof_guards():
    with tempfile.TemporaryDirectory(dir=HERE) as p:
        root=pathlib.Path(p);kit=root/'kit';kit.mkdir();(kit/'lib').mkdir();(kit/'lib'/'libdummy.so').write_bytes(b'synthetic-not-real')
        kh=write_manifest(kit,'kit-manifest.json',{'pin':BASE,'imageId':'sha256:'+'1'*64,'profile':False})
        def side(name,failed=False):
            folder=root/name;folder.mkdir();program=folder/'program';program.mkdir();(program/'xctest').write_bytes(('synthetic '+name).encode())
            pm={'side':name,'pin':BASE,'profile':False,'imageId':'sha256:'+'1'*64,'kitManifestSHA256':kh,'runner':'xctest','runnerSHA256':sha(program/'xctest'),'sourceManifestSHA256':'2'*64}
            ph=write_manifest(program,'program-manifest.json',pm);ev=set_runtime(folder,name,pm,ph,kh,failed=failed);return program,ev
        base,bev=side('base');assert verify_runtime_proof(base,kit,bev,'base')['status']=='passed'
        print('PASS synthetic structural stock proof with all exact hashes and real-data-shaped logs (NOT actual runtime)')
        old=(base/'xctest').read_bytes();(base/'xctest').write_bytes(b'stale runner')
        reject(lambda:verify_runtime_proof(base,kit,bev,'base'),'stale runner digest');(base/'xctest').write_bytes(old)
        path=bev/'visual/runner.log';old=path.read_text();path.write_text(old+'tamper')
        reject(lambda:verify_runtime_proof(base,kit,bev,'base'),'changed runtime log bytes');path.write_text(old)
        pm=bev/'runtime-proof.json';old=pm.read_text();value=json.loads(old);value['sourceManifestSHA256']='3'*64;pm.write_text(json.dumps(value))
        reject(lambda:verify_runtime_proof(base,kit,bev,'base'),'wrong source manifest binding');pm.write_text(old)
        v6,vev=side('v6',failed=True)
        reject(lambda:verify_runtime_proof(v6,kit,vev,'v6'),'v6 failure not accepted as positive')
        assert verify_runtime_proof(v6,kit,vev,'v6',allow_failed=True)['status']=='failed'
        print('PASS v6 synthetic isolated failure preserved without green label')
        candidate,cev=side('candidate',failed=True)
        reject(lambda:verify_runtime_proof(candidate,kit,cev,'candidate',allow_failed=True),'candidate cannot bypass positive gate')
        raw=(kit/'lib/libdummy.so').read_bytes();(kit/'lib/libdummy.so').write_bytes(b'tampered')
        reject(lambda:verify_runtime_proof(base,kit,bev,'base'),'shared kit drift')
        (kit/'lib/libdummy.so').write_bytes(raw)
        reject(lambda:release_times('GIF_DECODER_IDLE_RELEASE_SECONDS 0.3\nGIF_PANEL_DATA_RELEASE_SECONDS 12.0\n'),'early decoder release')
        reject(lambda:release_times('GIF_DECODER_IDLE_RELEASE_SECONDS 5.1\nGIF_PANEL_DATA_RELEASE_SECONDS 0.01\n'),'early data release')
        reject(lambda:release_times('GIF_DECODER_IDLE_RELEASE_SECONDS 5.1\n'),'missing separate release')
def structural_guards():
    table=[(pathlib.Path('/'),{'ro'},'overlay'),(pathlib.Path('/runtime/program'),{'ro'},'bind'),(pathlib.Path('/evidence'),{'rw'},'bind'),(pathlib.Path('/tmp'),{'rw'},'tmpfs')]
    assert mount_for('/runtime/program/xctest',table)[1]=={'ro'}
    assert mount_for('/evidence/visual',table)[1]=={'rw'}
    assert mount_for('/tmp/file',table)[2]=='tmpfs'
    print('PASS synthetic longest-prefix mount selection')
    driver=(HERE/'GifDecodedPickerDriverTests.swift').read_text()
    assert '"releaseDelay": 12.0' in driver and 'self.videoLayers(rig.view).isEmpty' in driver and 'elapsed < 4.5' in driver
    assert driver.count('try requireHold(')==3 and 'rig.page.handle("hostWillDisappear")' in driver
    print('PASS exact source guard for held frames, independent decoder/data release and page-host close')
    with tempfile.TemporaryDirectory(dir=HERE) as td:
        tree=HERE.parent/'tree';work=pathlib.Path(td)/'work'
        a=types.SimpleNamespace(tree=tree,work=work,budget_seconds=10,reuse_native=None,profile=False,runtime_mode='preisolated')
        p=Pipeline(a);p.run('synthetic-first',[sys.executable,'-c','print("OK")'],heavy=False,limit=2)
        q=Pipeline(a,resume=True);assert len(q.events)==1
        q.run('synthetic-next',[sys.executable,'-c','print("OK2")'],heavy=False,limit=2)
        assert len(q.events)==2 and len(list((work/'logs').glob('*.log')))==2
        print('PASS resume preserves prior logs and stage sequence, no compiler')
if __name__=='__main__':
    proof_guards();structural_guards();print('SYNTHETIC SPLIT GUARDS ONLY; no actual Docker security or Telegram execution')
