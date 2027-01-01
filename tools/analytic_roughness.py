"""Measure the six-wave roughness in the production composite1 diagnostic.

Use horizontal synthetic water and a fixed light. The CPU oracle intersects
individual rays in FP64. It never calls the shader's analytic span formula.
"""
import math

from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import FORMATS, slab_scene
from validate_water_depth import IDENTITY4, inverse_matrix, perspective_matrix, project_view


W, H, F = 64, 32, 512.
MODES = ((11,3,.06),(4,-9,.04),(7,13,.03),(49,19,.006),(-83,31,.0035),(151,97,.0015))
OPTIONS = dict(WATER_DIAGNOSTIC=5, WATER_OPTICS=1, WATER_CELESTIAL_GLINT=1,
               WATER_SURFACE_DETAIL=1, WATER_WAVES=1, WATER_WAVE_STRENGTH=.6, WATER_FFT=0,
               SCENE_COLOR_MODE=1, DEBUG_VIEW=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True,
               WATER_SCREEN_REFLECTIONS=0, WATER_REFLECTION_STRENGTH=0.,
               WATER_FOAM=0, WATER_IMPACT_RIPPLES=0, SHADOWS_ENABLED=False, FOG_ENABLED=0)


def ground(x, y, eye, gap):
    """World XZ of one ray, with screen coordinates measured from pixel edges."""
    t = eye/(H+gap-y)
    return (x-W*.5)*t, -F*t


def reference(i, j, eye, gap, centered):
    x, y = i+.5, j+.5
    lo,hi = (-.5,.5) if centered else (0.,1.)
    spans = []
    for u,v in ((1,0),(0,1)):
        a = ground(x+lo*u,y+lo*v,eye,gap)
        b = ground(x+hi*u,y+hi*v,eye,gap)
        spans.append((b[0]-a[0],b[1]-a[1]))

    def sinc(cycles):
        angle = math.pi*cycles
        return math.sin(angle)/angle if angle else 1.

    variance = 0.
    for k,l,amplitude in MODES:
        freq = [(k*u+l*v)/128. for u,v in spans]
        peak = max(map(abs,freq))
        t = min(1.,max(0.,(peak-.25)/.25))
        weight = sinc(freq[0])*sinc(freq[1])*(1.-t*t*(3.-2.*t))
        power = .5*(k*k+l*l)*(math.tau*amplitude/128.)**2
        variance += power*(1.-weight**2)
    return math.sqrt(.060**2+.6**2*variance)


def plane(eye, gap):
    scene = slab_scene(W,H)
    raw = scene['textures']
    proj = [list(row) for row in perspective_matrix(70.,W/H,.125,256.)]
    proj[0][0],proj[1][1],proj[1][2] = 2.*F/W,2.*F/H,-1.-2.*gap/H
    for j in range(H):
        for i in range(W):
            x,z = ground(i+.5,j+.5,eye,gap)
            point = x,-eye,z
            depth = project_view(point,proj)[1]
            bed = project_view(tuple(1.25*v for v in point),proj)[1]
            require(0.<depth<bed<1.,'Clipped synthetic water')
            raw['colortex7'][j][i] = (0.,1.,0.,depth)
            raw['depthtex0'][j][i] = (depth,0.,0.,1.)
            raw['depthtex1'][j][i] = raw['colortex6'][j][i] = (bed,0.,0.,1.)
    uniforms = {k:(k,t,v) for k,t,v in scene['uniforms']}
    for k,m in [('gbufferProjection',proj),('gbufferProjectionInverse',inverse_matrix(proj)),
                ('gbufferModelViewInverse',IDENTITY4)]:
        uniforms[k] = (k,'m4',matrix_uniform(m))
    light = (0.,.1,-math.sqrt(.99))
    for k,v in [('upPosition',(0.,1.,0.)),('shadowLightPosition',light),('sunPosition',light)]:
        uniforms[k] = (k,'f3',v)
    textures = [(k,img,FORMATS[k]) for k,img in raw.items()]
    return textures,list(uniforms.values()),raw['colortex0']


def sample(runner, pair, eye, gap):
    textures,uniforms,native = plane(eye,gap)
    optional = {n for n,_,_ in textures+uniforms}
    optional -= {'colortex0','colortex7','colortex8','depthtex0','gbufferProjectionInverse',
                 'gbufferModelViewInverse','shadowLightPosition'}
    frame = runner.render('Water diagnostic 5',pair,W,H,textures,uniforms,optional=optional)
    result = []
    for j,row in enumerate(frame):
        for i,p in enumerate(row):
            require(p[3]==native[j][i][3],'Diagnostic changed alpha')
            if H+gap-j-.5<1.:
                # For bypass controls the old +Y neighbour crosses the horizon.
                # A centered solver would accept the upper half-ray here.
                require(p[:3]==(1.,0.,1.),'Lost one-sided horizon rejection')
            else:
                require(p[0]==p[1]==p[2] and 0.<p[0]<1.,'Invalid roughness diagnostic')
                result.append(p[0]*.25)
    return result


def errors(actual,expected):
    require(len(actual)==len(expected)==W*H,'Incomplete analytic coverage')
    delta = [abs(u-v) for u,v in zip(actual,expected)]
    return dict(peak=max(delta),rms=math.sqrt(sum(d*d for d in delta)/len(delta)))


def compare(runner,trees):
    """Read alpha (roughness) as one quarter of diagnostic 5's gray value."""
    expected = {}
    result = {}
    controls = {}
    for label in ('baseline','candidate'):
        digest = bind(trees[label])
        pair = runner.pair('composite1',OPTIONS)
        cases = []
        for eye in (.25,.5):
            values = sample(runner,pair,eye,2.)
            for centered in (True,False):
                expected[centered] = [reference(i,j,eye,2.,centered) for j in range(H) for i in range(W)]
            error = errors(values,expected[True])
            old = errors(values,expected[False])
            require((old if label=='baseline' else error)['peak']<1e-5,
                    'Unexpected measured footprint '+str((label,eye,old,error)))
            require((error if label=='baseline' else old)['peak']>3e-4,
                    'One-sided and centered references not distinguished')
            cases.append(dict(eye_m=eye,centered_error=error,forward_error=old,
                              minimum=min(values),maximum=max(values)))
        for key,override in [('zero_strength',dict(WATER_WAVE_STRENGTH=0.)),
                             ('waves_off',dict(WATER_WAVES=0))]:
            values = sample(runner,runner.pair('composite1',dict(OPTIONS,**override)),.25,.25)
            require(len(values)==W*(H-1) and max(abs(v-.06) for v in values)<1e-7,'Base lobe changed')
            require(controls.setdefault(key,values)==values,'Changed bypass '+key)
        require(bind(trees[label])==digest,'Roughness source changed')
        result[label] = dict(shader_sha256=digest,cases=cases)
    for a,b in zip(result['baseline']['cases'],result['candidate']['cases']):
        require(b['centered_error']['rms']<.05*a['centered_error']['rms'],'Poor centered agreement')
    return dict(scope=__doc__,size=[W,H],focal_px=F,gap_px=2.,draws=8,
                compared_per_tree=2*W*H,controls={k:dict(equal_base_pixels=len(v),horizon_rejections=W)
                                                  for k,v in controls.items()},**result)
