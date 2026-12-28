#!/usr/bin/env python3
"""Exercise all staging/parser/geometry gates without Swift or pretending to run Telegram."""
import argparse,json,pathlib,shutil,tempfile,subprocess
from PIL import Image,ImageOps
from fixture import validate,marker,raw_image,FIXTURE,run
from run_cases import parse,flight,verify_fixtures,interval
from install_driver import install,HERE

def reject(test,name):
    try: test()
    except (ValueError,RuntimeError,FileNotFoundError): print('REJECTED',name)
    else: raise AssertionError('false pass '+name)

def make_snapshots(folder):
    records=[]
    stages={'playing':(114,98),'paused':(114,98),'narrow':(86,98),'wide':(141,98),'released':(141,98),'reopened':(141,98)}
    for shape,w,h in [('landscape',320,240),('portrait',240,320)]:
        raw=run(['ffmpeg','-v','error','-i',str(FIXTURE/(shape+'.mp4')),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True).stdout
        source=Image.frombytes('RGB',(w,h),raw)
        for stage,(cw,ch) in stages.items():
            im=ImageOps.fit(source,(cw,ch),method=Image.Resampling.BICUBIC).convert('RGBA')
            name=shape+'-'+stage+'.bgra';(folder/name).write_bytes(im.tobytes('raw','BGRA'))
            records.append(dict(shape=shape,stage=stage,raw=name,width=cw,height=ch,bytesPerRow=cw*4,cellWidth=cw,cellHeight=ch,sourceSize=[w,h]))
        if shape=='landscape':
            im=source.convert('RGBA');(folder/'flight.bgra').write_bytes(im.tobytes('raw','BGRA'))
            flightmeta=dict(mediaID='1_7',width=w,height=h,bytesPerRow=w*4,rect=[30,40,114,98]);(folder/'flight.json').write_text(json.dumps(flightmeta))
    (folder/'manifest.json').write_text(json.dumps(records))
    return records
def visual_guards():
    with tempfile.TemporaryDirectory(dir=HERE) as p:
        folder=pathlib.Path(p); records=make_snapshots(folder)
        assert len(validate(folder))==12; flight(folder)
        print('PASS 12 synthetic stage rasters + flight source')
        m=folder/'manifest.json'; m.write_text(json.dumps(records[:-1]));reject(lambda:validate(folder),'missing stage')
        m.write_text(json.dumps(records+[records[0]]));reject(lambda:validate(folder),'duplicate stage')
        wrong=[dict(r) for r in records];wrong[0]['sourceSize']=[240,320];m.write_text(json.dumps(wrong));reject(lambda:validate(folder),'wrong source')
        wrong=[dict(r) for r in records];wrong[0]['bytesPerRow']=1;m.write_text(json.dumps(wrong));reject(lambda:validate(folder),'invalid row stride')
        m.write_text(json.dumps(records))
        f=folder/records[0]['raw']; old=f.read_bytes();f.write_bytes(b'\0'*len(old));reject(lambda:validate(folder),'blank snapshot')
        f.write_bytes(old[:-1]);reject(lambda:validate(folder),'truncated bytes')
        f.write_bytes(old)
        oldflight=(folder/'flight.json').read_text();meta=json.loads(oldflight);meta['rect'][2]=0;(folder/'flight.json').write_text(json.dumps(meta));reject(lambda:flight(folder),'empty flight rect')
        (folder/'flight.json').write_text(oldflight)
def timing_guards():
    text='\n'.join(f'REAL_GIF_STEP {state} round={i} wallCallNs=100000 mainCallNs=70000 wallDrainNs=20200000 mainDrainNs=180000 processDrainNs=220000' for state in ('pause','resume') for i in range(12))+'\nGIF_REAL_PAUSE_DONE\n'
    assert len(parse(text))==10
    print('PASS synthetic 24 timing rows')
    reject(lambda:parse(text.replace('GIF_REAL_PAUSE_DONE','')),'missing timing completion')
    reject(lambda:parse(text.replace(text.splitlines()[0]+'\n','')),'missing timing round')
    reject(lambda:parse(text+text.splitlines()[0]+'\n'),'duplicate timing round')
    reject(lambda:parse(text.replace('mainCallNs=70000','mainCallNs=900000',1)),'impossible elapsed timing')
def stage_guards(previous):
    for kind in ('base','v6','candidate'):
        for profile in (False,True):
            with tempfile.TemporaryDirectory(dir=HERE) as p:
                root=pathlib.Path(p);shutil.copytree(previous/kind,root,dirs_exist_ok=True)
                package=root/'packages/AppWiring/Package.swift';package.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(HERE/'AppWiring.Package.upstream.swift',package)
                (package.parent/'Tests/AppWiringTests').mkdir(parents=True)
                frames=root/'packages/Loom/Sources/LoomUI/Portable/ScreenFrames.swift';frames.parent.mkdir(parents=True)
                shutil.copyfile(HERE/'ScreenFrames.upstream.swift',frames)
                install(root,kind,profile,minimal=True,specialize=True)
                driver=(package.parent/'Tests/AppWiringTests/GifDecodedPickerDriverTests.swift').read_text()
                assert driver.count('GIF_REAL_PAUSE_DONE')==1 and driver.count('GIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE')==1
                assert package.read_text().count('.product(name: "IsolatedProcess", package: "PlatformIsolation")')==1
                assert 'sources: ["WiringHosts.swift", "GifDecodedPickerDriverTests.swift"]' in package.read_text()
                assert 'GIF_MIGRATED_DRIVER' not in driver and 'GIF_PROFILE_DRIVER' not in driver
                assert ('picture: picture, capture: nil' in driver)==(kind!='base')
                assert ('GIFClockProbe.reset()' in driver)==profile
                if profile:
                    clock=frames.read_text()
                    for event in ('link.pauseFlag','link.create','link.invalidate','refresh','deliver','layerTransaction.begin','layerTransaction.commit'): assert '"'+event+'"' in clock
                    assert 'GIFClockProbe \\(key)' in clock
                    assert 'GIFPauseProbe \\(key)' in (root/'packages/TelegramMedia/Sources/GIFContainer/GifPreviewPlaybackLayer.swift').read_text()
                else: assert frames.read_bytes()==(HERE/'ScreenFrames.upstream.swift').read_bytes()
                print('PASS exact source anchors',kind,'profile',profile)
    print('6 staging cases; no Swift build performed')
if __name__=='__main__':
    verify_fixtures(); assert interval([0,0,0,0])==[0,0]; print('PASS fixture hashes and bootstrap zero guard')
    parser=argparse.ArgumentParser();parser.add_argument('--prior',type=pathlib.Path);args=parser.parse_args()
    visual_guards();timing_guards()
    if args.prior: stage_guards(args.prior)
    else: print('Exact-source staging skipped; supply --prior SOURCE from earlier checkpoint')
    print('SYNTHETIC AND SOURCE-ANCHOR GUARDS ONLY; NOT TELEGRAM EXECUTION')
