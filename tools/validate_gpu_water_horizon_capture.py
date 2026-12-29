"""One-layer finite pool. Use the production water fragment program for MRT 7/8.

The adapter rasterizes constant window-depth runs at exact pixel boundaries.
It supplies the underside of a horizontal source top, no waves or flow. This
tests fragment ownership, not Iris terrain attributes or overlapping layers.
"""
from pathlib import Path
import struct

from validate_gpu import require, write_text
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


def _geometry(scene, masks):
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
                values = (2.*i/w-1.,2.*j/h-1.,2.*depth-1.,*attrs)
                lines.append('vertex '+' '.join(map(str,values)))
            x = end
    require(0<len(lines)-2<=65535, 'Pool must have 1..10922 horizontal runs')
    return '\n'.join(lines)+'\n',front,depths


def _read(runner, slot, w, h):
    raw = Path(str(runner.last_output)+'.slot'+str(slot)).read_bytes()
    require(len(raw)==16*w*h, 'Water horizon readback size mismatch')
    pixels = list(struct.iter_unpack('<4f',raw))
    return [pixels[y*w:(y+1)*w] for y in range(h)]


def capture(runner,scene,options,*,masks=None):
    """Return a resolve-ready scene, keeping the authored native color as fallback.

    masks maps visible (x,y) to 'gap', 'glass', 'side', 'bottom' or 'up'.
    A gap exposes the bed. Other controls change only the adapter's inputs.
    No synthetic 7/8 data are used, including on untouched background pixels.
    """
    w,h = scene['width'],scene['height']
    geometry,front,depths = _geometry(scene,masks or {})
    settings = dict(BASE_OPTIONS,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_UNDERWATER=1)
    settings.update(options)
    settings.update(WATER_WAVES=0,WATER_FLOW=0,WATER_INTERACTIONS=0,WATER_FFT=0,
                    WATER_IMPACT_FOAM=0,WATER_IMPACT_RIPPLES=0)
    source,fragment = runner.pair('gbuffers_water',settings)
    vertex = source.with_suffix('.horizon.vert')
    mesh = source.with_suffix('.horizon.mesh')
    write_text(vertex,VERTEX)
    write_text(mesh,geometry)
    bindings = {n:(k,v) for n,k,v in scene['uniforms']}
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
                          terrain_mesh=mesh,extra_targets=WATER_TARGETS,capture_all=True,additive_target=1,
                          optional=list(bindings)+['colortex5','colortex6','depthtex1'])
    surface,owner = (_read(runner,i,w,h) for i in (1,2))
    for y,row in enumerate(front):
        for x,p in enumerate(row):
            if p is None:
                require(surface[y][x]==owner[y][x]==(0.,)*4,'Untouched receiver acquired a layer')
            else:
                require(color[y][x][3]>.0 and owner[y][x][0]>0.,'Water raster lost coverage')
                if owner[y][x][3]>0.:
                    require(abs(surface[y][x][3]-depths[y][x][0])<=1./16777215.,
                            'Rasterized exit depth mismatch')
    fields = dict(scene['textures'],depthtex0=depths,colortex7=surface,colortex8=owner)
    return dict(scene,front=front,textures=fields,uniforms=list(scene['uniforms']))
