"""Capture rapids with the production gbuffers_water fragment on synthetic planes.

A fixed top-down camera sees either a nominally up-facing water top with a
varying depth gradient or a mesh normal following that gradient. Off/on pairs
isolate the current from the underlying wind. Optional GPU timing is separate.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
import render_water_diagonal as slope
from render_water_shore_breakup import bind, VERTEX
from render_water_shore_scale import typeset
import validate_gpu as gpu
from validate_gpu import require


SIZE = 192
VIEWS = ((.3125,50.),(.875,50.),(1.,50.),(1.125,50.),(1.,49.5),(1.,50.5))
GRADES = (.125,.3125,.5,1.)


def compare(runner,trees,timed):
    # The more inclined nominal normals would fail the existing 0.95
    # optical top gate. Do not change that gate to force an observation.
    bindings = slope.bench.make_scene(90.,64,64)['uniforms']
    up = runner.scratch/'top.vert'
    actual = runner.scratch/'plane.vert'
    gpu.write_text(up,VERTEX.replace('normalView = benchNormal;', 'normalView = vec3(0.,0.,1.);'))
    gpu.write_text(actual,VERTEX)
    hashes = {name:bind(tree) for name,tree in trees.items()}
    require(len(set(hashes.values()))==2,'Two different revisions required')
    frames = {name:{} for name in trees}
    samples = []
    for grade,clock in ([(g,50.) for g in GRADES] if timed else VIEWS):
        follows = grade<=.3125
        vertex = actual if follows else up
        row = dict(grade=grade,seconds=clock,vertex_normal='slope' if follows else 'up')
        draws = {}
        runner.draws = []
        for label,root in trees.items():
            bind(root)
            args = (runner,vertex,bindings,clock)
            # The oversized fullscreen triangle extends toward +X. Aim
            # downhill at -X so even the vertex outside the viewport
            # intersects the plane in front of the camera.
            opts = dict(slope=(-grade,0.),camera_speed=0.,size=(SIZE,SIZE))
            off,h0 = slope.capture(*args,enabled=0,**opts)
            on,h1 = slope.capture(*args,enabled=1,**opts)
            draws[label] = (*runner.draws[-1],runner.sources)
            require(row.setdefault('off_sha256',h0)==h0,'Flow-off image changed')
            require(all(p[3]==q[3] for a,b in zip(on,off) for p,q in zip(a,b)),'Depth changed')
            delta = [slope.bench.sub(p[:3],q[:3]) for a,b in zip(on,off) for p,q in zip(a,b)]
            rms = math.sqrt(sum(slope.bench.dot(v,v) for v in delta)/len(delta))
            row[label] = dict(normal_sha256=h1,rms=rms)
            frames[label][grade,clock] = delta
        if grade==.125:
            require(row['before']==row['after'],'Shallow bypass changed')
        if grade==1. and clock==50.:
            require(row['before']['rms']<.001 and row['after']['rms']>.02,'Axial case failed')
        if timed:
            row['timing'] = measure(runner,dict(baseline=draws['before'],candidate=draws['after']),
                                    'slope'+str(len(samples)))
        samples.append(row)
        print(grade,clock,row['before']['rms'],row['after']['rms'],flush=True)
    require(hashes=={name:bind(tree) for name,tree in trees.items()},'Source changed')
    result = dict(ok=True,scope=__doc__,graphics=runner.gl,baseline_sha256=hashes['before'],
                  shader_sha256=hashes['after'],size=[SIZE,SIZE],options=slope.OPTIONS,
                  off_exact=True,depth_exact=True,samples=samples)
    return frames,result


def plate(frames,result,path):
    w,h = 1192,714
    bg,ink,muted = (9,25,38),(241,248,252),(163,191,207)
    mint,warm = (99,236,206),(255,190,134)
    labels = []
    def text(x,y,n,value,color=ink):
        labels.append((x,y,n,600,color,value,'Segoe UI'))
    def zh(x,y,n,value,color=muted):
        labels.append((x,y,n,400,color,value,'Microsoft YaHei UI'))
    text(25,14,16,'A U R O R A    /    W A T E R    L A B',mint)
    text(24,40,32,'A current on a steep slope')
    zh(26,86,18,'中间三列取同一坡面，左右两列取相邻坡度。看第 50 秒时水纹是否消失。')
    text(850,30,18,'OPENGL   /   SLOPE TEST',muted)
    zh(850,61,16,'实际法线采集   ·   合成坡面')
    views = ((.875,50.),(1.,49.5),(1.,50.),(1.,50.5),(1.125,50.))
    locations = { (r['grade'],r['seconds']):r for r in result['samples'] }
    for i,(grade,t) in enumerate(views):
        x = 151+204*i
        text(x,123,18,f'{t:.1f} s',mint if i==2 else ink)
        text(x+81,124,16,f'g = {grade:g}',muted)
    for i,name in enumerate(('before','after')):
        y = 160+239*i
        accent = (warm,mint)[i]
        text(24,y+53,26,name.title(),accent)
        zh(25,y+94,18,('旧版','新版')[i],ink)
        for j,k in enumerate(views):
            text(151+204*j,y+196,17,f"RMS    {locations[k][name]['rms']:.5f}",accent)
    text(25,643,17,'g = drop per horizontal block. Colors show the signed normal change caused by the current, measured at one scale.',muted)
    zh(25,670,17,'g 表示水平每前进一格所下降的高度。用同一色标表示水流引起的法线偏转，深蓝代表偏转接近零。')
    board = typeset(w,h,labels,bg)
    require(all(r[-36:]==bytes(bg)*12 for r in board),'Label exceeds safe area')
    for i,group in enumerate(frames.values()):
        for j,key in enumerate(views):
            x = (151+204*j)*3
            frame = group[key]
            for row in range(SIZE):
                base = (SIZE-1-row)*SIZE
                board[160+239*i+row][x:x+3*SIZE] = b''.join(map(slope.color,frame[base:base+SIZE]))
    slope.bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--timed',action='store_true')
    group.add_argument('--plate',type=Path)
    args = p.parse_args()
    trees = dict(before=args.baseline.resolve(),after=args.shaders.resolve())
    out = args.report.resolve()
    targets = [out] if args.timed else [out,args.plate.resolve()]
    require(args.cxx and len(set(targets))==len(targets) and all(not f.exists() and
            all(t not in f.parents for t in trees.values()) for f in targets),'Supply new output paths')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='rapids-capture-') as tmp:
        frames,data = compare(timer(Path(tmp),args.cxx),trees,args.timed)
    if args.plate:
        plate(frames,data,args.plate)
        data['plate_sha256'] = hashlib.sha256(args.plate.read_bytes()).hexdigest()
    with out.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
