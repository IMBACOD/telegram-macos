#!/usr/bin/env python3
"""Generate original silent geometry-target clips and validate crop assay independently of Telegram."""
import argparse, hashlib, io, json, math, pathlib, subprocess
from PIL import Image, ImageDraw, ImageOps

ROOT=pathlib.Path(__file__).parent
FIXTURE=ROOT/'fixtures'
def run(args,**kw):
    return subprocess.run(args,check=True,**kw)
def make_clip(name,w,h):
    FIXTURE.mkdir(exist_ok=True)
    file=FIXTURE/(name+'.mp4')
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{w}x{h}','-r','25','-i','-','-an','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-bf','0','-g','25','-movflags','+faststart',str(file)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as p:
        for i in range(75):
            im=Image.new('RGB',(w,h),(45,32,55)); d=ImageDraw.Draw(im)
            # Strongly asymmetric non-green markers; center circle is invariant across all frames.
            d.rectangle((0,0,w//4,h-1), fill=(185,28,40))
            d.rectangle((3*w//4,0,w-1,h-1), fill=(32,55,180))
            d.rectangle((w//4,0,3*w//4,h//8), fill=(220,130,25))
            d.rectangle((w//4,7*h//8,3*w//4,h-1), fill=(175,55,150))
            cx,cy=w//2,h//2
            d.ellipse((cx-26,cy-26,cx+26,cy+26),fill=(12,235,25))
            # White square moves in a strip below marker: decoded frames demonstrably change.
            x=w//3+(i*3)%(w//3-12); y=cy+35
            d.rectangle((x,y,x+11,y+11),fill=(235,235,235))
            p.stdin.write(im.tobytes())
        p.stdin.close()
        if p.wait()!=0: raise RuntimeError('ffmpeg failed')
    probe=json.loads(run(['ffprobe','-v','error','-show_streams','-of','json',str(file)],capture_output=True).stdout)
    stream=probe['streams'][0]
    assert len(probe['streams'])==1 and stream['codec_name']=='h264' and (stream['width'],stream['height'])==(w,h)
    assert stream['nb_frames']=='75' and stream['avg_frame_rate']=='25/1'
    raw=run(['ffmpeg','-v','error','-i',str(file),'-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True).stdout
    size=w*h*3; assert len(raw)==75*size
    frames=[raw[i:i+size] for i in range(0,len(raw),size)]
    hashes={hashlib.sha256(f).hexdigest() for f in frames}
    assert len(hashes)>=60, 'motion not actually decoded'
    return {'file':file.name,'width':w,'height':h,'bytes':file.stat().st_size,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'decodedFrames':len(frames),'distinctDecodedFrames':len(hashes),'frame0SHA256':hashlib.sha256(frames[0]).hexdigest()}
def marker(image):
    # BGRA and RGBA both retain G in channel 1, R/B threshold symmetric.
    im=image.convert('RGB'); w,h=im.size
    points=[(x,y) for y in range(h) for x in range(w) if (lambda p:p[1]>=130 and p[1]>=p[0]+55 and p[1]>=p[2]+55)(im.getpixel((x,y)))]
    if not points: raise ValueError('green decoded marker missing')
    x0,x1=min(p[0] for p in points),max(p[0] for p in points); y0,y1=min(p[1] for p in points),max(p[1] for p in points)
    a,b=x1-x0+1,y1-y0+1
    if min(a,b)<5: raise ValueError('marker too small')
    if max(a,b)/min(a,b)>1.16: raise ValueError(f'non-circular marker {a}x{b} (stretched?)')
    center=((x0+x1)/2,(y0+y1)/2)
    if abs(center[0]-(w-1)/2)>w*.08 or abs(center[1]-(h-1)/2)>h*.08: raise ValueError(f'marker is not centered: {center}')
    coverage=len(points)/(a*b)
    if not .64<=coverage<=.91: raise ValueError(f'not a circle: coverage={coverage:.3f}')
    return {'box':[x0,y0,x1,y1],'markerWidth':a,'markerHeight':b,'coverage':coverage,'center':list(center),'width':w,'height':h}
def raw_image(record,folder):
    w,h,row=int(record['width']),int(record['height']),int(record['bytesPerRow'])
    if w<1 or h<1 or row<w*4: raise ValueError('invalid pixel dimensions')
    file=folder/record['raw']
    if file.parent.resolve()!=folder.resolve(): raise ValueError('invalid snapshot path')
    raw=file.read_bytes()
    if len(raw)!=row*h: raise ValueError(f'expected {row*h} bytes; got {len(raw)}')
    return Image.frombytes('RGBA',(w,h),raw,'raw','BGRA',row)
def validate(folder):
    records=json.loads((folder/'manifest.json').read_text())
    required={(shape,stage) for shape in ('landscape','portrait') for stage in ('playing','paused','narrow','wide','released','reopened')}
    actual={(r['shape'],r['stage']) for r in records}
    if len(records)!=len(required) or actual!=required: raise ValueError(f'missing/duplicate stages: {required-actual}')
    result={}
    for record in records:
        k=(record['shape'],record['stage'])
        expected=(320,240) if k[0]=='landscape' else (240,320)
        if tuple(record['sourceSize'])!=expected: raise ValueError(f'wrong source size: {k}')
        # A held video/thumbnail crop is rendered into the actual cell rect; no silently reduced or blank capture.
        im=raw_image(record,folder)
        w,h=im.size
        sx=w/float(record['cellWidth']); sy=h/float(record['cellHeight'])
        if abs(sx/sy-1)>.05: raise ValueError(f'nonuniform snapshot scaling: {k}')
        result['/'.join(k)]=marker(im)
    for shape in ('landscape','portrait'):
        narrow=result[shape+'/narrow']; wide=result[shape+'/wide']
        if narrow['width']>=wide['width']: raise ValueError(f'cell size did not actually change: {shape}')
    return result
def synthetic_tests():
    ok=bad=0
    for name,w,h in [('landscape',320,240),('portrait',240,320)]:
        raw=run(['ffmpeg','-v','error','-i',str(FIXTURE/(name+'.mp4')),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True).stdout
        source=Image.frombytes('RGB',(w,h),raw)
        for out in [(85,98),(138,98),(114,98)]:
            marker(ImageOps.fit(source,out,method=Image.Resampling.BICUBIC)); ok+=1
        # deliberately non-uniform resize far enough from source ratio to ensure detection
        try: marker(source.resize((80,150) if name=='landscape' else (150,80)))
        except ValueError: bad+=1
        else: raise AssertionError('stretched frame falsely passed')
    try: marker(Image.new('RGB',(120,98),'black'))
    except ValueError: bad+=1
    else: raise AssertionError('blank frame falsely passed')
    print(f'SYNTHETIC visual guards: {ok} aspect-fill PASS; {bad} corrupted cases REJECTED. Not Telegram tests.')
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--generate',action='store_true');p.add_argument('--snapshots',type=pathlib.Path);a=p.parse_args()
    if a.generate:
        results=[make_clip('landscape',320,240),make_clip('portrait',240,320)]
        (FIXTURE/'fixture-manifest.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2));synthetic_tests()
    if a.snapshots: print(json.dumps(validate(a.snapshots),indent=2))
