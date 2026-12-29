"""Visualize temporal lag on one verified row of a synthetic waterfall.

Take the 223 pixels along the illuminated lip. Stack their values over time,
then measure the largest absolute linear RGB channel difference at each
pixel against the unfiltered water. The first frame without waterfall tags is separate.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import tempfile

from render_water_bench import png
from render_water_shore_scale import typeset
import validate_gpu_impact_foam_temporal as test
from validate_gpu import require


def measure(folder, groups):
    lip = groups['lip']
    require(len(lip) == 223 and lip == list(range(lip[0], lip[0] + len(lip))) and
            lip[0] // test.W == lip[-1] // test.W, 'Expected a single row of lip samples')
    xs = lip + groups['inner']
    images, trace = [], []
    for frame in range(25):
        ref = test.pixels(folder / f'scene{frame}.raw', xs)
        actual = test.pixels(folder / f'history{frame}.raw', xs)
        delta = [test.bank.difference(p, q) for p, q in zip(ref, actual)]
        n = len(lip)
        images.append((ref[:n], actual[:n], delta[:n]))
        trace.append(dict(frame=frame, sheet_tag=frame < 24, lip_mean=statistics.mean(delta[:n]),
                          lip_max=max(delta[:n]), inner_mean=statistics.mean(delta[n:]),
                          inner_max=max(delta[n:])))
    return images, trace


def plate(path, old, new, trace):
    require(all(a[0] == b[0] == b[1] for a,b in zip(old,new)), 'Changed input or leaking lip')
    require(all(t['lip_max'] == t['inner_max'] == 0. for t in trace['candidate']),
            'History reached moving foam or its exit')
    w,h = 1040,686
    bg,ink,mute = (10,24,36),(241,247,250),(163,192,207)
    mint,orange,blue = (94,239,205),(255,168,105),(105,174,251)
    labels = []

    def text(x,y,size,label,color=ink,cn=False):
        labels.append((x,y,size,400 if cn else 600,color,label,
                       'Microsoft YaHei UI' if cn else 'Segoe UI'))

    text(25,15,15,'A U R O R A    /    W A T E R    L A B',mint)
    text(24,40,30,'Where the waterfall meets the pool')
    text(25,86,17,'同一排 223 个像素。每行代表一帧，时间从上到下，最后一行只移除了水帘识别标记。',mute,True)
    text(787,20,16,'FOAM   /   60 Hz',mint)
    text(787,51,16,'显卡合成测试   ·   固定机位',mute,True)
    panels = [(65,'Current light','当前帧'),(306,'Old filter','旧版滤波'),
              (547,'Old error','旧版偏差'),(788,'New error','新版偏差')]
    for x,en,cn in panels:
        text(x,133,18,en)
        text(x+127,134,16,cn,mute,True)
    for i in (0,6,12,18,23):
        text(24,161+i*6,13,str(i+1),mute)
    text(24,318,13,'25',mute)
    text(65,350,16,'Light uses the same scale in both panels. Orange shows absolute RGB error up to 0.04.',mute)
    text(65,377,16,'前两栏用同一亮度范围。后两栏越亮，表示混入旧帧后的偏差越大。',mute,True)
    text(24,421,18,'Mean error')
    text(156,422,16,'平均偏差',mute,True)
    for x,caption,color in [(327,'Old · Lip',orange),(530,'Old · Inner pool',blue),(769,'New · Both areas',mint)]:
        text(x,421,17,caption,color)
    x0,x1,y0,y1 = 98,995,470,604
    top = .02
    for k in range(5):
        text(21,y1-round((y1-y0)*k/4)-10,15,f'{k*.005:.3f}',mute)
    for i in (0,5,11,17,23):
        text(x0+round((x1-x0)*i/24)-6,617,14,str(i+1),mute)
    text(x1-9,617,14,'25',ink)
    text(24,651,15,'只开落点泡沫，关闭光学涟漪。第 25 帧移除水帘标记。',mute,True)
    text(493,651,15,'Foam only. Sheet tags removed on frame 25.',mute)
    canvas = typeset(w,h,labels,bg)
    require(all(r[-24:] == bytes(bg)*8 for r in canvas),'Caption outside frame')

    def spot(x,y,r,color):
        for j in range(y-r,y+r+1):
            for k in range(x-r,x+r+1):
                if (j-y)**2+(k-x)**2<=r*r:
                    canvas[j][3*k:3*k+3] = bytes(color)

    def line(a,b,color,r=1):
        n=max(abs(b[0]-a[0]),abs(b[1]-a[1]),1)
        for i in range(n+1):
            spot(*(round(u+(v-u)*i/n) for u,v in zip(a,b)),r,color)

    def ramp(t,low,high):
        return bytes(round(a+(b-a)*max(0.,min(1.,t))) for a,b in zip(low,high))

    def light(row):
        return b''.join(ramp((test.bank.imp.luma(p)-.10)/.28,(9,37,55),(204,253,241)) for p in row)

    def error(row):
        return b''.join(ramp(v/.04,(19,47,63),orange) for v in row)

    for i,(a,b) in enumerate(zip(old,new)):
        for (x,_,_),pixels in zip(panels,(light(a[0]),light(a[1]),error(a[2]),error(b[2]))):
            y = 168+i*6+(12 if i==24 else 0)
            for j in range(6):
                canvas[y+j][3*x:3*x+len(pixels)] = pixels
    for k in range(5):
        y = y1-round((y1-y0)*k/4)
        line((x0,y),(x1,y),(41,65,81),0)
    for name,field,color in [('baseline','lip_mean',orange),('baseline','inner_mean',blue),
                              ('candidate','lip_mean',mint)]:
        pts = [(x0+round((x1-x0)*i/24),y1-round((y1-y0)*s[field]/top)) for i,s in enumerate(trace[name])]
        require(min(y for _,y in pts)>=y0,'Chart range exceeded')
        for a,b in zip(pts,pts[1:]):
            line(a,b,color)
        for x,y in pts:
            spot(x,y,3,color)
    png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in canvas])


def export(frames, trace, details, path, report):
    before, after = details['baseline'], details['candidate']
    require(before['gl'] == after['gl'] and before['row']['scene_sha256'] == after['row']['scene_sha256'],
            'Different driver or input frame sequence')
    plate(path,frames['baseline'],frames['candidate'],trace)
    payload = dict(ok=True,scope=__doc__,shader_sha256=details['candidate']['digest'],
                   baseline_sha256=details['baseline']['digest'],plate_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   scene_sha256=details['candidate']['row']['scene_sha256'],graphics=details['candidate']['gl'],
                   frames_per_second=60,zero_based_frames=True,trace=trace)
    with report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(payload,indent=2,allow_nan=False)+'\n')


def main(sequence=test.gpu.Runner):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=test.gpu.SHADERS)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    roots = dict(baseline=args.baseline.resolve(),candidate=args.shaders.resolve())
    outputs = [args.plate.resolve(),args.report.resolve()]
    require(args.cxx and len(set(outputs)) == 2 and all(not o.exists() and
            all(root not in o.parents for root in roots.values()) for o in outputs), 'Supply fresh paths')
    frames,trace,details = {},{},{}
    for label,root in roots.items():
        digest = test.bind(root)
        with tempfile.TemporaryDirectory(dir=outputs[1].parent,prefix='contact-strip-') as tmp:
            folder = Path(tmp)
            r = sequence(folder,args.cxx)
            groups = {}
            row = test.run_case(r,'foam',24,label=='baseline',groups)
            frames[label],trace[label] = measure(folder,groups)
            details[label] = dict(row=row,gl=r.gl,digest=digest)
            require(test.gpu.shader_digest()==digest,'Shader changed')
    export(frames,trace,details,*outputs)


if __name__=='__main__':
    main()
