"""Render a synthetic lantern wall reflected in water, with a 64-step SSR budget.

The camera is rolled 45 degrees. We display a level crop by picking exact
pixels, with no interpolation. This is an OpenGL diagnostic, not gameplay.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as glsl
import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import FORMATS, slab_scene
from validate_water_depth import inverse_matrix, perspective_matrix

N, F = 320, 256
U = math.sqrt(.5)
BAND_X, BAND_Y = range(-75,75), range(-56,-50)
ANGLES = (-.10, 0., .10)
OPTIONS = dict(WATER_OPTICS=1, WATER_REFLECTION_STRENGTH=.75, WATER_SCREEN_REFLECTIONS=1,
               WATER_REFLECTION_STEPS=64, WATER_TRACE_TILES=0, WATER_CELESTIAL_GLINT=0,
               WATER_FOAM=0, WATER_REFRACTION=0, WATER_LAKE_GUARD=0, SKY_STYLE=0, FOG_ENABLED=0,
               SCENE_COLOR_MODE=1, TONE_MAPPING=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True)


def wall(x, y):
    """Linear HDR mural on the opaque wall. The waterline is y = -32."""
    if y < -32.:
        return (.007, .046, .077)
    a = abs(x)
    tower = abs((x+14.) % 28.-14.)
    h = y+32.
    high = a < 14.
    roof = 37. if high else 29.+3.*(a>42.)
    eave = roof-.65*tower
    if h > eave:
        if tower < .7 and h < roof+3.:
            return (3., 1., .2)
        return (.15+.36*math.exp(-abs(h-21.)/10.), .18, .46)
    if h >= eave-3.:
        return (.09,.16,.28) if h > eave-1. else (.017,.028,.070)
    if h < 2.:
        return (.024, .085, .11)
    if h < 4. or abs(h-10.)<.7:
        return (.17,.075,.05)
    if tower > 12.:
        return (.04,.127,.20)
    if 11. < h < 23.+4.*high-.5*tower and tower < 9.:
        if min(abs(tower),abs(tower-5.),abs(h-16.),abs(h-19.)) < .51:
            return (.25,.081,.028)
        return (5.,1.65,.22) if high or a>42. else (.35,2.4,4.2)
    if h < 9. and abs(tower-6.)<1.6:
        return (.9,.24,.05)
    return (.055,.030,.077)


def fixture(angle):
    projection = perspective_matrix(math.degrees(2*math.atan(.5*N/F)), 1., .05, 128.)
    model = ((U,-U,0.,0.),(U,U,0.,0.),(0.,0.,1.,0.),(0.,0.,0.,1.))
    values = dict(gbufferProjection=matrix_uniform(projection),
                  gbufferProjectionInverse=matrix_uniform(inverse_matrix(projection)),
                  gbufferModelViewInverse=matrix_uniform(model),
                  upPosition=(U,U,0.), sunPosition=(U,U,0.), shadowLightPosition=(U,U,0.))
    uniforms = [(k,t,values.get(k,v)) for k,t,v in slab_scene()['uniforms']]
    def depth(z):
        return .5+.5*(projection[2][3]/z-projection[2][2])
    t = math.radians(angle)
    normal = (U*(math.cos(t)+math.sin(t)), U*(math.cos(t)-math.sin(t)), 0.)
    background = depth(8.)
    images = {k:[] for k in ('colortex0','colortex5','colortex6','colortex7','colortex8',
                             'colortex9','depthtex0','depthtex1')}
    for j in range(N):
        rows = {k:[] for k in images}
        for i in range(N):
            x,y = (i-j)*.5,(i+j+1-N)*.5
            # Eye sqrt(2) above a level plane. The rolled view ray has
            # vertical component sqrt(2)*y/F, giving a hit distance -F/y in Z.
            water = y < -F/8.
            z = depth(-F/y) if water else background
            color = wall(x,y)+(1.,)
            rows['colortex0'].append((.02,.07,.10,1.) if water else color)
            rows['colortex5'].append(color)
            rows['colortex6'].append((background,0.,0.,1.))
            rows['colortex7'].append(normal+(z,) if water else (0.,)*4)
            rows['colortex8'].append((1./255.,0.,1.,0.) if water else (0.,)*4)
            rows['colortex9'].append((.5,0.,0.,1.))
            rows['depthtex0'].append((z,0.,0.,1.))
            rows['depthtex1'].append((background,0.,0.,1.))
        for k in images:
            images[k].append(rows[k])
    return [(k,v,FORMATS[k]) for k,v in images.items()], uniforms


def trace_probe():
    # Observe the exact query used by the production resolve on a separate
    # draw. The plate always uses the original, uninstrumented programs.
    src = glsl.expand(glsl.SHADERS/'composite1.fsh')
    hook = 'hitPixel, hitView, hitRGB, hitDistance, hitConfidence, steps, outcome);'
    require(src.count(hook)==1 and src.count('color = scene;')==1,'Update trace probe')
    return (src.replace('\n','\nlayout(location=1) out vec4 probe;\n',1)
            .replace('color = scene;','color = scene; probe = vec4(-1.);')
            .replace(hook,hook+'\n probe = vec4(float(outcome),float(steps),hitConfidence,hit?hitRGB.r:0.);'))


def sample(image, x, y):
    # Inverse roll. Return a pixel centered at (x, y+0.5) on the mural grid.
    return image[N//2-x+y][N//2+x+y]


def capture(runner, programs, angle):
    textures, uniforms = fixture(angle)
    optional = [k for k,_,_ in textures+uniforms]
    plain, probe, final = programs
    image = runner.render('Water',plain,N,N,textures,uniforms,optional=optional)
    record = runner.render('Wall hits',probe,N,N,textures,uniforms,optional=optional,
                           extra_targets=((1,1,'RGBA32F'),),read_target=1)
    frame = runner.render('Display',final,N,N,[('colortex0',image,'RGBA32F')])
    require(all(bench.finite_image(a) for a in (image,record,frame)), 'Non-finite GPU result')
    # Sample only the reflected window band, not the entire viewport.
    band = [(x,y) for y in BAND_Y for x in BAND_X]
    rays = [sample(record,x,y) for x,y in band]
    colors = [sample(image,x,y) for x,y in band]
    hits = sum(p[0]==1 for p in rays)
    metrics = dict(normal_degrees=angle, rays=len(rays), hits=hits, misses=sum(p[0]==0 for p in rays),
                   mean_confidence=sum(p[2] for p in rays)/len(rays),
                   max_steps=max(p[1] for p in rays), peak_hit_red=max(p[3] for p in rays),
                   mean_linear_red=sum(p[0] for p in colors)/len(colors),
                   display_sha256=hashlib.sha256(runner.last_output.read_bytes()).hexdigest())
    print(metrics,flush=True)
    crop = [[sample(frame,x,y) for x in range(-85,85)] for y in range(-65,11)]
    return bench.display_rows(crop), metrics


def compare(runner, trees):
    frames, data = {}, {}
    for key,root in trees.items():
        digest = bind(root)
        programs = (runner.pair('composite1', OPTIONS), runner.pair('composite1', OPTIONS, trace_probe()),
                    runner.pair('final', OPTIONS))
        frames[key], samples = zip(*(capture(runner,programs,a) for a in ANGLES))
        require(bind(root)==digest, 'Shader tree changed')
        data[key] = dict(shader_sha256=digest, samples=samples)
    before,after = (entry['samples'] for entry in data.values())
    require(before[1]['hits']==before[1]['rays'] and all(r['misses']==r['rays']
            and r['max_steps']==64 for r in before[::2]), 'Baseline did not reproduce the loss')
    require(all(r['hits']==r['rays'] and r['mean_confidence']>.99 and r['max_steps']<=64
            and r['peak_hit_red']>=4 for r in after), 'Window reflections lost or faded')
    for i in (0,2):
        require(after[i]['mean_linear_red']>10*before[i]['mean_linear_red']
                and abs(after[i]['mean_linear_red']/after[1]['mean_linear_red']-1)<.01,
                'Recovered hits did not restore window radiance')
    require(abs(before[1]['mean_linear_red']-after[1]['mean_linear_red'])<1e-5,
            'Center-angle radiance changed')
    return frames, dict(ok=True, graphics=runner.gl, scope=__doc__, options=OPTIONS,
                        viewport=[N,N], focal_length_px=F, wall_distance=8., camera_roll_deg=45.,
                        sample_band=dict(x_indices=[BAND_X.start,BAND_X.stop-1],
                                         y_indices=[BAND_Y.start,BAND_Y.stop-1],
                                         mapping='i = N/2 + x + y, j = N/2 - x + y, bottom-left origin'),
                        metric='Same 150 by 6 samples for all angles. Hit and confidence are from '
                               'an instrumented draw of traceWaterSceneClassified. Red is the '
                               'unmodified composite1 output. Plate pixels come from final.',
                        shader_sha256=data['after']['shader_sha256'], **data)


def plate(frames, report, path):
    w,h = 1240,656
    bg,ink,muted = (9,25,38),(241,248,252),(163,191,207)
    mint,warm = (99,236,206),(255,190,134)
    labels = []
    def text(x,y,size,value,color=ink):
        labels.append((x,y,size,600,color,value,'Segoe UI'))
    def zh(x,y,size,value,color=muted):
        labels.append((x,y,size,400,color,value,'Microsoft YaHei UI'))
    text(28,14,16,'A U R O R A    /    W A T E R    L A B',mint)
    text(26,40,33,'When diagonal reflections disappear')
    zh(28,89,18,'同一面墙，水面法线仅偏转 0.10°。观察窗灯在水中的倒影。')
    text(813,29,18,'64 STEPS    /    OPENGL    /    SSR',muted)
    zh(813,61,17,'合成测试场景    ·    非游戏截图')
    xs, ys = (164,518,872),(164,371)
    text(28,127,17,'Normal tilt',muted)
    for x,a in zip(xs,ANGLES):
        text(x,121,23,f'{a:+.2f}°' if a else '0.00°')
    for i,key in enumerate(('before','after')):
        y,accent = ys[i],(warm,mint)[i]
        text(28,y+36,26,key.title(),accent)
        zh(29,y+79,18,('旧版','新版')[i],ink)
        for x,s in zip(xs,report[key]['samples']):
            text(x,y+157,17,f"Hits   {s['hits']}/{s['rays']}",accent)
            zh(x+168,y+159,15,f"命中率   {s['hits']/s['rays']:.1%}")
    text(28,579,17,'White ticks mark the sampled band. The 45° camera roll aligns the reflected rays with the pixel grid diagonal.',muted)
    zh(28,610,16,'白色短线标出采样高度。相机旋转 45° 使射线沿像素对角线前进，展示时将画面转回水平。')
    board = typeset(w,h,labels,bg)
    require(all(r[-36:]==bytes(bg)*12 for r in board),'Label exceeds safe area')
    for y,sequence in zip(ys,frames.values()):
        for x,frame in zip(xs,sequence):
            for j,row in enumerate(frame):
                line = b''.join(bytes(p)*2 for p in row)
                for dy in (0,1):
                    board[y+2*j+dy][x*3:x*3+len(line)] = line
            for j in BAND_Y:
                for dy in (0,1):
                    row = board[y+2*(10-j)+dy]
                    for edge in (x-5,x+342):
                        row[edge*3:(edge+3)*3] = bytes(ink)*3
    bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])


def main():
    p = argparse.ArgumentParser(description=__doc__)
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
    with tempfile.TemporaryDirectory(prefix='ray-',dir=out.parent) as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            frames,report = compare(runner,trees)
    plate(frames,report,image)
    report['plate_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    gpu.write_text(out,json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
