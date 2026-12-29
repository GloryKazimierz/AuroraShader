"""Compare foam on two horizontal banks with native water capture and resolve.

Windows, MinGW g++, OpenGL 4.3 and a current full checkout. Pass two shaders
directories via --baseline and --shaders, and fresh --plate and --report paths.
Images are from a controlled fixture. They do not show a Minecraft world.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
from statistics import mean, pstdev
import tempfile

import compile_glsl as glsl
import render_water_bench as bench
import render_water_fft_gallery as gallery
from render_water_shore_scale import typeset
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_transport as transport


W, H = 464, 124
LOW, HIGH = 18, 105
PITCH = 57.
TIMES = (17., 19.)
OPTIONS = dict(gallery.OPTIONS, WATER_WAVES=1, WATER_WAVE_SPEED=1, WATER_FOAM=1,
               WATER_SCREEN_REFLECTIONS=0, WATER_REFLECTION_STRENGTH=.5,
               WATER_CELESTIAL_GLINT=0, WATER_IMPACT_RIPPLES=0, WATER_IMPACT_FOAM=0,
               WATER_BODY=1, SKY_STYLE=0)


def bind(path):
    glsl.SHADERS = gpu.SHADERS = gallery.SHADERS = path.resolve(strict=True)
    glsl.expand.cache_clear()
    return gpu.shader_digest()


def shared_sources(options):
    # Capture, FFT and final can be reused across versions only when identical.
    sources = {}
    names = ['gbuffers_water.fsh', 'final.vsh', 'final.fsh']
    if options['WATER_FFT']:
        names.extend(n+'.csh' for n in ('setup','begin','begin1','begin2'))
    for name in names:
        config = gallery.FFT_OPTIONS if name.endswith('csh') else options
        text = glsl.configure(glsl.expand(glsl.SHADERS/name), config)
        sources[name] = hashlib.sha256(text.encode()).hexdigest()
    return sources


def fixture():
    # 4 m eye height and 50 degree vertical FoV. The two banks sit at the
    # height of the interface, with a planar floor 1.8 m below the surface.
    slab = transport.slab_scene(W,H,depth=1.8,pitch=PITCH,sun_cosine=.76,share=.34)
    tex = slab['textures']
    for y in range(H):
        wet = LOW <= y < HIGH
        for x in range(W):
            point = slab['back' if wet else 'front'][y][x]
            u, _, v, _ = bench.mv(slab['model'],point+(1.,))
            # World-fixed square grains and larger stones. There is no baked
            # highlight or painted shoreline in the dry texture or the bed.
            def grain(frequency):
                a,b = math.floor(u*frequency), math.floor(v*frequency)
                return math.sin(a*74.19+b*37.71+math.sin(a*.78+b*.33))
            if wet:
                tone = .84+.09*grain(1.)+.05*grain(4.)+.04*grain(11.)
                albedo = (.105,.245,.19)
            else:
                tone = .81+.055*grain(1.)+.07*grain(5.)+.065*grain(12.)
                albedo = (.54,.36,.17)
            tex['colortex5'][y][x] = tuple(gpu.half(channel*tone) for channel in albedo)+(1.,)
            if not wet:
                tex['colortex6'][y][x] = tex['depthtex1'][y][x] = tex['depthtex0'][y][x]
    slab['spans'] = [abs(slab['front'][y][-1][0]-slab['front'][y][0][0])
                     for y in (LOW,HIGH-1)]
    return slab


# Make the entry vertex a plane with the actual perspective clip W. The pass
# that follows uses the production water fragment and all three attachments.
VERTEX = bench.WATER_VERTEX.replace('void main() {', '''
out vec2 lmcoord, texcoord;
out vec4 glcolor;
out vec3 normalView;
flat out int waterSurface;
void main() {
    texcoord = vec2(0.5);
    lmcoord = vec2(0.5/16.0,15.5/16.0);
    glcolor = vec4(1.0);
    normalView = benchNormal;
    waterSurface = 1;
''').replace('depth,1.0);','depth,1.0) * (-benchEyeHeight/plane);')


def capture(runner, slab, options, t, field, vertex):
    tex = slab['textures']
    uniforms = slab['uniforms']+[('benchEyeHeight','f1',(4.,)),
        ('benchNormal','f3',slab['up']),('viewWidth','f1',(W,)),('viewHeight','f1',(H,)),
        ('blendFunc','i4',(770,771,1,771)),('frameTimeCounter','f1',(t,)),
        ('moonPhase','i1',(0,))]
    base = [('gtexture',[[(.15,.34,.42,.55)]],'RGBA32F'),
            ('lightmap',[[(1.,)*4]],'RGBA32F'),
            ('depthtex2',tex['depthtex1'],'R32F')]
    bound = [(n,tex[n],transport.FORMATS[n]) for n in
             ('colortex5','colortex6','depthtex1','colortex9')]
    optional = [n for n,_,_ in uniforms+base+bound]
    spectral = []
    if field is not None:
        spectral = [('waterFftOutputSampler',field['field'],'RGBA32F')]
    _, fragment = runner.pair('gbuffers_water',options)
    water = runner.render('Spectral plane',(vertex,fragment),W,H,base+bound+spectral,uniforms,
                          optional=optional, storage='RGBA16F',
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')), capture_all=True)
    record, owner = [gallery.read_field(Path(str(runner.last_output)+'.slot'+str(i)),W,H)
                     for i in (1,2)]
    require(all(bench.finite_image(im) for im in (water,record,owner)), 'Bad capture')
    # Apply the fixed geometric mask, then conventional source-alpha blending.
    composed, front = [], []
    for y in range(H):
        if not LOW <= y < HIGH:
            record[y] = [(0.,)*4]*W
            owner[y] = [(0.,)*4]*W
            composed.append(tex['colortex5'][y])
            front.append(tex['depthtex0'][y])
            continue
        row, depths = [], []
        for x, p in enumerate(water[y]):
            z = record[y][x][3]
            require(0 <= z < 1 and abs(z-tex['depthtex0'][y][x][0]) < .000002 and
                    abs(owner[y][x][0]*255.-1.)<.001, 'Capture or perspective failed')
            floor = tex['colortex5'][y][x]
            row.append(tuple(gpu.half(p[i]*p[3]+floor[i]*(1.-p[3])) for i in range(3))+(1.,))
            depths.append((z,0.,0.,1.))
        composed.append(row)
        front.append(depths)
    inputs = bound+[('colortex0',composed,'RGBA16F'),('colortex7',record,'RGBA32F'),
                    ('colortex8',owner,'RGBA8'),('depthtex0',front,'R32F')]
    if field is not None:
        inputs += [('waterFftMomentSampler',field['moments'],'RGBA32F'),
                   ('waterFftDisplacementSampler',field['displacement'],'RG32F'),
                   ('waterFftPreviousDisplacementSampler',field['previous'],'RG32F')]
    return inputs,uniforms


def resolve(runner, data, options, enabled):
    inputs, uniforms = data
    pair = runner.pair('composite1',dict(options,WATER_FOAM=enabled))
    optional = [key for key,_,_ in inputs+uniforms]
    if enabled and options['WATER_FFT']:
        for key in ('waterFftDisplacementSampler','waterFftMomentSampler'):
            optional.remove(key)
    image = runner.render('Bank foam',pair,W,H,inputs,uniforms,optional=optional)
    require(bench.finite_image(image) and all(p[3]==1. for row in image for p in row),
            'Composite color or alpha invalid')
    return image

def compare(runner,cxx,trees,options):
    hashes = {name:bind(tree) for name,tree in trees.items()}
    require(hashes['before'] != hashes['after'], 'Use two distinct revisions')
    common = shared_sources(options)
    bind(trees['before'])
    require(shared_sources(options)==common,'Capture, display or compute differs across versions')
    slab = fixture()
    vertex = runner.scratch/'shore-plane.vert'
    gpu.write_text(vertex,VERTEX)
    driver = None
    if options['WATER_FFT']:
        fields,times,driver = gallery.native_frames(runner,cxx,[v for t in TIMES for v in (t-1./60.,t)])
        frames = list(zip(times[1::2],fields[1::2]))
    else:
        frames = [(t,None) for t in TIMES]
    all_inputs = [capture(runner,slab,options,t,field,vertex) for t,field in frames]
    print('Captured both planes',slab['spans'],flush=True)
    groups = {}
    for name,tree in trees.items():
        require(bind(tree)==hashes[name],'Shader tree modified')
        groups[name] = []
        for data in all_inputs:
            off,on = [resolve(runner,data,options,k) for k in (0,1)]
            require(off[:LOW]==on[:LOW] and off[HIGH:]==on[HIGH:], 'Changed land')
            groups[name].append((off,on))
        require(gpu.shader_digest()==hashes[name],'Changed during render')
        print('Resolved',name,flush=True)
    for a,b in zip(groups['before'],groups['after']):
        require(a[0]==b[0], 'Foam-off controls differ across versions')
    # Final is pixel-local in this fixture with bloom and temporal options off.
    # One atlas places all four panels under the same display transform.
    linear = [row for group in groups.values() for off,on in group for row in on]
    final = runner.render('Display atlas',runner.pair('final',options),W,H*4,
                          [('colortex0',linear,'RGBA32F')])
    require(bench.finite_image(final) and gpu.shader_digest()==hashes['after'],'Invalid final')
    scenes = {name:[bench.display_rows(final[(i*2+j)*H:(i*2+j+1)*H]) for j in range(2)]
              for i,name in enumerate(trees)}
    details = dict(shader_sha256=hashes, shared_sources=common, width=W, height=H,
                   near_far_spans_m=slab['spans'], pitch=PITCH, eye_m=4., seconds=TIMES,
                   prior_dt_s=1./60. if driver else None, options=options, graphics=runner.gl,
                   compute=driver['gl'] if driver else None, alpha_invariant=True,
                   identical_disabled_output=True, unchanged_land=True,
                   scope='Native plane fragment, fixed mask and CPU source-alpha composition, '
                         'composite1 and final. Synthetic bed and two horizontal banks. '
                         'No Minecraft world or Iris scheduling.')
    return groups, scenes, details

def measure(raw, scenes):
    # Paired outputs remove common water lighting. The normalized Rec.709
    # weights convert linear RGB differences to a luminance contribution.
    def difference(off,on):
        return [[abs(sum((q[k]-p[k])*factor for k,factor in enumerate((.2126,.7152,.0722))))
                 for p,q in zip(a,b)] for a,b in zip(off,on)]
    def edge(d):
        return [v for y in (LOW,HIGH-1) for v in d[y][8:W-8]]
    deltas = {name:[difference(off,on) for off,on in group] for name,group in raw.items()}
    stats = {}
    for name,frames in deltas.items():
        a,b = [edge(d) for d in frames]
        require(max(a) > .015 and max(b) > .015, 'No visible foam')
        stats[name] = dict(
            edge_mean=[mean(v) for v in (a,b)],
            edge_sigma=[pstdev(v) for v in (a,b)],
            edge_below_005_fraction=[mean(x<.05 for x in v) for v in (a,b)],
            edge_mean_absolute_time_difference=mean(abs(x-y) for x,y in zip(a,b)),
            near_edge_mean=[mean(d[LOW][8:W-8]) for d in frames],
            far_edge_mean=[mean(d[HIGH-1][8:W-8]) for d in frames])
    changed,center = [], []
    for j in range(2):
        a,b = [scenes[k][j] for k in ('before','after')]
        require(a[:H-HIGH]==b[:H-HIGH] and a[H-LOW:]==b[H-LOW:],
                'Final changed on the bank')
        changed.append(sum(p!=q for row,other in zip(a,b) for p,q in zip(row,other)))
        center.append(sum(p!=q for row,other in zip(a[H//2-8:H//2+8],b[H//2-8:H//2+8])
                          for p,q in zip(row,other)))
    require(min(changed)>W and not any(center), 'Expected localized shoreline changes')
    stats.update(display_pixels_changed=changed,center_pixels_changed=center,
                 metric='Absolute change of linear luminance with foam enabled versus disabled, '
                        'first water row on both banks, 8-pixel crop at the two ends.',
                 edge_samples_per_frame=2*(W-16))
    return deltas,stats


def plate(path,scenes,deltas,report):
    width,height = 2136,1000
    bg,ink,sub = (9,25,38),(240,247,251),(157,188,205)
    sea,gold,rule = (104,230,203),(255,184,118),(44,73,91)
    left,step,top,gap = 222,958,192,362
    labels = []
    def add(x,y,size,text,color=ink,bold=550,font='Segoe UI'):
        labels.append((x,y,size,bold,color,text,font))
    def zh(x,y,size,text,color=sub):
        add(x,y,size,text,color,400,'Microsoft YaHei UI')
    waves = 'FFT' if report['options']['WATER_FFT'] else 'ANALYTIC'
    add(35,21,21,'A U R O R A   /   W A T E R    L A B',sea,700)
    add(32,44,48,'Foam along two banks',ink,700)
    zh(37,107,24,'双岸泡沫   ·   固定视角，观察岸边泡沫的疏密变化')
    add(1100,25,22,waves+' WAVES   /   NATIVE OPENGL   /   SYNTHETIC SCENE',sub,630)
    near,far = report['near_far_spans_m']
    add(1100,60,30,f'{PITCH:.0f}° down    /    Near bank {near:.1f} m    /    Far bank {far:.1f} m',ink,620)
    zh(1100,104,22,'斜俯视合成场景   ·   同一机位、光照和色调映射   ·   非游戏截图')
    for col,seconds in enumerate(report['seconds']):
        x = left+step*col
        add(x,150,28,f'{seconds:.2f} s',ink,650,'Consolas')
        zh(x+134,152,21,('第一帧','两秒后')[col])
        add(x+705,154,19,('FRAME A','FRAME B    /   + 2.00 s')[col],sub,650)
    for i,name in enumerate(('before','after')):
        color = (gold,sea)[i]
        y = top+gap*i
        add(32,y+10,36,('Before','After')[i],color,700)
        zh(35,y+59,24,('原版','新版')[i],color)
        add(35,y+134,18,'Mean edge signal',sub,550)
        zh(35,y+160,17,'岸边平均亮度差')
        value = mean(report['measurements'][name]['edge_mean'])
        add(34,y+194,31,f'{value:.4f}',ink,650,'Consolas')
        add(35,y+261,20,'Near bank',ink)
        zh(35,y+286,17,'近岸泡沫差值')
    add(35,915,22,'2× crop. Near-bank strips stretch 2× vertically and show the foam luminance difference at 1.6× gain.',ink)
    zh(35,953,20,'彩色面板使用真实着色输出。灰度条显示近岸前十五排水像素的泡沫亮度差，数值取两岸首排、两个时刻的平均值。')
    add(1722,914,21,'LOCAL FOAM     /     HISTORY OFF',sea,650)
    zh(1722,951,20,'局部泡沫   ·   关闭历史累积')
    board = typeset(width,height,labels,bg)
    for y in (141,529,897):
        board[y][32*3:(width-30)*3] = bytes(rule)*(width-62)
    for i,name in enumerate(('before','after')):
        for j,image in enumerate(scenes[name]):
            x,y = left+j*step,top+i*gap
            def put(row,pixels,count):
                data = b''.join(bytes(p)*2 for p in pixels)
                for k in range(count):
                    board[row+k][3*x:3*x+len(data)] = data
            for row,pixels in enumerate(image):
                put(y+2*row,pixels,2)
            for row in range(15):
                strip = deltas[name][j][LOW+14-row]
                put(y+258+4*row,((round(min(1.,1.6*v)*255),)*3 for v in strip),4)
    bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=glsl.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    p.add_argument('--analytic',action='store_true',help='Use the six analytic wave modes instead of FFT')
    args = p.parse_args()
    require(args.cxx, 'Pass a MinGW g++ compiler')
    trees = dict(before=args.baseline.resolve(),after=args.shaders.resolve())
    path,image = args.report.resolve(),args.plate.resolve()
    require(path != image and all(not f.exists() and f.parent.is_dir() and
            not any(tree in f.parents for tree in trees.values()) for f in (path,image)),
            'Choose fresh output paths outside both shaders directories')
    options = dict(OPTIONS,WATER_FFT=0 if args.analytic else 1)
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='bank-') as folder:
        raw,scenes,report = compare(gpu.Runner(Path(folder),args.cxx),args.cxx,trees,options)
    deltas,stats = measure(raw,scenes)
    report.update(ok=True,measurements=stats)
    plate(image,scenes,deltas,report)
    report['plate_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    gpu.write_text(path,json.dumps(report,indent=2,allow_nan=False)+'\n')
    print('PASS',stats['before']['edge_mean'],stats['after']['edge_mean'])


if __name__ == '__main__':
    main()
