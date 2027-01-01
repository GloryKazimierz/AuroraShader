"""Read back the real final pass against a Git reference on synthetic HDR edges.

The target is linear pixel coverage passed through the reference final, scored
in display RGB. The harness samples nearest with clamp-to-edge. Optional query
timings cover one synthetic final draw only. No Iris, Minecraft or FPS test.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_foreground as foreground
from validate_iris_water_patch import archived_tree


REFERENCE = '390ac16246ed9569a96b555ba6e064a8fe93f8bf'
ANGLES = (7.5,15,22.5,30,45,60,67.5,75,82.5,105,135,165)
PHASES = (-.375,-.125,.125,.375)
SIDE = 32
DARK = (.03125,.046875,.0625)
LIGHT = (.875,.75,.5625)


def image(w,h,fn):
    return [[fn(x,y) for x in range(w)] for y in range(h)]


def pixel(rgb,x,y):
    return (*rgb,((3*x+5*y)%9)/8.)


def mix(low,high,t):
    return tuple(a+(b-a)*t for a,b in zip(low,high))


def coverage(distance,a,b):
    # Projection of a unit square is a sum of two uniform variables.
    m,n = sorted((abs(a),abs(b)),reverse=True)
    t = distance+(m+n)*.5
    if t<=0. or t>=m+n:
        return float(t>0.)
    if t<n:
        return t*t/(2*m*n)
    if t<=m:
        return (t-n*.5)/m
    return 1.-(m+n-t)**2/(2*m*n)


def stairs():
    source,ideal,groups = [],[],{str(angle):[] for angle in ANGLES}
    for y in range(SIDE*len(PHASES)):
        source.append([])
        ideal.append([])
        for x in range(SIDE*len(ANGLES)):
            angle = ANGLES[x//SIDE]
            a,b = math.cos(math.radians(angle)),math.sin(math.radians(angle))
            u,v = x%SIDE,y%SIDE
            d = a*(u+.5-SIDE/2)+b*(v+.5-SIDE/2)+PHASES[y//SIDE]
            source[-1].append(pixel(LIGHT if d>0. else DARK,x,y))
            ideal[-1].append(pixel(mix(DARK,LIGHT,coverage(d,a,b)),x,y))
            # Include flat neighbors (penalize blur), exclude adjacent tiles.
            if min(u,v,SIDE-1-u,SIDE-1-v)>=5 and abs(d)<3.:
                groups[str(angle)].append((x,y))
    return source,ideal,groups


def hand_edge(runner,trees):
    # A real lit hand fragment on a synthetic rotated first-person silhouette.
    vertex = runner.scratch/'hand.vert'
    gpu.write_text(vertex,foreground.GEOMETRY_VERTEX)
    colors = []
    for tree in trees:
        bind(tree)
        colors.append(foreground.hand(runner,vertex,foreground.OPTICS,True)[0][0])
    require(colors[0]==colors[1],'Hand fragment changed')
    hand = colors[0]
    def inside(x,y):
        return abs(.8*(x-40)+.6*(y-16))<=7 and .8*(y-16)-.6*(x-40)<=11
    def sample(x,y):
        return hand if inside(x+.5,y+.5) else (*DARK,1.)
    def reference(x,y):
        count = sum(inside(x+(i+.5)/16,y+(j+.5)/16) for i in range(16) for j in range(16))
        return (*mix(DARK,hand,count/256),sample(x,y)[3])
    return image(64,40,sample),image(64,40,reference),{'hand':[(x,y) for y in range(40) for x in range(64)]}


def programs(runner,trees,**options):
    bind(trees[0])
    pairs = {'reference':runner.pair('final',options)}
    bind(trees[1])
    for mode in (0,1,2):
        pairs[str(mode)] = runner.pair('final',dict(options,SCENE_AA=mode))
    pairs['default'] = runner.pair('final',options)
    return pairs


def draw(runner,pair,source,viewport=None):
    w,h = viewport or (len(source[0]),len(source))
    result = runner.render('HDR final',pair,w,h,[('colortex0',source,'RGBA16F')])
    require(all(math.isfinite(c) and 0<=c<=1 for row in result for p in row for c in p),'Invalid display RGBA')
    return result


def read(runner,pairs,source,viewport=None):
    outputs = {k:draw(runner,v,source,viewport) for k,v in pairs.items()}
    require(outputs['reference']==outputs['0'],'AA off changed final')
    require(outputs['default']==outputs['1'],'Expected AA 1 by default')
    for key in ('reference','1','2'):
        alpha = [[p[3] for p in row] for row in outputs[key]]
        target = outputs['reference'] if viewport else source
        require(alpha==[[p[3] for p in row] for row in target],key+' alpha changed')
    return {k:outputs[k] for k in ('reference','1','2')}


def quality(runner,pairs,source,ideal,groups):
    outputs = read(runner,pairs,source)
    target = draw(runner,pairs['reference'],ideal)
    def scores(points):
        def mse(output):
            return sum(math.dist(output[y][x][:3],target[y][x][:3])**2
                       for x,y in points)/(3*len(points))
        return {k:math.sqrt(mse(v)) for k,v in outputs.items()}
    all_points = [point for group in groups.values() for point in group]
    by_group = {k:scores(group) for k,group in groups.items()}
    rmse = scores(all_points)
    print('Coverage RGB RMSE',rmse,flush=True)
    require(all(row[k]<row['reference'] for k in ('1','2') for row in by_group.values()),
            'No AA improvement on one or more edge groups')
    if len(groups)>1:
        require(rmse['2']<rmse['1'],'High quality did not improve aggregate coverage')
    return dict(samples=len(all_points),rmse=rmse,rmse_by_group=by_group,
                reduction_percent={k:100*(1.-rmse[k]/rmse['reference']) for k in ('1','2')})


def peak_sweep(runner,pairs):
    # One independent 7x7 tile per half-float value from 1 to 1.375.
    # An L of three bright samples surrounds the dark center of each tile.
    count = 385
    def sample(x,y):
        hot = (x%7,y) in ((4,3),(3,4),(4,4))
        value = 1.+(x//7)/1024. if hot else 1./256.
        return pixel((value,)*3,x,y)
    outputs = read(runner,pairs,image(7*count,7,sample))
    result = {}
    for key,frame in outputs.items():
        row = [frame[3][7*i+3][0] for i in range(count)]
        steps = [abs(b-a) for a,b in zip(row,row[1:])]
        result[key] = dict(start=row[0],next=row[1],end=row[-1],max_step=max(steps),
                           peak_before_max_step=1.+steps.index(max(steps))/1024.)
    return result


def peak_transition(runner,pairs):
    result = peak_sweep(runner,pairs)
    dark = result['reference']['start']
    for key in ('1','2'):
        s = result[key]
        require(s['max_step']<.01,key+' abrupt change near display white')
        require(s['start']>dark+.1 and abs(s['end']-dark)<1e-5,key+' inactive HDR protection')
    return result


def controls(runner,pairs):
    w,h = 37,23
    star = (32.,8.,.25)
    fixtures = {
        'flat':image(w,h,lambda x,y:pixel(LIGHT,x,y)),
        'ramp':image(w,h,lambda x,y:pixel(mix(DARK,LIGHT,x/(w-1)),x,y)),
        'stars':image(w,h,lambda x,y:pixel(star if (x,y) in ((5,3),(14,9),(25,20)) else DARK,x,y)),
        'spark':image(w,h,lambda x,y:pixel(star if abs(x-11)+abs(y-9)<=1 else DARK,x,y)),
        'horizontal':image(w,h,lambda x,y:pixel(LIGHT if y in (4,8) or y>=16 else DARK,x,y)),
        'vertical':image(w,h,lambda x,y:pixel(DARK if x in (7,14) or x>=21 else LIGHT,x,y)),
        'single':image(1,1,lambda x,y:pixel(star,x,y)),
        'thin-x':image(2,h,lambda x,y:pixel(star if (x+y)%3 else DARK,x,y)),
        'thin-y':image(w,2,lambda x,y:pixel(star if (x+y)%3 else DARK,x,y))}
    for label,source in fixtures.items():
        outputs = read(runner,pairs,source)
        require(outputs['1']==outputs['2']==outputs['reference'],label+' should remain unchanged')

    # Contrast on all four borders checks clamping and outer-ring pass-through.
    def border(x,y):
        if x in (0,w-1) or y in (0,h-1):
            return pixel(star if (x+2*y)%3 else DARK,x,y)
        return pixel(LIGHT if 2*x>3*y else DARK,x,y)
    pattern = image(w,h,border)
    native = read(runner,pairs,pattern)
    for k in ('1','2'):
        require(native[k]!=native['reference'],'Inactive AA on viewport probe')
        require(all(native[k][y][x]==native['reference'][y][x] for y in range(h) for x in range(w)
                    if x in (0,w-1) or y in (0,h-1)),k+' modified boundary')

    # Odd sizes avoid exact ties on source texel boundaries with GL_NEAREST.
    viewports = [(21,13),(67,45)]
    for u,v in viewports:
        scaled = read(runner,pairs,pattern,(u,v))
        for k,rows in scaled.items():
            expected = image(u,v,lambda x,y:native[k][(2*y+1)*h//(2*v)][(2*x+1)*w//(2*u)])
            require(rows==expected,k+' used output instead of input coordinates')
    return dict(unchanged=list(fixtures),border_source=[w,h],exact_nearest_viewports=viewports)


def bypasses(runner,trees):
    w,h = 23,17
    def split(a,b):
        return image(w,h,lambda x,y:a if 2*x<3*y else b)
    scene = split((*DARK,.25),(*LIGHT,.75))
    zero = (0.,0.,0.,0.)
    depth = [[(.25,0.,0.,0.)]*w]*h
    textures = [
        ('colortex0',scene,'RGBA16F'),
        ('colortex1',split((.5,1.,.5,1.),(1.,.5,.5,1.)),'RGBA32F'),
        ('colortex2',scene,'RGBA32F'),
        ('colortex7',split((0.,1.,0.,.25),zero),'RGBA32F'),
        ('depthtex0',depth,'R32F'),('depthtex1',depth,'R32F'),
        ('depthtex2',[[(*LIGHT,1.)]*w]*h,'R32F'),('shadowtex1',split(zero,(*LIGHT,1.)),'R32F')]
    matrices = ('shadowProjection','shadowModelView','gbufferProjectionInverse','gbufferModelViewInverse')
    uniforms = [('shadowLightPosition','f3',(0.,1.,0.))]
    uniforms += [(k,'m4',foreground.matrix_uniform(foreground.IDENTITY4)) for k in matrices]
    optional = {k for k,*_ in textures+uniforms}
    variants = {f'debug-{i}':dict(DEBUG_VIEW=i,SHADOW_BIAS_MODE=1) for i in range(1,10)}
    variants.update(legacy=dict(SCENE_COLOR_MODE=0,EXPOSURE=.5,SATURATION=1.25),
                    diagnostic=dict(WATER_DIAGNOSTIC=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True),
                    unavailable=dict(WATER_DIAGNOSTIC=1))
    for label,options in variants.items():
        pairs = programs(runner,trees,**options)
        outputs = [runner.render(label,pairs[k],w,h,textures,uniforms,optional=optional)
                   for k in ('reference','1','2')]
        require(outputs[0]==outputs[1]==outputs[2],label+' changed with AA')
        colors = {p for row in outputs[0] for p in row}
        if label=='unavailable':
            require(colors=={(1.,.25,0.,1.)},'Diagnostic guard failed')
        else:
            require(len(colors)>1,label+' fixture was constant')
    return list(variants)


def timing(runner,trees,source):
    # Tile the same workload. Report raw samples and both alternating orders.
    scene = [row*2 for row in source]*3
    pairs = programs(runner,trees)
    runner.draws = []
    draws = {}
    for key in ('reference','1','2'):
        draw(runner,pairs[key],scene)
        draws[key] = (*runner.draws[-1],pairs[key])
    result = dict(viewport=[len(scene[0]),len(scene)],target='RGBA32F',
                  scope='GL_TIME_ELAPSED, synthetic final only, excludes upload and readback')
    for key in ('1','2'):
        result[key] = measure(runner,dict(baseline=draws['reference'],candidate=draws[key]),'aa'+key)
        print('AA',key,result[key]['summary'],flush=True)
    return result


def main(sequence=Sequence,timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=REFERENCE)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--timing',action='store_true')
    args = parser.parse_args()
    out = args.report.resolve()
    current = gpu.SHADERS
    require(not out.exists() and current not in out.parents and args.shaders.resolve() not in out.parents,
            'Choose a new report outside shaders')
    try:
        with TemporaryDirectory(dir=out.parent,prefix='aa-') as tmp:
            work = Path(tmp)
            revision,folder = archived_tree(work,args.reference)
            trees = (folder/'shaders',args.shaders)
            before,after = map(bind,trees)
            require(before!=after,'Expected distinct shader trees')
            chart = stairs()
            with sequence(work,args.cxx) as runner:
                pairs = programs(runner,trees)
                result = dict(ok=True,scope=__doc__,previous_sha256=before,shader_sha256=after,
                              reference_commit=revision,phases_px=PHASES,normal_angles_deg=ANGLES,
                              stairs=quality(runner,pairs,*chart),
                              hand=quality(runner,pairs,*hand_edge(runner,trees)),gl=runner.gl,
                              peak_transition=peak_transition(runner,pairs),
                              controls=controls(runner,pairs),bypass_exact=bypasses(runner,trees),
                              alpha_exact=True,off_exact=True,default_equals_one=True)
            if args.timing:
                scratch = work/'timer'
                scratch.mkdir()
                clock = timer(scratch,args.cxx)
                result['timing'] = timing(clock,trees,chart[0])
                require(clock.gl==result['gl'],'Timer GPU changed')
            require([before,after]==list(map(bind,trees)),'Shader inputs changed during run')
    finally:
        bind(current)
    gpu.write_text(out,json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
