"""Follow diagonal water on a synthetic slope using production capture shaders.

Use a full Windows checkout, MinGW and OpenGL 3.3. The plate shows the
change in the captured unit normal caused by WATER_FLOW, in false color.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_shore_breakup import bind, VERTEX
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require

W, H = 320, 180
TIMES = (0., .25, .50)
HEIGHT = 3.25
# Use the same grade for both headings. (1,3) / sqrt(10) * sqrt(2)/8.
DIAGONAL = (.125, .125)
ASYMMETRIC = (.125/math.sqrt(5.), .375/math.sqrt(5.))
OPTIONS = dict(WATER_OPTICS=1, WATER_WAVES=1, WATER_WAVE_STRENGTH=1.,
               WATER_WAVE_SPEED=1, WATER_FFT=0, WATER_SURFACE_DETAIL=1,
               IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_SCREEN_REFLECTIONS=0,
               WATER_DEPTH_TINT=0, FOG_ENABLED=0)


def capture(runner, vertex, bindings, t, enabled, slope, camera_speed=1.28, size=(W,H)):
    # Translation parallel to the plane. View geometry and window depth
    # remain fixed while samples follow the current or a fixed spot at speed zero.
    width,height = size
    sx, sz = slope
    grade = math.hypot(sx,sz)
    step = camera_speed*t/grade
    eye = (8.+sx*step, 64.+HEIGHT-grade*camera_speed*t, 8.+sz*step)
    # World Y becomes view Z and world Z becomes -view Y at 90 degrees pitch.
    normal = bench.unit((sx,-sz,1.))
    anchor = tuple(map(math.floor, eye))
    values = dict(cameraPositionInt=anchor, cameraPositionFract=bench.sub(eye, anchor),
                  benchNormal=normal, benchEyeHeight=(HEIGHT*normal[2],),
                  frameTimeCounter=(t,), viewWidth=(width,), viewHeight=(height,))
    uniforms = [(name,kind,values.get(name,val)) for name,kind,val in bindings]
    textures = [('gtexture',[[(.15,.34,.42,.55)]],'RGBA32F'),
                ('lightmap',[[(1.,)*4]],'RGBA32F')]
    textures.extend((n,[[(1.,0.,0.,0.)]],'R32F') for n in ('colortex5','colortex6','depthtex1'))
    _, fs = runner.pair('gbuffers_water',dict(OPTIONS,WATER_FLOW=enabled))
    image = runner.render('Slope normal',(vertex,fs),width,height,textures,uniforms,
                          optional=[name for name,_,_ in textures+uniforms],
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),read_target=1)
    require(bench.finite_image(image) and all(abs(bench.dot(p[:3],p[:3])-1.)<.001
            and 0.<p[3]<1. for row in image for p in row), 'Invalid water capture')
    return image, hashlib.sha256(runner.last_output.read_bytes()).hexdigest()


def compare(runner, trees, asymmetric=False):
    slope = ASYMMETRIC if asymmetric else DIAGONAL
    vertex = runner.scratch/'slope.vert'
    gpu.write_text(vertex,VERTEX)
    bindings = bench.make_scene(90.)['uniforms']  # Same projection aspect as the plate.
    disabled, frames, stats = {}, {}, {}
    for name, root in trees.items():
        digest = bind(root)
        frames[name] = []
        samples = []
        for t in TIMES:
            off, h0 = capture(runner,vertex,bindings,t,0,slope)
            on, h1 = capture(runner,vertex,bindings,t,1,slope)
            require(disabled.setdefault(t,h0)==h0, 'Flow-off image changed')
            pairs = [(a,b) for ra,rb in zip(off,on) for a,b in zip(ra,rb)]
            require(all(a[3]==b[3] for a,b in pairs), 'Depth changed')
            delta = [bench.sub(b[:3],a[:3]) for a,b in pairs]
            frames[name].append(delta)
            energy = sum(bench.dot(p,p) for p in delta)
            require(energy>0., 'No flow response')
            if t==0.:
                initial = energy
            correlation = sum(bench.dot(p,q) for p,q in zip(delta,frames[name][0]))/math.sqrt(energy*initial)
            samples.append(dict(time_s=t, correlation=correlation, rms_ratio=math.sqrt(energy/initial),
                                off_sha256=h0, on_sha256=h1))
            print(name,t,correlation,samples[-1]['rms_ratio'],flush=True)
        require(bind(root)==digest, 'Shader tree changed during capture')
        stats[name] = dict(shader_sha256=digest, samples=samples)
    require(stats['before']['shader_sha256'] != stats['after']['shader_sha256'], 'Supply distinct trees')
    old, new = (s['samples'][-1] for s in stats.values())
    require(old['rms_ratio']<.65 and (asymmetric or old['correlation']<.5), 'Old cancellation missing')
    require(new['correlation']>.98 and abs(new['rms_ratio']-1.)<.03, 'Pattern failed to follow slope')
    report = dict(ok=True, shader_sha256=stats['after']['shader_sha256'], graphics=runner.gl,
                  scope=__doc__, size=[W,H], world_normal_before_normalization=[slope[0],1.,slope[1]],
                  horizontal_blocks_per_second=1.28, options=OPTIONS, depth_exact=True,
                  unchanged_disabled=True, metric='Uncentered similarity and relative RMS of '
                  'all three components of the normal difference against time zero.',
                  **stats)
    if asymmetric:
        report['direction_xz'] = [1,3]
    return frames, report


def color(p):
    # Signed tilt along a fixed view-plane axis, one scale for all frames.
    x = max(-1.,min(1.,(.8*p[0]+.6*p[1])/.075))
    palette = [(249,192,123),(143,83,70),(13,38,61),(8,132,149),(164,255,232)]
    u = (x+1.)*2.
    i = min(3,int(u))
    return bytes(round(a+(b-a)*(u-i)) for a,b in zip(palette[i],palette[i+1]))


def plate(frames, report, path):
    width,height = 1200,688
    bg,ink,muted = (9,25,38),(241,248,252),(163,191,207)
    mint,warm = (99,236,206),(255,190,134)
    labels = []
    def text(x,y,size,value,ink=ink,weight=600,font='Segoe UI'):
        labels.append((x,y,size,weight,ink,value,font))
    def zh(x,y,size,value,ink=muted):
        text(x,y,size,value,ink,400,'Microsoft YaHei UI')

    text(28,14,16,'A U R O R A    /    W A T E R    L A B',mint)
    asymmetric = 'direction_xz' in report
    if asymmetric:
        text(26,38,35,'Following a 1:3 current   /   X to Z',ink,700)
        zh(28,89,18,'水平流向 X : Z = 1 : 3，沿坡追踪同一处水纹，观察强度变化。')
    else:
        text(26,38,35,'Following a diagonal current',ink,700)
        zh(28,89,18,'沿斜坡同步移动镜头，观察同一处水纹在半秒内的变化。')
    text(745,30,18,'SYNTHETIC PLANE     /     OPENGL',muted)
    zh(746,61,17,'合成测试平面    ·    法线诊断    ·    非游戏截图')
    xs = (188,520,852)
    ys = (166,401)
    for x,t in zip(xs,TIMES):
        text(x,128,21,f'{t:.2f} s')
    for i,name in enumerate(('before','after')):
        y = ys[i]
        accent = (warm,mint)[i]
        text(28,y+47,27,name.title(),accent)
        names = ('旧版  斜向混合','新版  顺坡移动') if asymmetric else ('旧版  分轴叠加','新版  顺坡移动')
        zh(29,y+88,18,names[i],ink)
        for x,sample in zip(xs,report[name]['samples']):
            text(x,y+187,16,f"r   {sample['correlation']:+.5f}",accent)
            text(x+157,y+187,16,f"RMS   {sample['rms_ratio']*100:.3f}%",muted)
    text(28,620,16,'Signed normal change',ink)
    text(224,620,16,'−',warm)
    text(401,620,16,'+',mint)
    text(468,620,16,'r    Pattern similarity to 0 s',muted)
    text(779,620,16,'RMS    Strength relative to 0 s',muted)
    zh(28,649,16,'水流引起的法线变化    ·    所有画面使用相同色标')
    zh(468,649,16,'与起始水纹的相似度')
    zh(779,649,16,'相对于起始水纹的强度')
    board = typeset(width,height,labels,bg)
    require(all(r[-36:]==bytes(bg)*12 for r in board),'Label exceeds safe area')
    for y,sequence in zip(ys,frames.values()):
        for x,frame in zip(xs,sequence):
            for j in range(H):
                a = (H-1-j)*W
                board[y+j][3*x:3*(x+W)] = b''.join(map(color,frame[a:a+W]))
    for y in range(626,636):
        board[y][3*244:3*392] = b''.join(color(((i/147.*2.-1.)*.075/.8,0.,0.)) for i in range(148))
    bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--asymmetric',action='store_true',
                   help='Use a 1:3 X/Z current at the original grade and horizontal speed')
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    out,image = args.report.resolve(),args.plate.resolve()
    trees = dict(before=args.baseline.resolve(strict=True),after=args.shaders.resolve(strict=True))
    require(args.cxx and out!=image and all(path.drive==gpu.ROOT.drive and not path.exists()
            and not any(root in path.parents for root in trees.values()) for path in (out,image)),
            'Use MinGW and new output paths on the project drive outside both shader trees')
    with tempfile.TemporaryDirectory(prefix='diagonal-',dir=out.parent) as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            frames,report = compare(runner,trees,args.asymmetric)
    plate(frames,report,image)
    report['plate_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    gpu.write_text(out,json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
