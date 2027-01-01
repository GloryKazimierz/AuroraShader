"""Trace reflected rays to a luminous wall beside a column, then reconstruct HDR.

Only camera projection and synthetic opaque inputs are authored. Both the
untiled and tiled production traces run before the reflection filter. The
control blockers intercept rays before the wall. No game timing is inferred.
"""
from hashlib import sha256
import math
from pathlib import Path
import struct

import compile_glsl as glsl
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_ssr_limits import OPTIONS
from validate_water_waves import f32
from validate_water_depth import perspective_matrix, inverse_matrix


RAYS = """
uniform sampler2D queries;
layout(location=0) out vec4 color;
layout(location=1) out vec4 path;
vec3 lift(vec2 screen,float z) {
    vec2 ndc = screen*2./vec2(textureSize(colortex6,0))-1.;
    return vec3(z*ndc/vec2(gbufferProjection[0][0],gbufferProjection[1][1]),-z);
}
void main() {
    vec4 xy = texelFetch(queries,ivec2(gl_FragCoord.xy),0);
    vec3 origin = lift(xy.xy,4.);
    vec3 target = lift(xy.zw,10.);
    ivec2 pixel;
    vec3 point,rgb;
    float travel,confidence;
    int steps,outcome;
    bool hit = traceWaterSceneClassified(origin,target-origin,pixel,point,rgb,travel,confidence,steps,outcome);
    path = vec4(vec2(pixel),travel,confidence);
    color = vec4(hit?waterFilteredReflectionRadiance(pixel,point,rgb):vec3(0.),float(outcome));
}
"""


def _wall():
    n = 96
    projection = tuple(tuple(map(f32,row)) for row in perspective_matrix(70.,1.,.05,128.))
    inverse = tuple(tuple(map(f32,row)) for row in inverse_matrix(projection))
    matrices = [('gbufferProjection','m4',matrix_uniform(projection)),
                ('gbufferProjectionInverse','m4',matrix_uniform(inverse))]
    color,depth,raw,share = [[[(0.,)*4]*n for _ in range(n)] for _ in range(4)]
    def sample(x,y,d,rgb):
        z = 1. if d is None else f32(.5+.5*(-projection[2][2]+projection[2][3]/d))
        color[y][x] = rgb+(1.,) if rgb else (0.,)*4
        raw[y][x] = (z,0.,0.,1.)
        depth[y][x] = (z if rgb else 1.,0.,0.,1.)
        share[y][x] = (.5 if rgb else -1.,0.,0.,1.)
    for y in range(n):
        for x in range(n):
            sample(x,y,10.,(8.,2.,.5) if y>=48 else (0.,0.,0.))
    queries,labels = [],[]
    for j,kind in enumerate(('post','back','sky','opaque','unknown')):
        x = 16+16*j
        for y in range(n):
            if kind=='sky':
                sample(x+1,y,None,None)
            else:
                sample(x+1,y,13. if kind=='back' else 5.,(0.,32.,0.))
        if kind in ('opaque','unknown'):
            # At row 44 the projected ray spans 6 m. Keep the early blocker
            # large enough that all rows adjacent to the hit are dark blue.
            for k in range(-2,3):
                for row in range(43,47):
                    sample(x+k,row,6. if kind=='opaque' else 4.1,
                           (0.,0.,2.) if kind=='opaque' else None)
        for offset in (-.375,0.,.375):
            u = x+.5+offset
            queries.append([(u,40.5,u,f32(48.+.45*math.sin(2*math.pi*(i+.3)/32.))) for i in range(64)])
            labels.append(kind)
    textures = [('colortex5',color,'RGBA16F'),('colortex6',depth,'R32F'),
                ('depthtex1',raw,'R32F'),('colortex9',share,'R16F')]
    return textures,matrices,queries,labels


def _draw(runner,tiled,budget,textures,matrices,queries,tiles):
    source = ('#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_optics_settings.glsl')+
              '\n'+glsl.expand(glsl.SHADERS/'lib/water_reflection_filter.glsl')+RAYS)
    options = dict(OPTIONS,WATER_REFLECTION_STEPS=budget,WATER_TRACE_TILES=tiled)
    fields = textures+[('queries',queries,'RGBA32F')]
    if tiled:
        fields.append(('colortex10',tiles,'R32F'))
    frame = runner.render('Window ray',runner.pair('composite1',options,source),
                          64,len(queries),fields,matrices,
                          extra_targets=((1,1,'RGBA32F'),),capture_all=True)
    path = Path(str(runner.last_output)+'.slot1').read_bytes()
    require(len(path)==64*len(queries)*16,'Missing ray readback')
    return frame,path


def _verify(frame,path,labels,queries,baseline):
    steps,errors = [],[]
    for j,(label,row) in enumerate(zip(labels,frame)):
        for i,(r,g,b,outcome) in enumerate(row):
            x,y,t,confidence = struct.unpack_from('<4f',path,16*(64*j+i))
            require(all(map(math.isfinite,(r,g,b,outcome,x,y,t,confidence))),'Non-finite ray')
            if label=='unknown':
                require(outcome==2. and (r,g,b)==(0.,)*3,'Unpaired blocker revealed light')
                continue
            require(outcome==1. and confidence==1.,'Lost valid hit')
            if label=='opaque':
                require((r,g,b)==(0.,0.,2.) and 43<=y<=46 and t<3.,'Missed foreground blocker')
                continue
            u,v = queries[j][i][2:]
            require((x,y)==(math.floor(u),math.floor(v)) and 6.<=t<8.,'Wrong first hit')
            expected = float(v>=48.) if baseline and label!='sky' else v-47.5
            errors.append(max(abs(c-expected*k) for c,k in zip((r,g,b),(8.,2.,.5))))
        if label in ('post','back'):
            steps.append(max(abs(p[0]-q[0]) for p,q in zip(row,row[1:])))
    require(max(errors)<.002,'Radiance error '+str(max(errors)))
    require(max(steps)==8. if baseline else max(steps)<.71,'Unexpected peak change')
    return dict(max_error=max(errors),peak_red_step=max(steps),series=[p[0] for p in frame[1]])


def traced_sweeps(runner,trees):
    textures,matrices,queries,labels = _wall()
    reference = {}
    variants = []
    for name,tree in trees.items():
        bind(tree)
        pair = runner.pair('deferred1',dict(OPTIONS,WATER_TRACE_TILES=1))
        tiles = runner.render('Window tiles',pair,12,12,textures[:3],matrices[1:],storage='R32F')
        for budget in (64,128):
            for tiled in (0,1):
                frame,path = _draw(runner,tiled,budget,textures,matrices,queries,tiles)
                result = _verify(frame,path,labels,queries,name=='baseline')
                if name=='baseline':
                    reference[budget,tiled] = path
                else:
                    require(path==reference[budget,tiled],'Changed hit pixel, travel or confidence')
                if budget==64 and tiled==0:
                    canonical = frame
                require(frame==canonical,'Tile or budget changed reflected light')
                variants.append(dict(version=name,steps=budget,tiled=bool(tiled),
                                     geometry_sha256=sha256(path).hexdigest(),**result))
    return dict(queries=len(labels)*64,blocker_queries=labels.count('opaque')*128,
                scope=__doc__,variants=variants)
