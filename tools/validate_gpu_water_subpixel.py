"""Check small camera rotations across a refracted pixel boundary on a flat two-metre pool.

Use --baseline <previous shaders directory> for the nearest-texel revision, --shaders
<current shaders directory> for the candidate. --baseline-only only reproduces the old defect.
"""
import argparse
from contextlib import nullcontext
import json
import math
import shutil
from pathlib import Path
import tempfile

import validate_gpu as gpu
from render_water_bench import dot, unit
from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_water_refraction import OPTIONS, outer_confidence, refract, resolve, water_index_iapws
from validate_gpu_water_transport import analytical_transport, slab_scene

W, H = 48, 32
PITCHES = tuple(round(60.76+.09*i, 2) for i in range(11))
PROBES = {17: 'vertical_edge', 22: 'uniform_share', 25: 'split_share', 31: 'corner'}
ROW = 16


def pool(pitch):
    scene = slab_scene(W, H, 2., pitch, block=.5, sun_cosine=.4)
    # World-anchored, unfiltered albedo steps on one perfectly flat opaque bed.
    # Keep the geometry, capture record, native alpha and depth quantization intact.
    tex = scene['textures']
    for y, row in enumerate(scene['back']):
        for x, point in enumerate(row):
            wx, wz = point[0], dot(point, scene['model'][2])
            light_band = wz > -3.075
            if wx < -.75:
                light_band = wx > -1.17
            elif wx > .75:
                light_band ^= wx > 1.37
            rgb = (1., .75, .5) if light_band else (.03125, .0625, .125)
            q = .5 if wx < 0 else float(light_band)
            tex['colortex5'][y][x] = rgb+(1.,)
            tex['colortex9'][y][x] = (q, 0., 0., 1.)
            native = tex['colortex0'][y][x]
            tex['colortex0'][y][x] = tuple(.55*a+.45*b for a,b in zip((.045,.11,.13),rgb))+(native[3],)
    return scene


def strict_pool(scene):
    # A row of omitted normals four rows away invalidates every starting tile.
    # The actual refracted segment and its 3x3 inspection stay within rows 13..17.
    normal = tuple(.5+.5*v for v in scene['up'])+(1.,)
    normals = [[normal]*W for _ in range(H)]
    normals[20] = [(0.,0.,0.,0.)]*W
    return dict(scene, textures=dict(scene['textures'], colortex1=normals))


def trace(scene, x, index):
    """Intersect Snell's ray with the authored bed and transport each tap before interpolation."""
    front, up = scene['front'][ROW][x], scene['up']
    ray = refract(unit(front), up, 1., index)
    travel = (-6.-dot(front,up))/dot(ray,up)
    point = tuple(a+b*travel for a,b in zip(front,ray))
    projection = next(v for n,k,v in scene['uniforms'] if n=='gbufferProjection')
    px = W*(.5-.5*projection[0]*point[0]/point[2])
    py = H*(.5-.5*projection[5]*point[1]/point[2])
    require(min(px,py,W-px,H-py)>8. and outer_confidence(scene,x,ROW)==1., 'Unexpected outer fade')
    drop = -travel*dot(ray,up)
    sun = dot(scene['light'],up)
    incoming = drop/math.sqrt(1.-(1.-sun*sun)/(index*index))
    textures = scene['textures']
    levels = textures['colortex8'][ROW][x][1:3]

    def tint(rgb, q):
        return analytical_transport(rgb, q, travel, incoming, *levels, (0.,0.,0.))

    taps = []
    for iy in (math.floor(py-.5),math.floor(py-.5)+1):
        for ix in (math.floor(px-.5),math.floor(px-.5)+1):
            weight = (1.-abs(px-ix-.5))*(1.-abs(py-iy-.5))
            rgb, q = textures['colortex5'][iy][ix][:3], textures['colortex9'][iy][ix][0]
            taps.append((weight,rgb,q,tint(rgb,q)))
    nearest = tint(textures['colortex5'][int(py)][int(px)][:3], textures['colortex9'][int(py)][int(px)][0])
    linear = tuple(sum(w*color[c] for w,_,_,color in taps) for c in range(3))
    # Deliberately incorrect control. A scalar mean of q loses the covariance with color.
    separate = tint(tuple(sum(w*rgb[c] for w,rgb,_,_ in taps) for c in range(3)),
                    sum(w*q for w,_,q,_ in taps))
    return nearest, linear, separate, (px,py)


def peak(a, b):
    return max(abs(x-y) for x,y in zip(a,b))


def check(r, roots):
    history = {}
    off_pixels = 0
    for pitch in PITCHES:
        scene = pool(pitch)
        off = None
        for revision, root in roots.items():
            bind(root)
            for mode, strict in ((0,False),(1,False),(2,False),(3,False),(2,True)):
                inputs = strict_pool(scene) if strict else scene
                image = resolve(r, inputs, {'WATER_REFRACTION':mode})
                require(all(a[3]==b[3] and all(map(math.isfinite,a)) for row,ref in
                            zip(image,scene['textures']['colortex0']) for a,b in zip(row,ref)),
                        'Non-finite output or alpha mismatch')
                if mode==0:
                    if off is not None:
                        require(image==off,'Off path changed')
                        off_pixels += W*H
                    off = image
                    continue
                indices = [water_index_iapws(w) for w in (.65,.55,.45)] if mode==3 else [1.333]*3
                for x, name in PROBES.items():
                    rays = [trace(scene,x,index) for index in indices]
                    nearest, filtered, separate = [tuple(ray[j][i] for i,ray in enumerate(rays)) for j in range(3)]
                    observed = image[ROW][x][:3]
                    expected = nearest if revision=='baseline' else filtered
                    error = peak(observed,expected)
                    require(error < .00035, f'Oracle mismatch {revision} {mode} {name} {pitch} {error} {observed} {expected}')
                    key = (revision,mode,strict,name)
                    history.setdefault(key,[]).append((observed,error,peak(filtered,separate),
                                                       peak(observed,filtered),rays[1][3]))
        print('pitch',pitch,flush=True)

    summaries = []
    for (revision,mode,strict,name), samples in history.items():
        jumps = [peak(a[0],b[0]) for a,b in zip(samples,samples[1:])]
        steps = [math.dist(a[4],b[4]) for a,b in zip(samples,samples[1:])]
        if name in ('uniform_share','split_share'):
            require(samples[0][4][1]<15.<samples[-1][4][1] and max(steps)<.005, 'Did not straddle boundary')
            if revision=='baseline':
                require(max(jumps)>.29, 'Nearest-texel jump missing')
            else:
                require(max(jumps)<.006, 'Camera turn still pops')
        if name=='split_share':
            require(min(s[2] for s in samples)>.04,'Negative control did not distinguish mixed lighting')
        summaries.append(dict(revision=revision, mode=mode, strict=strict, probe=name,
            peak_rgb_step=max(jumps), peak_green_texel_step=max(steps), peak_expected_error=max(s[1] for s in samples),
            peak_filtered_error=max(s[3] for s in samples), min_separate_q_error=min(s[2] for s in samples),
            green_endpoints=[samples[0][4],samples[-1][4]], red_channel=[s[0][0] for s in samples]))
    return dict(cases=summaries, alpha_exact=True, off_pixels_exact=off_pixels,
                comparisons=sum(map(len,history.values())))


def main(sequence=gpu.Runner):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', required=True, type=Path)
    p.add_argument('--baseline-only', action='store_true')
    p.add_argument('--shaders', default=gpu.SHADERS, type=Path)
    p.add_argument('--report', required=True, type=Path)
    p.add_argument('--cxx', default=shutil.which('g++'))
    args = p.parse_args()
    roots = dict(baseline=args.baseline.resolve(strict=True))
    if not args.baseline_only:
        roots['candidate'] = args.shaders.resolve(strict=True)
    path = args.report.resolve()
    require(path.parent.is_dir() and path.suffix=='.json' and not path.exists()
            and all(root not in path.parents for root in roots.values()), 'Need fresh report outside shader trees')
    digests = {k:bind(v) for k,v in roots.items()}
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='water-subpixel-') as tmp:
        r = sequence(Path(tmp),args.cxx)
        with (r if hasattr(r,'__enter__') else nullcontext(r)):
            report = check(r,roots)
    require(digests=={k:bind(v) for k,v in roots.items()}, 'Shader tree changed')
    report.update(ok=True, gl=r.gl, shader_sha256=digests, viewport=[W,H], pitches=PITCHES,
                  probes=PROBES, row=ROW, options=OPTIONS, baseline_only=args.baseline_only,
                  scope='Synthetic flat two-metre pool with fixed world-space steps, rotating camera, '
                        'production planar tile pass and composite1. Modes 1, 2 and RGB planar 3. '
                        'Mode 2 also runs with missing bed normals on row 20 to force marching. Linear RGBA32F readback. '
                        'No game, final display, frame history or timing test.')
    with path.open('x', encoding='utf8', newline='\n') as out:
        out.write(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__=='__main__':
    main()
