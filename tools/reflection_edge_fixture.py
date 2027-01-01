"""Measure a reflection moving parallel to a paired depth boundary.

These synthetic sweeps begin at accepted hit positions. A second pass
replaces only the adjacent occluder with clear sky at exactly the same
coordinates. Neither the visibility traversal nor game FPS is measured.
"""
import math

import compile_glsl as glsl
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_silhouette as silhouette
from validate_water_waves import f32

POSITIVE = ('near', 'far', 'near-oblique', 'far-oblique')
NEGATIVE = ('two-steps', 'two-unequal', 'corner', 'crease', 'no-payload',
            'depth-mismatch', 'opaque-share', 'semi-transparent', 'bad-center',
            'bad-inward', 'bad-tangent', 'bad-near-depth')


def _record(kind, along, across, projection, sky):
    # Reuse the established HDR step and its inward green contaminant.
    # Along the intact row radiance changes at the integer boundary.
    # Rows to either side never contribute, even at a nonzero offset.
    def paired(meters, rgb):
        z = f32(.5 + .5*(-projection[2][2] + projection[2][3]/meters))
        return rgb+(1.,), z, z, .5

    if across > 0:
        if sky and kind in POSITIVE:
            return (0.,)*4, 1., 1., -1.
        if kind in ('no-payload', 'depth-mismatch', 'opaque-share', 'semi-transparent'):
            return silhouette.record(kind, along, across, projection)
        meters = 13. if kind.startswith('far') else 5.
        if kind in ('two-steps', 'two-unequal'):
            meters = 8. if kind=='two-steps' else 14.
        return paired(meters, (0., 32., 16.))
    if across < 0:
        if kind in ('two-steps', 'two-unequal'):
            return paired(8. if kind=='two-steps' else 12., (0., 32., 0.))
        if kind == 'bad-near-depth':
            rgb,z,_,share = paired(10., (0.,32.,0.))
            return rgb,z,z-.05,share
    return silhouette.record('depth-step' if kind=='corner' else kind, along, across, projection)


def fixture(sky):
    n = silhouette.SIDE
    projection = tuple(tuple(map(f32,row)) for row in silhouette.perspective_matrix(70.,1.,.05,128.))
    inverse = tuple(tuple(map(f32,row)) for row in silhouette.inverse_matrix(projection))
    matrices = [('gbufferProjection','m4',silhouette.matrix_uniform(projection)),
                ('gbufferProjectionInverse','m4',silhouette.matrix_uniform(inverse))]
    sources = [[[(0.,)*4]*n for _ in range(n)] for _ in range(4)]
    labels,queries,truth = [],[],[]
    tiles = iter((x,y) for y in range(1,silhouette.GRID-1) for x in range(1,silhouette.GRID-1))
    for kind in POSITIVE+NEGATIVE:
        for edge in silhouette.EDGES:
            tx,ty = next(tiles)
            horizontal = edge in ('bottom','top')
            sign = -1 if edge in ('left','bottom') else 1
            a,b = (tx,ty) if horizontal else (ty,tx)
            a,b = (p*silhouette.TILE+silhouette.TILE//2 for p in (a,b))
            for i in range(-3,3):
                for j in range(-2,3):
                    pos = (a+i,b+sign*j)
                    x,y = pos if horizontal else pos[::-1]
                    for k,v in enumerate(_record(kind,i,j,projection,sky)):
                        sources[k][y][x] = v if k==0 else (v,0.,0.,1.)
            for offset in silhouette.OFFSETS:
                row,expected = [],[]
                for f in range(silhouette.FRAMES):
                    along = f32(a+.45*math.sin(math.tau*(f+.3)/32.))
                    xy = (along,b+.5+sign*offset)
                    row.append((xy if horizontal else xy[::-1])+(0.,1.))
                    # Unit box integral of the step and nearest-pixel control.
                    expected.append((along-a+.5, float(along>=a)))
                labels.append((kind,edge,offset))
                queries.append(row)
                truth.append(expected)
    textures = [(name,img,fmt) for (name,fmt),img in zip(
        [('colortex5','RGBA16F'),('colortex6','R32F'),('depthtex1','R32F'),('colortex9','R16F')],sources)]
    return textures+[('queries',queries,'RGBA32F')], matrices, labels, truth


def _measure(runner, tree, inputs, baseline):
    digest = bind(tree)
    wrapper = ('#version 330 compatibility\n'+
               glsl.expand(glsl.SHADERS/'lib/water_reflection_filter.glsl')+silhouette.QUERY)
    pair = runner.pair('composite1',wrapper=wrapper)
    samples = []
    for textures,matrices,labels,truth in inputs:
        image = runner.render('Paired reflection edge',pair,silhouette.FRAMES,len(labels),textures,matrices)
        require(len(image)==len(labels) and all(len(row)==silhouette.FRAMES for row in image),
                'Incomplete reflection sweep')
        samples.append(image)
    paired,clear = samples
    cases = []
    rejected = 0
    for (kind,edge,offset),row,sky,expected in zip(labels,paired,clear,truth):
        label = str((kind,edge,offset))
        require(all(p[3]==1. and all(map(math.isfinite,p)) for pixels in (row,sky) for p in pixels),
                'Invalid edge reconstruction '+label)
        nearest = [tuple(v*f for v in silhouette.BRIGHT) for _,f in expected]
        same = all(p[:3]==q for p,q in zip(row,nearest))
        if kind in NEGATIVE:
            require(same and row==sky,'Rejected edge mixed colors '+label)
            rejected += len(row)
            continue
        ideal = [tuple(v*f for v in silhouette.BRIGHT) for f,_ in expected]
        def max_error(left,right):
            return max(abs(p[k]-q[k]) for p,q in zip(left,right) for k in range(3))
        sky_error = max_error(sky,ideal)
        error = max_error(row,ideal)
        difference = max_error(row,sky)
        rms = math.sqrt(sum((p[0]-q[0])**2 for p,q in zip(row,ideal))/len(row))
        peak = max(abs(a[0]-b[0]) for a,b in zip(row,row[1:]))
        require(sky_error<.0002,'Cleared silhouette lost interpolation '+label)
        if baseline:
            require(same and peak==8. and difference>3.,'Missing baseline jump '+label)
        else:
            require(error<.0002 and difference<.0002 and peak<.71,'Unstable parallel edge '+label)
        cases.append(dict(kind=kind,edge=edge,offset=offset,peak_red_step=peak,rms_red=rms,
                          max_rgb_error=error,max_sky_error=sky_error,max_sky_switch=difference))
    n = len(silhouette.EDGES)*len(silhouette.OFFSETS)
    require(len(cases)==n*len(POSITIVE) and rejected==n*len(NEGATIVE)*silhouette.FRAMES,
            'Missing sweep or rejection controls')
    summary = dict(peak_red_step=max(c['peak_red_step'] for c in cases),
                   rms_red=math.sqrt(sum(c['rms_red']**2 for c in cases)/len(cases)),
                   max_rgb_error=max(c['max_rgb_error'] for c in cases),
                   max_sky_switch=max(c['max_sky_switch'] for c in cases),
                   max_sky_error=max(c['max_sky_error'] for c in cases))
    require(gpu.shader_digest()==digest,'Shader tree changed during measurement')
    print('Baseline' if baseline else 'Candidate',summary,rejected,flush=True)
    return dict(shader_sha256=digest,summary=summary,eligible_queries=len(cases)*silhouette.FRAMES,
                exact_rejections=rejected,cases=cases)


def run(runner, baseline, candidate):
    original = gpu.SHADERS
    try:
        inputs = fixture(False),fixture(True)
        before = _measure(runner,baseline,inputs,True)
        after = _measure(runner,candidate,inputs,False)
        require(before['shader_sha256']!=after['shader_sha256'],'Compare distinct shader trees')
        return dict(ok=True,scope=__doc__,graphics=runner.gl,baseline_sha256=before['shader_sha256'],
                    shader_sha256=after['shader_sha256'],atlas_size=silhouette.SIDE,
                    frames_per_series=silhouette.FRAMES,cross_offsets_px=silhouette.OFFSETS,
                    opaque_depth_m=[5.,13.],central_depth_m=10.,bright=silhouette.BRIGHT,
                    reference='Analytic parallel box integral and paired-to-sky switch at identical coordinates',
                    rejection_controls=NEGATIVE,before=before,after=after)
    finally:
        bind(original)
