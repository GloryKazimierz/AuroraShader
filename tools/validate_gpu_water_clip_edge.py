"""Near-plane continuity of the underwater exit path shared by HIGH and ULTRA.

The caller selects the shader tree. No shader patching or file output here.
Each readback is production composite1 with authored screen attachments.
"""
import math

from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import render_resolve
from validate_water_depth import inverse_matrix, perspective_matrix
from validate_water_waves import f32

W, H = 65, 49
FAR = 128.0
NATIVE = (.0625, .125, .25, .625)
CEILING = (.625, .25, .125)
OPTIONS = dict(WATER_OPTICS=1, WATER_UNDERWATER=1, WATER_SCREEN_REFLECTIONS=1,
               WATER_REFLECTION_STEPS=64, WATER_TRACE_TILES=0, WATER_REFLECTION_STRENGTH=0.0,
               WATER_FOAM=0, WATER_REFRACTION=0, WATER_CELESTIAL_GLINT=0, WATER_BODY=0,
               WATER_CLARITY=1.0, WATER_NEARCLIP=0)
# Centre follows same-cell transmission. The four other samples cross cells.
PROBES = ((0, 0), (-8, 0), (8, 0), (0, -8), (0, 8))


def _pool(near, immersion):
    # Camera looking straight up. Horizontal exit at y=0 and a constant
    # opaque receiver four metres above it. All samples use the SAME native
    # colour even after clipping. A change can only come from the resolve.
    projection = tuple(tuple(map(f32, row))
                       for row in perspective_matrix(90., W/H, near, FAR))
    inverse = inverse_matrix(projection)
    model = ((1., 0., 0., 0.), (0., 0., -1., 0.), (0., 1., 0., 0.), (0., 0., 0., 1.))
    up = (0., 0., -1.)
    # Independent OpenGL window-depth equation. Clip before packing MRTs.
    def depth(z):
        return f32(FAR/(FAR-near) * (1.-near/z))

    visible = immersion >= near
    front, back = depth(immersion), depth(4. + immersion)
    require((0. <= front < back < 1.) == visible, "Unexpected projection")
    values = dict(colortex0=NATIVE, colortex5=CEILING+(1.,),
                  colortex6=(back, 0., 0., 1.),
                  colortex7=up+(front,) if visible else (0.,)*4,
                  colortex8=(1./255., 0., 1., 1./255.) if visible else (0.,)*4,
                  colortex9=(0., 0., 0., 1.),
                  depthtex0=(front if visible else back, 0., 0., 1.),
                  depthtex1=(back, 0., 0., 1.))
    textures = {k: [[v]*W for _ in range(H)] for k, v in values.items()}
    uniforms = [
        ("gbufferProjection", "m4", matrix_uniform(projection)),
        ("gbufferProjectionInverse", "m4", matrix_uniform(inverse)),
        ("gbufferModelViewInverse", "m4", matrix_uniform(model)),
        ("upPosition", "f3", up), ("sunPosition", "f3", up), ("shadowLightPosition", "f3", up),
        ("fogColor", "f3", (.04, .15, .2)), ("hasSkylight", "i1", (1,)),
        ("hasCeiling", "i1", (0,)), ("isEyeInWater", "i1", (1,)),
        ("blindness", "f1", (0.,)), ("darknessFactor", "f1", (0.,)),
        ("rainStrength", "f1", (0.,)), ("eyeBrightnessSmooth", "i2", (240, 240)),
        ("cameraPositionInt", "i3", (0, 63, 4)),
        ("cameraPositionFract", "f3", (0., 1.-immersion, 0.))]
    return dict(width=W, height=H, textures=textures, uniforms=uniforms)


def _full_transmission(immersion, dx, dy):
    # Independent FP64 reference. For a vertical 90-degree FOV, one pixel
    # is 2/H in the z=-1 plane. Only transport uses radial distance. Clipping
    # depends on axial distance, which is identical across this whole plane.
    slope = 2.*math.hypot(dx, dy)/H
    theta = math.atan(slope)
    eta = 1.333
    sin_beta = eta*math.sin(theta)
    require(sin_beta < 1., "Probe has no allowed transmission")
    beta = math.asin(sin_beta)
    reach = (slope*immersion + 3.99*math.tan(beta))/(4.+immersion)
    require(reach*H/2 < H/2-8., "Receiver inside screen-edge fade")
    path = immersion/math.cos(theta)
    result = []
    for channel, absorption, scatter in zip(CEILING, (.18, .055, .025), (.012, .020, .025)):
        extinction = absorption + scatter
        beer = math.exp(-path * extinction)
        result.append(channel * eta**2 * (beer + (1.-beer)*.25*scatter/extinction))
    return result


def _native(frame, label):
    require(all(pixel == NATIVE for row in frame for pixel in row), "Bypass leaked: " + label)


def clip_tests(runner, baseline=False):
    """16 camera positions + 3 bypass draws. Return JSON-safe linear measurements."""
    cases = []
    for near in (.05, .07):
        # Two samples 0.2 mm apart straddle the clipping plane. Remaining
        # samples include the plateau, midpoint and both quarters of the band.
        heights = (.03, near-.0001, near+.0001, near*1.0875, near*1.175,
                   near*1.2625, near*1.35, .10)
        rows = []
        for immersion in heights:
            data = _pool(near, immersion)
            frame = render_resolve(runner, data, OPTIONS, label="underwater-clip")
            require(all(p[3] == NATIVE[3] and all(map(math.isfinite, p))
                        for row in frame for p in row), "Bad raw alpha or non-finite frame")
            if immersion < near:
                _native(frame, "clipped exit")
            t = min(1., max(0., (immersion/near - 1.)/.35))
            beta = float(immersion >= near) if baseline else t*t*(3.-2.*t)
            errors, measured = [], []
            for dx, dy in PROBES:
                actual = frame[H//2+dy][W//2+dx]
                full = _full_transmission(immersion, dx, dy)
                target = [n + beta*(c-n) for n, c in zip(NATIVE, full)]
                errors.append(max(abs(a-b) for a, b in zip(actual, target)))
                measured.append((actual[0]-NATIVE[0])/(full[0]-NATIVE[0]))
            require(max(errors) < 4.e-5,
                    f"Clip oracle near={near} immersion={immersion} errors={errors} weights={measured}")
            rows.append(dict(immersion_m=immersion, expected_weight=beta,
                             measured_weight=measured[0], max_oblique_weight_error=max(
                                 abs(v-beta) for v in measured[1:]),
                             center_rgb=list(frame[H//2][W//2][:3]), max_rgb_error=max(errors)))
        delta = max(abs(a-b) for a, b in zip(rows[1]["center_rgb"], rows[2]["center_rgb"]))
        require(delta > 1. if baseline else delta < .0002, f"Unexpected 0.2mm clip jump: {delta}")
        cases.append(dict(near_m=near, peak_channel_jump_0p2mm=delta, rows=rows))

    data = _pool(.05, .05875)
    for key in ("WATER_UNDERWATER", "WATER_SCREEN_REFLECTIONS"):
        _native(render_resolve(runner, data, dict(OPTIONS, **{key: 0}), label="clip-off"), key)
    data["textures"]["colortex8"] = [[(1., 0., 1., 1./255.)]*W for _ in range(H)]
    _native(render_resolve(runner, data, OPTIONS, label="clip-overlay"), "late transparent blocker")
    return dict(baseline=baseline, draws=19, cases=cases, probes_per_frame=len(PROBES),
                max_rgb_error=max(row["max_rgb_error"] for case in cases for row in case["rows"]),
                controls=["clipped", "underwater-off", "trace-off", "overlay"],
                scope="Synthetic composite1 underwater transmission, fixed native RGB, reflection strength zero")


def reflection_checks(scene, before, after):
    """Compare only rays above the critical angle, with the same authored background."""
    active = transition = plateau = 0
    maximum = 0.
    for y,row in enumerate(scene['front']):
        for x,p in enumerate(row):
            native = scene['textures']['colortex0'][y][x]
            a,b = before[y][x],after[y][x]
            require(a[3]==b[3]==native[3], 'Clip transition changed alpha')
            require(all(map(math.isfinite,a+b)), 'Nonfinite frame')
            if p is None:
                require(a==b==native, 'No exit at this pixel')
                continue
            cosine = sum(i*j for i,j in zip(scene['up'],scene['rays'][y][x]))
            if 1.333**2*(1.-cosine**2)<1.0001:
                continue
            if a==native:
                require(b==native, 'Created an unsupported TIR path')
                continue
            active += 1
            # This fixture uses a 5 cm near plane. Its view positions are
            # ray/plane intersections from the CPU, independent of depth decoding.
            t = min(1.,max(0.,(-p[2]-.05)/.0175))
            weight = t*t*(3.-2.*t)
            transition += .01 < weight < .99
            plateau += t == 1.
            error = max(abs(q-(n+weight*(v-n))) for n,v,q in zip(native,a,b))
            maximum = max(maximum,error)
            require(error<2e-5,'Incorrect TIR coverage')
            if t==1.:
                require(a==b,'Changed a fully visible TIR sample')
    return dict(active=active,transition=transition,plateau=plateau,max_error=maximum)


def pool_sequence(runner, reference, candidate):
    from render_water_shore_breakup import bind
    from validate_gpu_water_underwater import finite_pool_scene
    records = {}
    for name,tree in (('before',reference),('after',candidate)):
        digest = bind(tree)
        result = clip_tests(runner,baseline=name=='before')
        records[name] = dict(digest=digest,transmission=result)
        print(name,digest,[case['peak_channel_jump_0p2mm'] for case in result['cases']],flush=True)
    options = dict(OPTIONS,WATER_REFLECTION_STRENGTH=1.,WATER_REFLECTION_STEPS=128)
    rows = []
    for pitch,depth in ((-5.,.04),(-5.,.03),(-20.,.028),(-30.,.032),(-10.,.017)):
        scene = finite_pool_scene(96,64,pitch=pitch,eye_height=-depth)
        frames = []
        for tree in (reference,candidate):
            bind(tree)
            frames.append(render_resolve(runner,scene,options))
        stats = reflection_checks(scene,*frames)
        rows.append(dict(pitch=pitch,depth_m=depth,**stats))
    require(sum(r['transition'] for r in rows)>500 and sum(r['plateau'] for r in rows)>100,
            'Insufficient partially clipped or plateau TIR coverage')
    records['internal_reflection'] = rows
    return records


def main(sequence=None):
    import argparse
    import json
    from pathlib import Path
    import shutil
    import tempfile
    from render_water_shore_sequence import Sequence
    import validate_gpu as gpu
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    tree = gpu.SHADERS
    digest = gpu.shader_digest()
    require(not args.report.exists() and tree not in args.report.resolve().parents,'Use a fresh output')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-clip-') as tmp:
        with (sequence or Sequence)(Path(tmp),args.cxx) as runner:
            data = pool_sequence(runner,args.baseline,tree)
    require(data['before']['digest']!=data['after']['digest']==digest==gpu.shader_digest(),
            'Unexpected shader versions')
    data.update(ok=True, scope=__doc__, shader_sha256=digest, graphics=runner.gl)
    with args.report.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
