"""Native one-pixel reflection footprint on the last row or column of a wall.

Each HDR edge is swept inside a single image, including the four physical
viewport boundaries. The shader under test filters an accepted hit. This
isolates reconstruction from the separate ray hit/visibility decision.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as glsl
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_water_depth import perspective_matrix, inverse_matrix
from validate_water_waves import f32


TILE, GRID = 12, 10
SIDE = TILE*GRID
FRAMES = 64
OFFSETS = (-.375, 0., .375)
EDGES = ('left', 'right', 'bottom', 'top')
VALID = ('sky', 'sky-oblique', 'viewport', 'viewport-oblique')
BLOCKED = ('no-payload', 'bad-clear-color', 'bad-clear-depth', 'opaque-share',
           'semi-transparent', 'depth-mismatch', 'two-empty', 'corner-empty',
           'bad-center', 'depth-step', 'crease', 'bad-tangent', 'bad-inward')
BRIGHT = (8., 2., .5)
DARK = (0., 0., 0.)

QUERY = """
uniform sampler2D queries;
layout(location=0) out vec4 testValue;
void main() {
    vec2 xy = texelFetch(queries,ivec2(gl_FragCoord.xy),0).xy;
    ivec2 size = textureSize(colortex6,0);
    ivec2 p = ivec2(floor(xy));
    float depth = texelFetch(colortex6,p,0).r;
    vec4 h = gbufferProjectionInverse*vec4(xy/vec2(size)*2.-1., depth*2.-1., 1.);
    vec3 nearest = texelFetch(colortex5,p,0).rgb;
    testValue = vec4(waterFilteredReflectionRadiance(p,h.xyz/h.w,nearest),1.);
}
"""


def layout():
    interior = iter((x,y) for y in range(1,GRID-1) for x in range(1,GRID-1))
    for kind in (*VALID,*BLOCKED):
        for edge in EDGES:
            if kind.startswith('viewport'):
                t = 2 if kind=='viewport' else 6
                tile = dict(left=(0,t),right=(GRID-1,t),bottom=(t,0),top=(t,GRID-1))[edge]
            else:
                tile = next(interior)
            horizontal = edge in ('bottom','top')
            sign = -1 if edge in ('left','bottom') else 1
            a,b = tile if horizontal else tile[::-1]
            along = a*TILE+TILE//2
            center = b*TILE+TILE//2
            if kind.startswith('viewport'):
                center = 0 if sign<0 else SIDE-1
            yield kind,edge,horizontal,sign,along,center


def record(kind, along, across, projection):
    # One black-to-bright step, with a green contaminant on the parallel
    # row behind it. A valid boundary must NEVER mix in this second row.
    rgb = DARK if along<0 else BRIGHT
    if across<0:
        rgb = (0.,32.,0.)
    slope = 0.
    if kind.endswith('oblique'):
        slope = (.4*(along+.5)+.22*across)*2./(SIDE*projection[0][0])
    elif kind=='crease':
        slope = abs(along+.5)*2./(SIDE*projection[0][0])
    z = -10./(1.+slope)
    if kind=='depth-step' and along>=0:
        z = -13.
    depth = f32(.5+.5*(projection[2][2]*z+projection[2][3])/(-z))
    empty = ((0.,0.,0.,0.),1.,1.,-1.)
    if across>0:
        if kind=='no-payload':
            return empty[0],1.,depth,-1.
        if kind=='bad-clear-color':
            return (0.,.5,0.,0.),1.,1.,-1.
        if kind=='bad-clear-depth':
            return empty[0],depth,1.,-1.
        if kind=='opaque-share':
            return rgb+(1.,),depth,depth,-1.
        if kind=='semi-transparent':
            return rgb+(.5,),depth,depth,.5
        if kind=='depth-mismatch':
            return rgb+(1.,),depth,depth-.05,.5
        return empty
    if (kind=='two-empty' and across<0) or (kind=='corner-empty' and along not in (-1,0)):
        return empty
    bad = ((kind=='bad-center' and across==0 and along in (-1,0))
           or (kind=='bad-tangent' and along not in (-1,0))
           or (kind=='bad-inward' and across<0))
    return rgb+(1.,),depth,depth,(-1. if bad else .5)


def fixture():
    projection = tuple(tuple(map(f32,row)) for row in perspective_matrix(70.,1.,.05,128.))
    inv = tuple(tuple(map(f32,row)) for row in inverse_matrix(projection))
    uniforms = [('gbufferProjection','m4',matrix_uniform(projection)),
                ('gbufferProjectionInverse','m4',matrix_uniform(inv))]
    sources = [[[(0.,)*4]*SIDE for _ in range(SIDE)] for _ in range(4)]
    queries, labels, expected = [], [], []
    for kind,edge,horizontal,sign,a,b in layout():
        for i in range(-3,3):
            for j in range(-2,3):
                pos = (a+i,b+sign*j)
                x,y = pos if horizontal else pos[::-1]
                if not (0<=x<SIDE and 0<=y<SIDE):
                    require(kind.startswith('viewport') and j>0,'Unexpected clipping')
                    continue
                sample = record(kind,i,j,projection)
                for n,field in enumerate(sample):
                    sources[n][y][x] = field if n==0 else (field,0.,0.,1.)
        for offset in OFFSETS:
            row,truth = [],[]
            for frame in range(FRAMES):
                # Independent unit-width box integral parallel to the edge.
                x = f32(a+.45*math.sin(math.tau*(frame+.3)/32.))
                pos = (x,b+.5+offset*sign)
                xy = pos if horizontal else pos[::-1]
                row.append(xy+(0.,1.))
                truth.append((x-a+.5,float(x>=a)))
            queries.append(row)
            expected.append(truth)
            labels.append((kind,edge,offset))
    textures = [(name,img,fmt) for (name,fmt),img in zip(
        [('colortex5','RGBA16F'),('colortex6','R32F'),('depthtex1','R32F'),('colortex9','R16F')],sources)]
    return textures+[('queries',queries,'RGBA32F')],uniforms,labels,expected


def measure(runner,tree,inputs):
    textures,uniforms,labels,expected = inputs
    digest = bind(tree)
    wrapper = '#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_reflection_filter.glsl')+QUERY
    pair = runner.pair('composite1',wrapper=wrapper)
    image = runner.render('silhouette',pair,FRAMES,len(labels),textures,uniforms)
    cases = []
    rejected = 0
    for label,row,truth in zip(labels,image,expected):
        kind,edge,offset = label
        require(all(p[3]==1. and all(map(math.isfinite,p)) for p in row),'Invalid result')
        nearest = [tuple(v*f for v in BRIGHT) for _,f in truth]
        same = all(p[:3]==q for p,q in zip(row,nearest))
        if kind in BLOCKED:
            require(same,'Rejected control mixed colors: '+str(label))
            rejected += len(row)
            continue
        errors = [tuple(abs(p[k]-BRIGHT[k]*f) for k in range(3)) for p,(f,_) in zip(row,truth)]
        cases.append(dict(source=kind,edge=edge,offset=offset,nearest_exact=same,
                          max_rgb_error=max(max(e) for e in errors),
                          rms_red=math.sqrt(sum(e[0]**2 for e in errors)/len(errors)),
                          peak_red_step=max(abs(v[0]-u[0]) for u,v in zip(row,row[1:]))))
    require(len(cases)==len(OFFSETS)*len(EDGES)*len(VALID),'Incomplete cases')
    require(rejected==len(OFFSETS)*len(EDGES)*len(BLOCKED)*FRAMES,'Incomplete controls')
    require(gpu.shader_digest()==digest,'Shader changed during measurement')
    stats = dict(rms_red=math.sqrt(sum(r['rms_red']**2 for r in cases)/len(cases)),
                 max_rgb_error=max(r['max_rgb_error'] for r in cases),
                 peak_red_step=max(r['peak_red_step'] for r in cases),
                 nearest_cases=sum(r['nearest_exact'] for r in cases))
    print(digest,stats,rejected,flush=True)
    return dict(shader_sha256=digest,summary=stats,eligible_queries=len(cases)*FRAMES,
                exact_rejections=rejected,cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    path = args.report.resolve()
    require(args.cxx and path.parent.is_dir() and not path.exists() and
            all(t.resolve() not in path.parents for t in (args.shaders,args.baseline) if t),
            'Use MinGW and a fresh path outside both shader trees')
    inputs = fixture()
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='silhouette-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            old = measure(runner,args.baseline,inputs) if args.baseline else None
            new = measure(runner,args.shaders,inputs)
    if old:
        require(old['shader_sha256']!=new['shader_sha256'],'Compare different revisions')
        require(all(r['nearest_exact'] and r['peak_red_step']==8. for r in old['cases']),
                'Baseline did not reproduce nearest-sample jumps')
    require(all(r['max_rgb_error']<.0002 and r['peak_red_step']<.71 for r in new['cases']),
            'Silhouette does not match the parallel box integral')
    report = dict(ok=True,scope=__doc__,graphics=runner.gl,shader_sha256=new['shader_sha256'],
                  atlas_size=SIDE,frames_per_series=FRAMES,cross_offsets_px=OFFSETS,
                  reference='Analytic step integral along the complete axis, no cross-axis color',
                  rejection_controls=BLOCKED,before=old,after=new)
    with path.open('x',encoding='utf8') as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
