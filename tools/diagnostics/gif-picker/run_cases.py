#!/usr/bin/env python3
"""Bounded runner for already-built Linux AppWiring XCTest binaries.
CONFIG maps base/v6/candidate to absolute runner / helpers / optional ld_library_path.
Separate processes per test, no builds or public writes."""
import argparse,hashlib,itertools,json,os,pathlib,random,re,signal,statistics,subprocess
from fixture import validate,raw_image,marker
import net_guard
HERE=pathlib.Path(__file__).parent
FIELDS=('wallCallNs','mainCallNs','wallDrainNs','mainDrainNs','processDrainNs')
REGEX=re.compile(r'^REAL_GIF_STEP (pause|resume) round=(\d+) '+ ' '.join(fr'{k}=(\d+)' for k in FIELDS)+r'$',re.M)
def parse(text):
    if 'GIF_REAL_PAUSE_DONE' not in text: raise ValueError('missing completion marker')
    records={}
    for m in REGEX.finditer(text):
        k=(m[1],int(m[2]))
        if k in records: raise ValueError('duplicate round')
        records[k]=dict(zip(FIELDS,map(int,m.groups()[2:])))
    expected={(state,i) for state in ('pause','resume') for i in range(12)}
    if records.keys()!=expected: raise ValueError('incomplete/invalid timing sample')
    for r in records.values():
        if not (0<r['wallCallNs']<=r['wallDrainNs'] and 0<r['mainCallNs']<=r['mainDrainNs']<=r['processDrainNs']): raise ValueError(f'implausible timings: {r}')
    return {f'{state}/{field}':statistics.median(records[(state,i)][field] for i in range(12)) for state in ('pause','resume') for field in FIELDS}
def run(conf,method,folder):
    folder.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'GIF_TEST_HELPER_DIR':str(pathlib.Path(conf['helpers']).resolve()),'GIF_FIXTURE_DIR':str(HERE/'fixtures'),'GIF_CAPTURE_DIR':str(folder.resolve())}
    if conf.get('ld_library_path'): env['LD_LIBRARY_PATH']=conf['ld_library_path']
    runner=pathlib.Path(conf['runner']).resolve()
    test='AppWiringTests.GifDecodedPickerDriverTests/'+method
    with (folder/'runner.log').open('w') as f:
        child=subprocess.Popen(net_guard.command(conf['runtime_prefix'],runner,test),cwd=runner.parent,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
        def stop(signum=None,frame=None):
            if child.poll() is None:
                os.killpg(child.pid,signal.SIGTERM)
                try:child.wait(5)
                except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
            if signum is not None: raise SystemExit(124)
        old=signal.signal(signal.SIGTERM,stop)
        try: returncode=child.wait(timeout=140)
        except subprocess.TimeoutExpired:
            stop();raise RuntimeError('XCTest timed out: '+test)
        finally:signal.signal(signal.SIGTERM,old)
    text=(folder/'runner.log').read_text(errors='replace')
    if returncode!=0 or 'NETWORK_ISOLATION_OK' not in text: raise RuntimeError(f'{test} failed {returncode} or network proof missing: {folder/"runner.log"}')
    if 'failed' in text.lower() and re.search(r'with [1-9]\d* failures?',text): raise RuntimeError('XCTest failure')
    return text
def flight(folder):
    record=json.loads((folder/'flight.json').read_text())
    if record['mediaID']!='1_7' or min(record['rect'][2:])<=0: raise ValueError('flight source invalid')
    record['raw']='flight.bgra'
    return {**marker(raw_image(record,folder)), 'rect': record['rect']}
def verify_fixtures():
    known=json.loads((HERE/'fixtures/fixture-manifest.json').read_text())
    assert {item['file'] for item in known}=={'landscape.mp4','portrait.mp4'}
    for item in known:
        data=(HERE/'fixtures'/item['file']).read_bytes()
        if len(data)!=item['bytes'] or hashlib.sha256(data).hexdigest()!=item['sha256']: raise ValueError('fixture bytes changed: '+item['file'])
def interval(values):
    draw=random.Random(1); samples=sorted(statistics.median(draw.choices(values,k=len(values))) for _ in range(10000))
    return [samples[249],samples[9749]]
def main():
    verify_fixtures()
    p=argparse.ArgumentParser();p.add_argument('config',type=pathlib.Path);p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('--rounds',type=int,default=4);p.add_argument('--profile',action='store_true');a=p.parse_args()
    config=json.loads(a.config.read_text()); sides=('base','v6','candidate')
    assert set(config)==set(sides) and 1<=a.rounds<=30
    a.out.mkdir(parents=True,exist_ok=True)
    visual={}
    for side in sides:
        folder=a.out/side/'visual'
        text=run(config[side],'testDecodedResizeReopenAndFlightSource',folder)
        if 'GIF_ACTUAL_PIXELS_AND_FLIGHT_SOURCE_DONE' not in text: raise ValueError('visual test incomplete')
        visual[side]={'snapshots':validate(folder),'flightSource':flight(folder)}
    for side in sides[1:]:
        for key,base in visual['base']['snapshots'].items():
            candidate=visual[side]['snapshots'][key]
            if (candidate['width'],candidate['height'])!=(base['width'],base['height']): raise ValueError(f'different cell geometry {side} {key}')
            if max(abs(x-y) for x,y in zip(candidate['box'],base['box']))>3: raise ValueError(f'marker crop differs {side} {key}')
        source,other=visual['base']['flightSource'],visual[side]['flightSource']
        if max(abs(x-y) for x,y in zip(source['rect'],other['rect']))>1: raise ValueError(f'flight origin mismatch {side}')
        if (source['width'],source['height'])!=(other['width'],other['height']): raise ValueError(f'flight source raster size mismatch {side}')
        if max(abs(x-y) for x,y in zip(source['box'],other['box']))>3: raise ValueError(f'flight source crop mismatch {side}')
    (a.out/'visual.json').write_text(json.dumps(visual,indent=2))
    results={s:[] for s in sides}
    orders=list(itertools.permutations(sides))
    for i in range(a.rounds):
        for side in orders[i%len(orders)]:
            folder=a.out/side/f'round-{i}'
            text=run(config[side],'testRealDecodedPauseTimings',folder)
            rows=parse(text)
            if a.profile and not all(re.search(r'^'+key+r' ',text,re.M) for key in ('GIFPauseProbe','GIFClockProbe')): raise ValueError('missing profiling output')
            results[side].append(rows)
        print('completed paired round',i+1,flush=True)
    report={'profileOnly':a.profile,'results':results,'medians':{s:{k:statistics.median(r[k] for r in rows) for k in rows[0]} for s,rows in results.items()}}
    for side in sides[1:]:
        deltas={k:[new[k]-old[k] for new,old in zip(results[side],results['base'])] for k in results['base'][0]}
        report[side+'-minus-base']={k:{'pairedMedianNs':statistics.median(values),'bootstrap95Ns':interval(values)} for k,values in deltas.items()}
    (a.out/'timings.json').write_text(json.dumps(report,indent=2));print(json.dumps(report['medians'],indent=2))
if __name__=='__main__': main()
