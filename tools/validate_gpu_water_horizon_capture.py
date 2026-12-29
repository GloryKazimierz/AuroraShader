"""One-layer finite pool. Use the production water fragment program for MRT 7/8.

The adapter supplies synthetic coverage, depth, top orientation, lightmap and
atlas. Its optional moving normals are computed by gbuffers_water itself.
This tests one horizontal sheet, without Iris meshing or layer overlap.
"""
import math
from pathlib import Path
import struct

import compile_glsl as glsl
from validate_gpu import require, write_text
from validate_water_waves import f32
from validate_gpu_water_capture import WATER_TARGETS
from validate_gpu_water_transport import BASE_OPTIONS, FORMATS


VERTEX = """#version 330 compatibility
out vec2 lmcoord, texcoord;
out vec4 glcolor;
out vec3 normalView;
out float waterInterfaceHeight;
flat out int waterSurface;
void main() {
    gl_Position = gl_Vertex;
    normalView = gl_Normal;
    lmcoord = gl_MultiTexCoord1.xy;
    waterSurface = int(gl_MultiTexCoord0.x);
    waterInterfaceHeight = gl_MultiTexCoord0.y;
    texcoord = vec2(.5);
    glcolor = vec4(1.0);
}
"""


def _wave_depth_step(scene):
    """NDC depth change over one half-pixel upwards on the finite pool plane."""
    data = {n:v for n,_,v in scene['uniforms']}
    needed = {'gbufferProjection','gbufferProjectionInverse','gbufferModelViewInverse',
              'cameraPositionInt','cameraPositionFract','upPosition'}
    require(needed.issubset(data),'Missing projection, orientation or split wave anchor')
    p,m = data['gbufferProjection'],data['gbufferModelViewInverse']
    up = (m[1],m[5],m[9])
    require(abs(up[0])<1.e-8 and p[11]==-1. and p[15]==0. and p[5]>0.,
            'Expected pitch-only pool and perspective projection')
    point = next((q for row in scene['front'] for q in row if q is not None),None)
    require(point is not None,'No visible horizontal sheet')
    height = sum(a*b for a,b in zip(up,point))
    require(math.isfinite(height) and height>0.,'Expected top above the eye')
    # For axial depth d, 1/d = (up.y * ndcY / Pyy - up.z) / height.
    # z_ndc = -Pzz + Pzw/d. Even a one-row primitive must carry this
    # slope so fragment helper lanes reconstruct neighbouring world XZ.
    return p[14]*up[1]/(height*p[5]*scene['height'])


def _geometry(scene, masks, *, half_step=0.):
    w,h = scene['width'],scene['height']
    front = [row[:] for row in scene['front']]
    depths = [row[:] for row in scene['textures']['depthtex0']]
    for (x,y),kind in masks.items():
        require(0<=x<w and 0<=y<h and front[y][x] is not None, 'Mask needs a visible water pixel')
        require(kind in ('side','bottom','glass','gap','up'), 'Unknown water mask')
        if kind=='gap':
            front[y][x] = None
            depths[y][x] = scene['textures']['depthtex1'][y][x]

    identity = ' 1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1'
    lines = ['projection'+identity, 'modelview'+identity]
    up = tuple(scene['up'])
    underside = tuple(-v for v in up)
    for y,row in enumerate(front):
        x = 0
        while x<w:
            if row[x] is None:
                x += 1
                continue
            kind = masks.get((x,y))
            depth = depths[y][x][0]
            end = x+1
            while (end<w and row[end] is not None and masks.get((end,y))==kind
                   and depths[y][end][0]==depth):
                end += 1
            normal = (1.,0.,0.) if kind=='side' else up if kind=='up' else underside
            material = 0 if kind=='glass' else 1
            height = .015625 if kind=='bottom' else .875
            attrs = (*normal,material,height,.5/16,15.5/16,0,0,0,0,0,0)
            for i,j in ((x,y),(end,y),(end,y+1),(x,y),(end,y+1),(x,y+1)):
                ndc = 2.*depth-1.
                if half_step:
                    ndc += half_step if j>y else -half_step
                values = (2.*i/w-1.,2.*j/h-1.,ndc,*attrs)
                lines.append('vertex '+' '.join(map(str,values)))
            x = end
    require(0<len(lines)-2<=65535, 'Pool must have 1..10922 horizontal runs')
    return '\n'.join(lines)+'\n',front,depths


def _read(runner, slot, w, h):
    raw = Path(str(runner.last_output)+'.slot'+str(slot)).read_bytes()
    require(len(raw)==16*w*h, 'Water horizon readback size mismatch')
    pixels = list(struct.iter_unpack('<4f',raw))
    return [pixels[y*w:(y+1)*w] for y in range(h)]


def _raster_depth(x,y,raw,projected,step):
    # Window depth has slope step per pixel. Allow six FP32 roundoffs for
    # NDC conversion, viewport and affine plane evaluation, including the
    # potentially cancelling screen-Y term. Only clipped triangles can have
    # a nonintegral edge, with one 1/256 pixel allowance for edge snapping.
    bound = 6.*2.**-24*(1.+abs(step)*(y+.5))
    if min(projected,1.-projected)<.5*abs(step):
        bound += abs(step)/256.
    error = abs(raw-projected)
    require(0.<=raw<1. and error<=bound,
            f'CPU projection mismatch at ({x},{y}): raw={raw}, projected={projected}, '
            f'difference={error}, limit={bound}')
    # The separate fragment output precedes conversion to fixed-point depth.
    # Match D24 storage followed by an R32F texture fetch in the resolver.
    return f32(round(raw*16777215.)/16777215.)


def capture(runner,scene,options,*,masks=None,wave_time=None):
    """Return a resolve-ready scene, keeping the authored native color as fallback.

    masks maps visible (x,y) to 'gap', 'glass', 'side', 'bottom' or 'up'.
    A gap exposes the bed. Other controls change only the adapter's inputs.
    No synthetic 7/8 data are used, including on untouched background pixels.
    None keeps the flat, constant-depth row fixture. Passing seconds (including
    zero) enables filtered analytical waves, with the caller's speed/strength.
    Geometry and camera position stay fixed across frames.
    """
    w,h = scene['width'],scene['height']
    waves = wave_time is not None
    if waves:
        require(math.isfinite(wave_time) and wave_time>=0.,'Expected finite elapsed seconds')
    step = _wave_depth_step(scene) if waves else 0.
    geometry,front,depths = _geometry(scene,masks or {},half_step=step)
    settings = dict(BASE_OPTIONS,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_UNDERWATER=1)
    settings.update(options)
    if waves:
        settings['WATER_SURFACE_DETAIL'] = 1
    settings.update(WATER_WAVES=int(waves),WATER_FLOW=0,WATER_INTERACTIONS=0,WATER_FFT=0,
                    WATER_IMPACT_FOAM=0,WATER_IMPACT_RIPPLES=0)
    targets = WATER_TARGETS
    if waves:
        # Observe the same rasterization without deriving depth from #7.
        shader = glsl.expand(glsl.SHADERS/'gbuffers_water.fsh')
        marker = 'void main() {'
        require(shader.count(marker)==1,'Water entry point changed')
        shader = shader.replace(marker,'layout(location=3) out float rawZ;\n'+marker+'\n    rawZ=gl_FragCoord.z;')
        targets += ((3,3,'R32F'),)
        source,fragment = runner.pair('gbuffers_water',settings,shader)
    else:
        source,fragment = runner.pair('gbuffers_water',settings)
    vertex = source.with_suffix('.horizon.vert')
    mesh = source.with_suffix('.horizon.mesh')
    write_text(vertex,VERTEX)
    write_text(mesh,geometry)
    resolve_uniforms = list(scene['uniforms'])
    if waves:
        resolve_uniforms = [u for u in resolve_uniforms if u[0]!='frameTimeCounter']
        resolve_uniforms.append(('frameTimeCounter','f1',(float(wave_time),)))
    bindings = {n:(k,v) for n,k,v in resolve_uniforms}
    bindings.update(viewWidth=('f1',(w,)),viewHeight=('f1',(h,)),
                    blendFunc=('i4',(770,771,1,771)))
    bindings.setdefault('frameTimeCounter',('f1',(17.,)))
    uniforms = [(n,k,v) for n,(k,v) in bindings.items()]
    textures = [('gtexture',[[ (.25,.5,.75,.5) ]],'RGBA32F'),
                ('lightmap',[[ (1.,1.,1.,1.) ]],'RGBA32F')]
    textures.extend((n,scene['textures'][n],FORMATS[n]) for n in ('colortex5','colortex6','depthtex1'))
    # The harness clears its additive attachment to zero and all others to a
    # negative sentinel, which clamps to zero on RGBA8. With exactly one layer
    # per covered pixel, adding to zero and replacing it are equivalent.
    color = runner.render('Finite underwater exit capture',(vertex,fragment),w,h,textures,uniforms,
                          terrain_mesh=mesh,extra_targets=targets,capture_all=True,additive_target=1,
                          optional=list(bindings)+['colortex5','colortex6','depthtex1'])
    surface,owner = (_read(runner,i,w,h) for i in (1,2))
    raw = _read(runner,3,w,h) if waves else None
    for y,row in enumerate(front):
        for x,p in enumerate(row):
            if p is None:
                require(surface[y][x]==owner[y][x]==(0.,)*4,'Untouched receiver acquired a layer')
            else:
                require(color[y][x][3]>.0 and owner[y][x][0]>0.,'Water raster lost coverage')
                if waves:
                    z = _raster_depth(x,y,raw[y][x][0],depths[y][x][0],step)
                    depths[y][x] = (z,0.,0.,1.)
                if owner[y][x][3]>0.:
                    error = abs(surface[y][x][3]-depths[y][x][0])
                    require(error<=1./16777215.,
                            f'Rasterized exit depth mismatch at ({x},{y}): #7={surface[y][x][3]}, '
                            f'depthtex0={depths[y][x][0]}, difference={error}')
    fields = dict(scene['textures'],depthtex0=depths,colortex7=surface,colortex8=owner)
    return dict(scene,front=front,textures=fields,uniforms=resolve_uniforms)
