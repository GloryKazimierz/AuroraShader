"""Grazing water tops as evidence for a reflection, never as its origin.

Production gbuffers_water fragment + composite1. Horizontal, single-layer
synthetic pool with a fixed native blend. No Iris mesh or gameplay claim.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_internal_edge import K, SETTINGS, floor_reference
from validate_gpu_water_transport import render_resolve
from validate_gpu_water_underwater import finite_pool_scene


OPTIONS = dict(SETTINGS, WATER_WAVES=0, WATER_FLOW=0, WATER_INTERACTIONS=0,
               WATER_FFT=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
DEPTH = .05350*K


def tag(scene,x,y):
    return tuple(round(255.*v) for v in scene['textures']['colortex8'][y][x])


def check_capture(scene,old,new,frames):
    changed = grazing = regular = 0
    interval = [1.,0.]
    for y,row in enumerate(scene['front']):
        for x,p in enumerate(row):
            prev,now = tag(old,x,y),tag(new,x,y)
            a,b = (image[y][x] for image in frames)
            native = scene['textures']['colortex0'][y][x]
            require(a[3]==b[3]==native[3] and all(map(math.isfinite,a+b)),'Alpha or invalid radiance')
            cosine = sum(i*j for i,j in zip(scene['up'],scene['rays'][y][x]))
            if p is not None and 1e-5<cosine<=.03:
                require(prev==(255,0,0,0) and now==(1,0,0,4),'Unexpected evidence tag')
                require(b==a==native,'Coverage-only sample became an interface')
                grazing += 1
                interval[0] = min(interval[0],cosine)
                interval[1] = max(interval[1],cosine)
            else:
                require(prev==now and old['textures']['colortex7'][y][x]==new['textures']['colortex7'][y][x],
                        'Changed ordinary capture')
                if p is not None:
                    regular += 1
                    require(now==(1,0,255,1),'Lost a real top')
            if a!=b:
                require(a==native and prev==now==(1,0,255,1) and 1.333**2*(1.-cosine*cosine)>1.,
                        'Changed prior light or unsupported path')
                changed += 1
    return dict(regular=regular,grazing=grazing,recovered=changed,
                grazing_cosines=interval if grazing else None)


def guard_tests(runner,s,data,expected):
    # A one-pixel interruption on the last row must block the central ray.
    # Feed actual fragment inputs for geometric defects, then exercise corrupt
    # and overlapping records directly at the boundary between the two passes.
    native = s['textures']['colortex0'][30][48]
    require(tag(data,48,20)==(1,0,0,4) and native!=expected,'Inactive guard probe')
    guards = []
    for kind in ('up','bottom','side','glass','gap'):
        other = capture(runner,s,OPTIONS,masks={(48,20):kind})
        value = render_resolve(runner,other,OPTIONS)[30][48]
        require(value==(expected if kind=='up' else native),'Capture guard '+kind)
        guards.append(kind)
    for kind,key,x,y,replacement in (
            ('two layers','colortex8',48,20,(2/255,0.,0.,4/255)),
            ('fall','colortex8',48,20,(1/255,0.,0.,2/255)),
            ('impact','colortex8',48,20,(1/255,0.,0.,3/255)),
            ('lit','colortex8',48,20,(1/255,0.,1/255,4/255)),
            ('wrong angle','colortex8',48,24,(1/255,0.,0.,4/255)),
            ('late depth','depthtex0',48,20,(.5,0.,0.,1.)),
            ('bad normal','colortex7',48,20,(1.,0.,0.,data['textures']['colortex7'][20][48][3])),
            ('hidden floor','colortex8',48,7,(1.,0.,0.,0.))):
        row = data['textures'][key][y]
        keep,row[x] = row[x],replacement
        value = render_resolve(runner,data,OPTIONS)[30][48]
        row[x] = keep
        require(value==native,'Unsafe footprint: '+kind)
        guards.append(kind)
    for key in ('WATER_SCREEN_REFLECTIONS','WATER_UNDERWATER','WATER_REFLECTION_STRENGTH'):
        value = render_resolve(runner,data,dict(OPTIONS,**{key:0}))[30][48]
        require(value==native,'Disabled path '+key)
        guards.append(key)
    return guards


def compare(runner,old,tree):
    paths = (old,tree)
    hashes = [bind(p) for p in paths]
    require(hashes[0]!=hashes[1],'Two shader trees required')
    cases = []
    errors = []
    for w,pitch,depth in ((96,-20.,DEPTH),(192,-19.5,.017),(192,-20.,.017),
                          (96,-5.,.04),(96,-90.,1.)):
        scene = finite_pool_scene(w,2*w//3,pitch=pitch,eye_height=-depth)
        captures,frames = [],[]
        for p,digest in zip(paths,hashes):
            require(bind(p)==digest,'Shader change during comparison')
            captures.append(capture(runner,scene,OPTIONS))
            frames.append(render_resolve(runner,captures[-1],OPTIONS))
        case = check_capture(scene,*captures,frames)
        case.update(pitch=pitch,immersion_m=depth,width=w)
        print(case,flush=True)
        cases.append(case)
        if depth==DEPTH:
            require(case['recovered']==782 and case['grazing']==166,'Unexpected restored extent')
            probe = [frame[30][48] for frame in frames]
            for x in range(36,60):
                reference = floor_reference(x,.05350,scene['textures']['colortex0'][30][x])
                errors.append(max(abs(a-b) for a,b in zip(reference,frames[1][30][x])))
            require(max(errors)<.00002,'Independent floor transport mismatch')
            control = scene,captures[1],probe[1]
            # The reference must also reject the new-only tag in timing runs
            # that deliberately share a single set of input textures.
            bind(old)
            require(render_resolve(runner,captures[1],OPTIONS)==frames[0],'Changed timing baseline')
            bind(tree)
        else:
            require((case['recovered']>0)==(pitch in (-5.,-19.5)),'Horizon or normal-incidence control')
    guards = guard_tests(runner,*control)
    return dict(scope=__doc__,ok=True,baseline_sha256=hashes[0],shader_sha256=hashes[1],
                graphics=runner.gl,settings=OPTIONS,cases=cases,guards=guards,probe=[48,30],
                before=probe[0],after=probe[1],floor_samples=len(errors),max_error=max(errors))


def plate(runner,old,tree,path):
    """A luminous striped test bed, mirrored across a level surface."""
    import render_water_bench as bench
    from render_water_shore_scale import typeset
    from hashlib import sha256

    scene = finite_pool_scene(96,64,pitch=-5.,eye_height=-.04)
    fields = scene['textures']
    for y,row in enumerate(scene['classes']):
        for x,kind in enumerate(row):
            if kind!='floor':
                continue
            # Three warm lanes against blue tiles. Keep directly visible
            # floor and reflected W1 inputs identical, independent of tree.
            across = abs(x-47.5)
            t = math.sin(y*.8+across*.2)
            rgb = (1.4,.64,.18) if abs(across-17)<2 or across<2 else (.035,.29,.38)
            if (x%8==0 or y%5==0) and across>2:
                rgb = (.012,.045,.092)
            rgba = tuple(gpu.half(c*(1.45+.4*t)) for c in rgb)
            fields['colortex5'][y][x] = rgba+(1.,)
            fields['colortex0'][y][x] = rgba+fields['colortex0'][y][x][3:]
    ink,muted,mint = (233,248,252),(166,198,213),(98,235,212)
    en,zh = 'Segoe UI','Microsoft YaHei UI'
    labels = [(24,16,16,600,mint,'A U R O R A    /    W A T E R    L A B',en),
              (24,44,24,600,ink,'Before',en),(113,49,17,400,muted,'修复前',zh),
              (528,44,24,600,ink,'After',en),(604,49,17,400,muted,'修复后',zh),
              (24,363,18,600,ink,'Reflected lanes above the waterline, direct view of the floor below',en),
              (24,391,16,400,muted,'上方是水面里的倒影，下方是直接看到的水底。两侧的地砖、相机位置和曝光相同。',zh),
              (24,429,14,400,mint,'GPU TEST    /    4 cm underwater    /    5 degrees up    /    6x crop',en),
              (769,427,15,400,muted,'合成测试场景，非游戏截图',zh)]
    canvas = typeset(1032,466,labels,(9,24,37))
    frames = []
    for i,root in enumerate((old,tree)):
        bind(root)
        data = capture(runner,scene,OPTIONS)
        hdr = render_resolve(runner,data,OPTIONS)
        raw = runner.render('Pool display',runner.pair('final'),96,64,[('colortex0',hdr,'RGBA32F')])
        require(bench.finite_image(raw) and bench.finite_image(hdr),'Invalid pool image')
        frame = bench.display_rows([row[8:88] for row in raw[12:56]])
        frames.append(frame)
        left = 3*(24+504*i)
        for y,row in enumerate(frame):
            stripe = bytes(v for p in row for _ in range(6) for v in p)
            for j in range(6):
                canvas[84+6*y+j][left:left+len(stripe)] = stripe
    require(frames[0][26:]==frames[1][26:] and frames[0]!=frames[1],'Unrelated plate change')
    bench.png(path,[[tuple(row[x:x+3]) for x in range(0,len(row),3)] for row in canvas])
    return sha256(path.read_bytes()).hexdigest()


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--plate',type=Path)
    args = parser.parse_args()
    tree = gpu.SHADERS
    require(not args.report.exists() and tree not in args.report.resolve().parents,
            'Choose a fresh output outside the pack')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-horizon-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            report = compare(runner,args.baseline,tree)
            if args.plate:
                require(not args.plate.exists() and tree not in args.plate.resolve().parents
                        and args.plate.resolve()!=args.report.resolve(),'Choose a fresh plate path')
                report['plate_sha256'] = plate(runner,args.baseline,tree,args.plate)
    require(report['shader_sha256']==gpu.shader_digest(),'Shader change during test')
    with args.report.open('x',encoding='utf8',newline='\n') as output:
        output.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
