"""A finite open pool with a second, independent view from the sun.

Camera rays and opaque W1 inputs are authored. The light map comes from the
production shadow programs. Negative controls change only the light geometry,
leaving exactly the same camera rays for comparison.
"""
import math
from types import SimpleNamespace

import compile_glsl as glsl
import lake_guard_capture as guard
import validate_gpu_lake_floor as floor
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_underwater import finite_pool_scene
from validate_water_depth import inverse_matrix
from validate_water_waves import f32


TOP = floor.TOP
BOUNDS = (-6,6,-10,5)
SIZE = 768
ANGLE = math.radians(42.)
SUN = (math.sin(ANGLE),math.cos(ANGLE),0.)
DEFECTS = (None,'missing','seam','raised','occluder')


def _pool(pitch,depth,width=192,height=128):
    scene = finite_pool_scene(width,height,pitch=pitch,eye_height=-depth)
    eye = (0.,TOP-depth,4.)
    whole = tuple(math.floor(v) for v in eye)
    frac = tuple(f32(v-i) for v,i in zip(eye,whole))
    angle = math.radians(pitch)
    light = (SUN[0],math.cos(angle)*SUN[1],math.sin(angle)*SUN[1])
    updates = dict(cameraPositionInt=whole,cameraPositionFract=frac,
                   sunPosition=light,shadowLightPosition=light)
    scene['uniforms'] = [(n,k,updates.get(n,v)) for n,k,v in scene['uniforms']]
    scene['eye'] = eye
    fields = scene['textures']
    # Drop the synthetic ceiling. Never invent the -2 sky marker. Where the
    # top itself remains visible, retain its original front depth and fallback.
    far = (1.,0.,0.,1.)
    for y,row in enumerate(scene['classes']):
        for x,kind in enumerate(row):
            if kind!='ceiling':
                continue
            row[x] = 'sky'
            fields['colortex5'][y][x] = (0.,)*4
            fields['colortex6'][y][x] = fields['depthtex1'][y][x] = far
            fields['colortex9'][y][x] = (-1.,0.,0.,1.)
            if scene['front'][y][x] is None:
                fields['depthtex0'][y][x] = far
                fields['colortex0'][y][x] = (.18,.36,.62,fields['colortex0'][y][x][3])
    return scene


def _surfaces(eye,defect,bounds=BOUNDS,wide_floor=False):
    require(defect in DEFECTS,'Unknown light-space pool defect')
    require(bounds==BOUNDS or defect is None,'Use the reference bounds for single-tile defects')
    ground,water = floor.planes(SimpleNamespace(eye=eye),bounds,TOP-3.)
    if wide_floor:
        # Fix the opaque backdrop independently of all tested water edges.
        ground,_ = floor.planes(SimpleNamespace(eye=eye),(-12,12,-18,8),TOP-3.)
    # planes() assumes an opaque cell with its upper side at zero. Translate
    # its centre with the floor so the midpoint still points down half a block.
    for i,line in enumerate(ground):
        parts = line.split()
        parts[14] = '-32'
        ground[i] = ' '.join(parts)
    cover = []
    if defect is None:
        return ground,water,cover

    # One complete top at world x=[0,1], z=[-2,-1], right of the centre ray.
    # Check the signed midpoint-derived cell before changing its triangles.
    x0,_,z0,z1 = BOUNDS
    start = 6*((0-x0)*(z1-z0)+(-2-z0))
    block = [list(map(float,line.split()[1:])) for line in water[start:start+6]]
    require(len(block)==6 and all(v[0]+eye[0]+v[12]/64==.5 and
                                  v[2]+eye[2]+v[14]/64==-1.5 for v in block),
            'Pool triangle order changed')
    if defect!='occluder':
        del water[start:start+6]
    if defect=='missing':
        return ground,water,cover
    for v in block:
        if defect=='seam' and v[0]+eye[0]==0.:
            # 6 mm is much smaller than a light texel. Keep actual geometry
            # and signed midpoint consistent so exact-grid proof must fail.
            v[0] += .006
            v[12] = math.trunc(64*(.5-v[0]-eye[0]))
        elif defect=='raised':
            v[1] += .0625
            v[13] = math.trunc(64*(.5-TOP-.0625))
        elif defect=='occluder':
            # Offset the sunward edge so the projected shadow starts at x=0.
            # A half-metre-high opaque shelf blocks only the positive side.
            shift = .5*math.tan(ANGLE)
            v[0] = shift if v[0]==0. else 1.
            v[1] += .5
            v[10:12] = (0,0)
            v[12:14] = (math.trunc(64*((1.+shift)*.5-v[0])),-32)
        target = cover if defect=='occluder' else water
        target.append('vertex '+' '.join(map(str,v)))
    return ground,water,cover


def _light(eye):
    # Match Iris's 2 m grid and keep the original 16 light texels per metre.
    # Centre the 48 m square crop on this pool, without the lake test's offset.
    vec = floor.V
    right = vec.unit(vec.cross((0.,0.,1.),SUN))
    up = vec.cross(SUN,right)
    offset = tuple(math.fmod(f32(x),2.)-1. for x in eye)
    model = [(*axis,vec.dot(axis,offset)) for axis in (right,up,SUN)]+[(0.,0.,0.,1.)]
    proj = ((32./SIZE,0.,0.,0.),(0.,32./SIZE,0.,0.),
            (0.,0.,-1/128.,0.),(0.,0.,0.,1.))
    matrices = [(key,'m4',matrix_uniform(m)) for key,m in (
        ('shadowModelView',model),('shadowModelViewInverse',inverse_matrix(model)),
        ('shadowProjection',proj),('shadowProjectionInverse',inverse_matrix(proj)))]
    return model,proj,matrices


def make_scene(runner,pitch=-20.,depth=.017,*,defect=None,bounds=BOUNDS,wide_floor=False):
    """Return (scene, lights). Pass scene through capture and append lights at resolve.

    Use WATER_LAKE_GUARD=1, WATER_CAUSTICS=0 and enabled shadows. The shadow
    pass has one extra readback for gl_FragCoord.z rounded to a D24 sample.
    """
    scene = _pool(pitch,depth)
    # Optional variation affects only the light fixture, keeping the
    # camera and its receiver textures fixed for differential tests.
    ground,water,cover = _surfaces(scene['eye'],defect,bounds,wide_floor)
    model,proj,matrices = _light(scene['eye'])
    uniforms = matrices+[u for u in scene['uniforms'] if u[0]=='cameraPositionFract']
    scene['uniforms'].extend(matrices)
    flags = dict(guard.FLAGS,WATER_LAKE_GUARD=1,WATER_UNDERWATER=1,FOLIAGE_WIND=0)
    # Follow the tree selected by bind() on every call.
    source = glsl.expand(glsl.SHADERS/'shadow.fsh')
    source = guard.replace_once(source,'void main() {',
                                'layout(location=1) out vec4 rawZ;\nvoid main() {')
    marker = '    // Rasterization also writes'
    source = guard.replace_once(source,marker,'    rawZ=vec4(gl_FragCoord.z,0.,0.,1.);\n'+marker)
    pair = runner.pair('shadow',flags,source)

    def draw(name,vertices,slot):
        path = floor.mesh(runner,pair[0].stem+'-'+name,proj,model,vertices)
        return runner.render('Horizon '+name,pair,SIZE,SIZE,
                             [('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')],uniforms,
                             storage='R32F',terrain_mesh=path,optional=[n for n,_,_ in uniforms],
                             extra_targets=((1,1,'RGBA32F'),),read_target=slot,capture_all=slot==0)

    # These horizontal layers are ordered far to near along every sunlight ray.
    # The raised top is last in water. Both ordinary and LEQUAL runners work.
    marked = draw('all',ground+water+cover,0)
    near = floor.depth24(guard.attachment(runner,1,SIZE,SIZE))
    far = floor.depth24(draw('opaque',ground+cover,1))
    # Convert only the harness's untouched R32F sentinel to the Iris clear.
    for row in marked:
        for x,p in enumerate(row):
            if p[0]<0.:
                row[x] = (0.,0.,0.,1.)
    require(any(p[0]>0. for row in marked for p in row),'No water in the light view')
    return scene,[('shadowcolor0',marked,'R32F'),('shadowtex0',near,'R32F'),('shadowtex1',far,'R32F')]


def floor_probe(x,y,native):
    """Independent FP64 reference for the clear, centred 192x128 horizon probes.

    Local coordinates are right, world up and forward (-world Z) from the eye.
    The unnormalised incident ray is parametrised by camera axial depth.
    Reflections use the measured receiver cell, not an idealised floor colour
    integrated to the continuous plane intersection.
    """
    from validate_gpu import half
    from validate_gpu_water_transport import analytical_transport, smooth

    require(x in (95,96) and y in (58,60,62,63),'Outside the centred horizon probes')
    angle = math.radians(20.)
    s,c = math.sin(angle),math.cos(angle)
    u,v = (x-95.5)/64.,(y-63.5)/64.
    rise,run = s+c*v,c-s*v
    length = math.hypot(u,rise,run)
    require(1.333*math.hypot(u,run)>length,'Expected total internal reflection')
    immersion = .017
    z = immersion/rise
    require(z>.050101,'Exit inside near-plane guard')
    bias = min(.01,(z-.050101)/s)

    def project(t,top=False):
        # Mirror the vertical component, retaining forward and lateral travel.
        # A vertical lift to the top changes only world height.
        right,forward = u*(z+t),run*(z+t)
        height = immersion if top else immersion-bias-rise*t
        axial = c*forward+s*height
        return (96.+64.*right/axial,64.+64.*(c*height-s*forward)/axial)

    # The biased physical ray first hits a horizontal floor, three metres
    # below the surface. Its vertical projection also lies inside this pool.
    physical = (3.-bias)/rise
    px,py = project(physical)
    row = math.floor(py)
    require(math.floor(px)==x and abs(u*(z+physical))<6. and run*(z+physical)<14.,
            'Physical ray missed the finite floor')

    # The screen trace sees the floor at the *centre* of the receiver pixel.
    # Along this one-column walk, earlier rows see a more distant floor or
    # an end wall. The sampled depth is therefore the first possible contact
    # if its intersection with the reflected ray projects inside this cell.
    floor_depth = (immersion-3.)/(s+c*(row-63.5)/64.)
    t = (floor_depth-z+s*bias)/(c*run-s*rise)
    hx,hy = project(t)
    ox,oy = project(.05/length)
    require(math.floor(ox)==math.floor(hx)==x and math.floor(hy)==row and oy>hy
            and run*(z+t)<14. and abs(u*(z+t))<6.,'Receiver cell mismatch')
    previous_v = (row-62.5)/64.
    require(floor_depth < min((immersion-3.)/(s+c*previous_v),18./(c-s*previous_v)),
            'A previous row could block the floor')
    require(8.<hy<120. and .05<t*length<48. and math.floor(oy)-row+1<=48,
            'Expected full edge, range and step confidence')

    # The cap endpoint itself is above the horizon. Its row centre is below
    # the horizon, explaining the absent last camera sample on both columns.
    horizon = 64.*(1.-s/c)
    ex,ey = project(t,top=True)
    require(math.floor(ex)==x and 40.5<horizon<ey<41. and math.floor(ey)==40,
            'Expected one missing horizon sample')

    path = z*length + math.hypot(u*t,bias+rise*t,run*t)
    bed = tuple(map(half,(.16,.26,.11)))
    rgb = analytical_transport(bed,0.,path,0.,0.,1.,(0.,0.,0.))
    weight = smooth(.05,.0675,z)
    return tuple(a+weight*(b-a) for a,b in zip(native,rgb))+(native[3],)
