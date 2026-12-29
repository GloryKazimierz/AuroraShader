"""Grazing highlights in native composite1 and final on synthetic water records.

Take a narrow perspective crop near the optical axis. Each central-row
pixel represents a different captured shading normal on the same surface.
The sweep isolates viewer-side masking from camera motion and cloud changes.
No live world, wave simulation, bloom or temporal accumulation is sampled.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform, rotation_inverse
from validate_gpu_water_transport import FORMATS, slab_scene
from validate_water_depth import inverse_matrix, perspective_matrix, project_view

# A 0.0002 increment in the normal's Z component is about .011 degrees.
# Also sample immediately to either side of the BRDF's epsilon.
Q = sorted([i/5000. for i in range(-5,301)] + [-.00002,.00002,.0001])
# Keep measured samples away from the two-pixel screen-border confidence
# ramp in resolveWaterOptics. The padding is drawn and never scored.
PAD = 4
INPUT_Q = [Q[0]]*PAD+Q+[Q[-1]]*PAD
W, H = len(INPUT_Q), 7
SWEEPS = ((1.5,3.,False), (2.3,4.,False), (3.,3.,False), (2.3,4.,True))
OPTIONS = dict(WATER_OPTICS=1, WATER_WAVES=1, WATER_WAVE_STRENGTH=.6,
               WATER_SURFACE_DETAIL=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True,
               WATER_SCREEN_REFLECTIONS=0, WATER_REFLECTION_STRENGTH=0.,
               WATER_FOAM=0, SHADOWS_ENABLED=False, FOG_ENABLED=0,
               WATER_IMPACT_RIPPLES=0, WATER_REFLECTED_CLOUDS=0)


def fixture(pitch, altitude, fft):
    scene = slab_scene(W,H,depth=2.,pitch=65.)
    raw = scene['textures']
    # A narrow crop keeps N.V within roundoff of the prescribed q at every
    # sample. The central ray hits water eight blocks ahead. Reproject the
    # horizontal surface and its bed, including all three rejection rows.
    crop = perspective_matrix(.0005, W/H, .05, 128.)
    model = rotation_inverse(-math.radians(pitch))
    up = model[1][:3]
    a = math.radians(pitch+altitude)
    light = (0., math.sin(a), -math.cos(a))
    for j in range(H):
        y = (2.*(j+.5)/H-1.)/crop[1][1]
        for i,q in enumerate(INPUT_Q):
            x = (2.*(i+.5)/W-1.)/crop[0][0]
            def depth(drop):
                t = (8.*up[2]+drop)/(up[2]-y*up[1])
                return project_view((x*t,y*t,-t),crop)[1]
            # The stock slab has a checkerboard bed. Keep its alpha pattern
            # but flatten the radiance or it leaks through the nonlinear final.
            raw['colortex5'][j][i] = (.6,.4,.2,1.)
            native = raw['colortex0'][j][i]
            raw['colortex0'][j][i] = (.29475,.2405,.1615,native[3])
            z, bed = depth(0.), depth(1.)
            n = (0.,math.sqrt(1.-q*q),q) if j==H//2 else up
            raw['colortex7'][j][i] = n+(z,)
            raw['depthtex0'][j][i] = (z-.01 if j==2 else z,0.,0.,1.)
            raw['depthtex1'][j][i] = raw['colortex6'][j][i] = (bed,0.,0.,1.)
            if j==0:
                raw['colortex8'][j][i] = (1.,0.,1.,0.)  # wrong layer
            elif j==1:
                raw['colortex8'][j][i] = (1./255.,0.,0.,0.)  # cave
    uniforms = {n:(n,k,v) for n,k,v in scene['uniforms']}
    for n,m in [('gbufferProjection',crop), ('gbufferProjectionInverse',inverse_matrix(crop)),
                ('gbufferModelViewInverse',model)]:
        uniforms[n] = (n,'m4',matrix_uniform(m))
    for name,values in [('upPosition',up),('sunPosition',light),('shadowLightPosition',light)]:
        uniforms[name] = (name,'f3',values)
    uniforms['moonPhase'] = ('moonPhase','i1',(0,))
    uniforms['frameTimeCounter'] = ('frameTimeCounter','f1',(17.,))
    textures = [(name,img,FORMATS[name]) for name,img in raw.items()]
    if fft:
        moments = [[(0.,)*4]*3 for _ in range(66)]
        moments[64] = [(.001,.0002,.0002,.00004),(.0006,.0001,.0001,.00002),
                       (.00025,.000004,.000004,.00000005)]
        moments[65][0] = (17.,0.,1.,0.)
        textures.append(('waterFftMomentSampler',moments,'RGBA32F'))
    return textures,uniforms


def measure(pixels):
    return dict(edge=pixels[Q.index(.00002)], at_0002=pixels[Q.index(.0002)],
                at_001=pixels[Q.index(.001)], at_01=pixels[Q.index(.01)],
                peak=max(pixels), peak_step=max(abs(v-u) for u,v in zip(pixels,pixels[1:])),
                samples={str(q):v for q,v in zip(Q,pixels)
                         if q in (-.00002,0.,.00002,.0001,.0002,.0004,.0006,.0008)
                         or (q>0 and abs(q*1000.-round(q*1000.))<1e-8)})


def read_row(off,on,j):
    return [max(abs(b[k]-a[k]) for k in range(3)) for a,b in zip(off[j],on[j])][PAD:-PAD]


def probe(runner,tree):
    digest = bind(tree)
    rows, panels = [], []
    pairs = {}
    for fft in (False,True):
        opts = dict(OPTIONS,WATER_FFT=int(fft),IRIS_FEATURE_COMPUTE_SHADERS=fft,
                    IRIS_FEATURE_CUSTOM_IMAGES=fft)
        pairs[fft] = [runner.pair('composite1',dict(opts,WATER_CELESTIAL_GLINT=s)) for s in (0,1)]
    for pitch,altitude,fft in SWEEPS:
        textures,u = fixture(pitch,altitude,fft)
        images = []
        for enabled,pair in enumerate(pairs[fft]):
            optional = set(u)|{t[0] for t in textures}
            if enabled:
                optional -= {'colortex7','colortex8','depthtex0','shadowLightPosition',
                             'gbufferProjectionInverse','gbufferModelViewInverse','waterFftMomentSampler'}
            img = runner.render('Grazing water',pair,W,H,textures,list(u.values()),optional=optional)
            require(all(math.isfinite(v) for row in img for pixel in row for v in pixel),'Nonfinite water')
            images.append(img)
        off,on = images
        require(all(a[3]==b[3] for arow,brow in zip(off,on)
                    for a,b in zip(arow,brow)), 'Highlight changed alpha')
        require(off[:3]==on[:3], 'Invalid layer, cave or stale depth leaked a glint')
        values = read_row(off,on,H//2)
        require(all(v==0. for q,v in zip(Q,values) if q<=0.), 'Backfaces received a glint')
        flat = read_row(off,on,H//2+1)
        require(min(flat)>.01 and max(values)>.01, 'Positive controls missing')
        indices = [i for i,q in enumerate(Q) if q>=.055]
        def signature(pixels):
            return hashlib.sha256(b''.join(struct.pack('<4f',*p) for r in pixels for p in r)).hexdigest()
        data = dict(pitch_deg=pitch, altitude_deg=altitude, fft=fft,
                    flat_peak=max(flat),linear_rgb_delta=measure(values),
                    off_sha256=signature(off), flat_sha256=signature(on[H//2+1:]),
                    front_sha256=signature([[on[H//2][i+PAD] for i in indices]]))
        rows.append(data)
        panels += [off[H//2],on[H//2]]
    # Feed the exact linear reads through the pack's final display transform.
    display = runner.render('Grazing display',runner.pair('final'),W,len(panels),
                            [('colortex0',panels,'RGBA32F')])
    require(all(math.isfinite(v) for row in display for pixel in row for v in pixel),'Nonfinite display')
    for i,r in enumerate(rows):
        values = read_row(display[2*i:2*i+1],display[2*i+1:2*i+2],0)
        r['display_rgb_delta'] = measure(values)
        row = display[2*i][PAD:-PAD]
        variation = max(max(p[c] for p in row)-min(p[c] for p in row) for c in range(3))
        r['background_range'] = variation
        require(variation < .002, 'Background variation interferes with the display sweep '+str((pitch,fft,variation)))
        r['display_edge_curve'] = [[q,v] for q,v in zip(Q,values) if -.0006 <= q <= .006]
        print(digest[:7],r['pitch_deg'],r['fft'], 'edge, step, peak, flat, display edge, step',
              *(round(r['linear_rgb_delta'][key],7) for key in ('edge','peak_step','peak')),
              round(r['flat_peak'],7), round(values[Q.index(.00002)],7),
              round(r['display_rgb_delta']['peak_step'],7),flush=True)
    require(gpu.shader_digest()==digest,'Shader changed during run')
    return dict(shader_sha256=digest, sweeps=rows, exact_alpha=True, rejected_backfaces=True,
                rejected_caves=True, rejected_wrong_owner=True, rejected_stale_depth=True)


def compare(old,new):
    require(old['shader_sha256']!=new['shader_sha256'], 'Two distinct shader trees required')
    for a,b in zip(old['sweeps'],new['sweeps']):
        for key in ('pitch_deg','altitude_deg','fft','off_sha256','front_sha256','flat_sha256'):
            require(a[key]==b[key], 'Changed control '+key)
        x,y = a['linear_rgb_delta'], b['linear_rgb_delta']
        require(x['edge']>.5*x['peak'], 'Baseline cliff not reproduced')
        require(y['peak']>=.8*x['peak'], 'Lost more than 20% of the reference HDR peak')
        require(y['edge']<x['edge']*.001 and y['peak_step']<x['peak_step']*.1,
                'Grazing HDR step remained too large')
        p,q = a['display_rgb_delta'], b['display_rgb_delta']
        require(p['edge']>.1 and q['edge']<.01 and q['peak_step']<.5*p['peak_step'],
                'Grazing display step still visible at original scale')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    output = args.report.resolve()
    require(args.cxx and output.parent.exists() and not output.exists() and
            all(t.resolve() not in output.parents for t in [args.shaders,args.baseline] if t),
            'Need MinGW g++ and a fresh report outside the shader tree')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='grazing-') as path:
        with Sequence(Path(path),args.cxx) as runner:
            old = probe(runner,args.baseline) if args.baseline else None
            new = probe(runner,args.shaders)
            if old:
                compare(old,new)
    result = dict(ok=True,scope=__doc__,shader_sha256=new['shader_sha256'],graphics=runner.gl,
                  options=OPTIONS,q_samples=len(Q),normal_z_step=.0002, uniform_bed=True, padding=PAD,crop_vertical_fov_deg=.0005,
                  metric='Maximum absolute RGB difference between glint on and off. '
                         'Q is the normal Z component and approximates dot(normal,view) on the center row.',
                  before=old, after=new)
    gpu.write_text(output,json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
