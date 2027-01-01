"""Check wind-slope normals against a double precision plane-wave model.

The lattice samples the full periodic square. All tested modes have distinct,
non-opposite residues and no DC or Nyquist component. Hence the spatial mean
of squared slopes is independently measurable without fitting any phases.
"""
import math

import compile_glsl as glsl
import validate_gpu as gpu
from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_fft_footprint import rotate_angles


MODES = ((53,165,67),(-165,53,-73),(271,129,89),(-129,271,97))
AMPLITUDE = .031
FILTER_SCALE = 2.
N = 31
DRY = .060**2
# World-space XZ distances covered by one pixel. Include oblique footprints
# and a fully unresolved surface as well as a zero-amplitude control.
BANDS = ((1.,0.,0.,0.,0.),(.84,.025,.01,-.02,.08),
         (1.,.008,-.016,.06,.105),(.4,.125,0.,0.,.125),
         (1.,.3,.1,.1,.05),(1.,.75,0.,0.,.75),(0.,0.,0.,0.,0.))


def spectrum(band):
    gain,x,z,u,v = band
    def sinc(t):
        return math.sin(math.pi*t)/(math.pi*t) if t else 1.
    for a,b,h in MODES:
        p,q = ((a*i+b*j)*FILTER_SCALE/128 for i,j in ((x,z),(u,v)))
        t = min(1.,max(0.,4*max(abs(p),abs(q))-1.))
        amp = AMPLITUDE*gain*sinc(p)*sinc(q)*(1-t)**2*(1+2*t)
        yield a,b,h,amp


def reference(waves,x,z,time):
    dx,dz = 0.,0.
    for a,b,h,amp in waves:
        phase = (a*x+b*z)/128+h*time/200
        m = amp*math.cos(math.tau*phase)/math.hypot(a,b)
        dx += a*m
        dz += b*m
    return dx,dz


def run(runner,tree):
    residues = {(s*a%N,s*b%N) for a,b,_ in MODES for s in (-1,1)}
    require(len(residues)==2*len(MODES),'Aliased oracle lattice')
    source = ('#version 330 compatibility\n'+glsl.expand(tree/'lib/water_filtered_waves.glsl')
              +'\n'+glsl.expand(tree/'lib/water_sun_ripples.glsl')+"""
uniform sampler2D places, spans;
layout(location=0) out vec4 answer;
void main() {
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    vec4 p = texelFetch(places,pixel,0);
    vec4 d = texelFetch(spans,pixel,0);
    vec3 n = transpose(mat3(gbufferModelViewInverse))*vec3(0,1,0);
    float alpha2 = .060*.060;
    waterSunRipples(vec3(p.x,0.,p.y),d.xy,d.zw,p.z,n,alpha2);
    answer = vec4(n,alpha2);
}
""")
    pairs = {speed:runner.pair('composite1',{'WATER_WAVE_SPEED':speed},source)
             for speed in (0,1,2)}
    bands = [list(spectrum(band)) for band in BANDS]
    powers = [sum(w[-1]**2/2 for w in waves) for waves in bands]
    require(powers[-2:]==[0.,0.] and min(powers[:4])>0. and max(powers)<DRY-.001,
            'Expected filtered, unresolved and disabled controls within BRDF range')
    steps = [[band[1:]]*N for band in BANDS for _ in range(N)]
    probes = []
    def draw(seconds,speed=1,rotated=False,seam=False):
        rotation = rotate_angles(*((.85,-.34,.57) if rotated else (0.,0.,0.)))
        # Both cameras see the same world locations across two tile seams.
        cx,cz = (-16777216,16777216) if seam else (-16777217,16777215)
        px,pz = (.125,.25) if seam else (.875,.75)
        ox,oz = (-.25,-.5) if seam else (0.,0.)
        # Use dyadic offsets that retain the same coordinates on either
        # side of the anchor seam. Small rounding of the ideal lattice
        # contributes to the measured mean power tolerance.
        axis = [round(i*128/N*65536)/65536-64 for i in range(N)]
        positions = [[(axis[i]+ox,axis[j]+oz,band[0],1.) for i in range(N)]
                     for band in BANDS for j in range(N)]
        image = runner.render('Wind oracle',pairs[speed],N,N*len(bands),
                              [('places',positions,'RGBA32F'),('spans',steps,'RGBA32F')],
                              [('gbufferModelViewInverse','m4',matrix_uniform(rotation)),
                               ('cameraPositionInt','i3',(cx,0,cz)),
                               ('cameraPositionFract','f3',(px,0.,pz)),
                               ('frameTimeCounter','f1',(seconds,))],
                              optional=['frameTimeCounter'] if speed==0 else [])
        peak = residual = balance = 0.
        for k,waves in enumerate(bands):
            slopes = []
            for j in range(k*N,k*N+N):
                for p,r in zip(positions[j],image[j]):
                    require(all(map(math.isfinite,r)) and abs(math.hypot(*r[:3])-1.)<1.e-6
                            and r[3]>=.001,'Invalid wind normal or roughness')
                    x,y,z = (sum(a*b for a,b in zip(row,r[:3])) for row in rotation[:3])
                    require(y>.9,'Wind normal lost its orientation')
                    measured = -x/y,-z/y
                    expected = reference(waves,(cx+px+p[0])%128,(cz+pz+p[1])%128,seconds*speed)
                    peak = max(peak,math.dist(measured,expected))
                    residual = max(residual,abs(r[3]-(DRY-powers[k])))
                    slopes.append(sum(s*s for s in measured))
            balance = max(balance,abs(math.fsum(slopes)/len(slopes)-powers[k]))
        probe = dict(seconds=seconds,speed=speed,rotated=rotated,seam=seam,
                     max_slope_error=peak,max_alpha2_error=residual,max_mean_power_error=balance)
        require(peak<2.e-5 and residual<2.e-9 and balance<1.e-7,'Wind disagreement '+str(probe))
        probes.append(probe)
        return image

    origin = draw(0.)
    for t in (200.,3600.):
        require(origin==draw(t),'Cycle did not return to start')
    require(origin==draw(17.375,0),'Static waves moved')
    moving = draw(17.375)
    require(moving==draw(17.375,seam=True),'Camera anchor seam')
    require(moving!=origin and moving[-2*N:]==origin[-2*N:],'Lost motion or broken controls')
    draw(17.375,rotated=True)
    draw(3599.875,2,rotated=True,seam=True)
    return dict(draws=len(probes),samples_per_draw=N*N*len(bands),probes=probes,
                power_by_band=powers,anchor_exact=True,cycle_exact=True,static_exact=True)


def exercise(runner,tree):
    previous = gpu.SHADERS
    try:
        digest = bind(tree)
        result = run(runner,tree.resolve(strict=True))
        require(bind(tree)==digest,'Wind shader changed')
        result.update(shader_sha256=digest,scope=__doc__)
        return result
    finally:
        bind(previous)
