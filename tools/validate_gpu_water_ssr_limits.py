"""Native edge cases for the production water trace and reconstruction helpers.

Exercise a skipped subpixel start in front of the last occluder and a
single-sided stencil with a nearly end-on tangent. Inputs are synthetic.
Optionally contrast --baseline (old) and --candidate (first attempt)
against --shaders (current). No Minecraft or Iris render is involved.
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

SIZE = 256
TINY = 1./16384.   # Half of the viewport-scaled minimum span at 256 px.
NORMAL = 1./1024.
AXES = ((1,0),(-1,0),(0,1),(0,-1))
OPTIONS = dict(WATER_OPTICS=1, WATER_SCREEN_REFLECTIONS=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
BRIGHT = (8.,2.,.5,1.)
EMPTY = (0.,)*4
CLEAR = (1.,0.,0.,1.)
TRACE = """
uniform sampler2D queries;
layout(location=0) out vec4 value;
void main() {
    vec4 query = texelFetch(queries,ivec2(gl_FragCoord.xy),0);
    vec3 d = normalize(vec3(query.zw,0.));
    vec3 origin = vec3((query.xy/128.-1.)*4.,-4.)-d*.05;
    ivec2 pixel;
    vec3 point,rgb,q;
    int steps,outcome;
    float t,confidence,k;
    bool hit = traceWaterSceneClassified(origin,d,pixel,point,rgb,t,confidence,steps,outcome);
    vec2 start;
    bool valid = waterTraceProject(origin+d*.05,textureSize(colortex6,0),start,q,k);
    float coordinate = query.w==0. || query.z==0. ? dot(start,d.xy) : start.x;
    value = vec4(float(outcome),float(steps),confidence,valid && (hit == (outcome==1)) ? coordinate : 0.);
}
"""
FILTER = """
uniform sampler2D queries;
layout(location=0) out vec4 value;
void main() {
    vec2 xy = texelFetch(queries,ivec2(gl_FragCoord.xy),0).xy;
    ivec2 p = ivec2(floor(xy));
    float depth = texelFetch(colortex6,p,0).r;
    vec2 ndc = 2.*xy/vec2(textureSize(colortex6,0))-1.;
    vec4 h = gbufferProjectionInverse*vec4(ndc,2.*depth-1.,1.);
    value = vec4(waterFilteredReflectionRadiance(p,h.xyz/h.w,texelFetch(colortex5,p,0).rgb),1.);
}
"""


def projection(focal):
    fov = math.degrees(2.*math.atan(1./focal))
    matrix = tuple(tuple(map(f32,row)) for row in perspective_matrix(fov,1.,.05,128.))
    inverse = tuple(tuple(map(f32,row)) for row in inverse_matrix(matrix))
    def depth(meters):
        z = f32(.5+.5*(-matrix[2][2]+matrix[2][3]/meters))
        return (z,0.,0.,1.)
    return depth,[('gbufferProjectionInverse','m4',matrix_uniform(inverse)),
                  ('gbufferProjection','m4',matrix_uniform(matrix))]


def grid(n,sample):
    return [[sample]*n for _ in range(n)]


def ray_fixture(budget):
    depth,matrices = projection(1.)
    color,paired,opaque = [grid(SIZE,v) for v in (EMPTY,CLEAR,CLEAR)]
    queries,labels = [],[]
    for i,(dx,dy) in enumerate(AXES):
        for j,kind in enumerate(('blocked','past','late','empty')):
            # Keep horizontal and vertical obstacle lanes disjoint.
            lane = 8 + i*4 + j
            start = 40 if dx+dy==1 else SIZE-40
            a,b = (start,lane+.5) if dx else (lane+.5,start)
            reach = budget + int(kind=='past') - int(kind=='late')
            x,y = int(a+(reach-.5)*dx),int(b+(reach-.5)*dy)
            if kind=='late':
                color[y][x] = BRIGHT
                paired[y][x] = opaque[y][x] = depth(3.98)
            elif kind!='empty':
                # Cleared pre-fog color and depth, but a known opaque blocker.
                opaque[y][x] = depth(2.)
            for offset in (-TINY,0.,TINY,-NORMAL):
                queries.append((a+dx*offset,b+dy*offset,dx,dy))
                labels.append((kind,i,offset,(a*dx+b*dy)+offset))
    # Two consecutive leading slivers, followed by 2*budget-1 cells. The
    # slightly off-diagonal direction separates every subsequent crossing.
    # With budget 128 the unpaired depth first appears at iteration 257.
    for sign in (-1,1):
        x,y = 40, (40 if sign==1 else SIZE-40)
        opaque[int(y+sign*(budget-.5))][x+budget-1] = depth(2.)
        queries.append((x-TINY,y-sign*2*TINY,1.,sign*.999))
        labels.append(('double',sign,-TINY,x-TINY))
    return [('colortex5',color,'RGBA16F'),('colortex6',paired,'R32F'),('depthtex1',opaque,'R32F')],matrices,queries,labels


def trace(runner,budget):
    textures,matrices,queries,labels = ray_fixture(budget)
    prepass = runner.pair('deferred1',dict(OPTIONS,WATER_TRACE_TILES=1))
    tiles = runner.render('SSR bounds',prepass,SIZE//8,SIZE//8,textures,matrices[:1],storage='R32F')
    src = ('#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_optics_settings.glsl')+
           '\n'+glsl.expand(glsl.SHADERS/'lib/water_screen_reflection.glsl')+TRACE)
    def draw(tiled):
        opts = dict(OPTIONS,WATER_REFLECTION_STEPS=budget,WATER_TRACE_TILES=tiled)
        inputs = textures+[('queries',[queries],'RGBA32F')]+([('colortex10',tiles,'R32F')] if tiled else [])
        return runner.render('SSR start',runner.pair('composite1',opts,src),len(labels),1,inputs,matrices)[0]
    plain,fast = draw(0),draw(1)
    leaks,shifted,double = [],[],[]
    for (kind,axis,offset,start),value,opt in zip(labels,plain,fast):
        outcome,steps,confidence,actual = value
        require(abs(actual-start)<TINY*.45 and 0.<steps<=budget,'Origin precision or step count invalid')
        require(value==opt or (outcome==0 and opt==(0.,0.,0.,actual)),'Tile bounds changed classification')
        # A normal first fragment consumes a step. An unresolved precision
        # sliver must leave the whole budget available from the next pixel.
        if kind=='double':
            require(outcome in (0,2) and steps==budget,'Unexpected diagonal outcome')
            double.append(int(outcome))
        elif kind=='blocked':
            if offset==-TINY and outcome==0:
                leaks.append(axis)
            else:
                require(outcome==(0 if offset==-NORMAL else 2),'Wrong terminal blocker result')
        elif kind=='late':
            if offset==-TINY and outcome==2:
                shifted.append(axis)
            elif offset==-NORMAL:
                require(outcome==2,'Last-budget paired hit must occlude')
            else:
                require(outcome==1 and steps==budget-1 and 0.<confidence<1.,'Lost late reflection')
        else:
            require(outcome==0,'Extended beyond budget')
        require(outcome==1 or confidence==0.,'Miss reported radiance confidence')
    return dict(rays=len(labels),escaped=leaks,late_loss=shifted,double=double,tile_parity=True,
                first_axis=dict(zip(('blocked','past','late','empty'),[plain[i:i+4] for i in range(0,16,4)])))


def stencil(runner):
    # Local 37 px crop at the same pixel pitch as a 1921 px, 90 degree viewport.
    n = 37
    depth,matrices = projection(1921./n)
    color,paired,raw,share = [grid(n,v) for v in (EMPTY,CLEAR,CLEAR,(-1.,0.,0.,1.))]
    labels,queries = [],[]
    for i,(dx,dy) in enumerate(AXES):
        for sign in (-1,1):
            tx,ty = -dy*sign,dx*sign
            for j,kind in enumerate(('corner','planar','mismatch','invalid','step')):
                x,y = 4+4*(2*i+int(sign>0)),10+4*j
                # (dx,dy) points at a missing sample. The opposite control can
                # be almost collinear with the view and hide a step along T.
                for u,v,m,rgb in ((0,0,10.,(0.,0.,0.,1.)),(-dx,-dy,100. if kind=='corner' else 10.,BRIGHT),
                                  (-tx,-ty,10.,(0.,0.,0.,1.)),(tx,ty,11. if kind in ('corner','step') else 10.,BRIGHT)):
                    xx,yy = x+u,y+v
                    color[yy][xx] = rgb
                    paired[yy][xx] = raw[yy][xx] = depth(m)
                    share[yy][xx] = (.5,0.,0.,1.)
                if kind=='mismatch':
                    raw[y+ty][x+tx] = depth(9.5)
                if kind=='invalid':
                    share[y+ty][x+tx] = (-1.,0.,0.,1.)
                labels.append(kind)
                queries.append((x+.5+.4*tx,y+.5+.4*ty,0.,1.))
    inputs = [('colortex5',color,'RGBA16F'),('colortex6',paired,'R32F'),('depthtex1',raw,'R32F'),
              ('colortex9',share,'R16F'),('queries',[queries],'RGBA32F')]
    src = '#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_reflection_filter.glsl')+FILTER
    result = runner.render('SSR corner',runner.pair('composite1',wrapper=src),len(labels),1,inputs,matrices)[0]
    rows = {}
    for kind,p in zip(labels,result):
        require(p[3]==1. and all(map(math.isfinite,p)),'Invalid reconstruction')
        black = p[:3]==(0.,)*3
        bright = all(abs(a-.4*b)<.0001 for a,b in zip(p[:3],BRIGHT))
        require(black or (kind in ('corner','planar') and bright), 'Unexpected leak: '+kind)
        rows.setdefault(kind,[]).append(p[0])
    return rows


def measure(runner,tree):
    digest = bind(tree)
    results = [trace(runner,b) for b in (64,128)]
    red = stencil(runner)
    require(gpu.shader_digest()==digest,'Input changed')
    print(digest[:9], [(r['escaped'],r['late_loss'],r['double']) for r in results],
          'max corner red',max(red['corner']),'min planar red',min(red['planar']),flush=True)
    return dict(shader_sha256=digest,reach64=results[0],reach128=results[1],stencil_red=red)


def check(r,first=False,legacy=False):
    for key in ('reach64','reach128'):
        observed = r[key]
        require(observed['double']==([0,0] if first or legacy else [2,2]),
                'Two slivers exhausted diagonal loop')
        # These lists contain indices into AXES for which the terminal
        # unpaired blocker escaped or the penultimate paired hit was lost.
        for name in ('escaped','late_loss'):
            require(observed[name]==(list(range(4)) if first else []),'Wrong sliver behavior')
    for kind,red in r['stencil_red'].items():
        expected = (kind=='corner' and first) or (kind=='planar' and not legacy)
        require(all((v>3.)==expected for v in red),'Wrong reconstruction: '+kind)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--candidate',type=Path)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t.resolve() not in path.parents
            for t in (args.shaders,args.baseline,args.candidate) if t),'Need new report outside shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='ssr-limits-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            baseline = measure(runner,args.baseline) if args.baseline else None
            candidate = measure(runner,args.candidate) if args.candidate else None
            new = measure(runner,args.shaders)
    if baseline:
        check(baseline,legacy=True)
    if candidate:
        check(candidate,first=True)
    check(new)
    report = dict(ok=True,scope=__doc__,shader_sha256=new['shader_sha256'],graphics=runner.gl,
                  directions=AXES,offsets=[-TINY,0.,TINY,-NORMAL],viewport=SIZE,
                  double_directions=[[1.,-.999],[1.,.999]],codes=['unresolved','hit','occluded','invalid'],
                  first_axis_channels=['outcome','steps','confidence','projected_start'],
                  stencil=dict(crop=37,reference_width=1921,fov_deg=90,center_m=10.,
                               corner_inward_m=100.,corner_tangent_m=11.,offset_px=.4,bright=BRIGHT),
                  baseline=baseline,candidate=candidate,after=new)
    gpu.write_text(path,json.dumps(report,allow_nan=False,indent=2)+'\n')


if __name__=='__main__':
    main()
