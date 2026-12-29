"""Aim strict production refraction rays at a nearly edge-on receiver.

A 3x3 patch can lie inside a 2 mm plane tolerance even with a one-metre
depth step at one sample. Verify that the ray still hits, but incompatible
colors and sun fractions stay separate. Synthetic inputs, no game or Iris.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as glsl
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_refraction import HEADER
from validate_gpu_water_ssr_limits import AXES, grid, projection
from validate_water_waves import f32

SIZE = 51
VIEWS = ((1080, 70), (2160, 70), (2160, 45))
DIRECTIONS = AXES + ((1, 1), (-1, 1), (1, -1), (-1, -1))
OFFSETS = (.05, .15, .24, .33, .40)
BASE = (.25, .5, .75, 1.)
LAMP = (8., 2., .5, 1.)
MAIN = """
uniform sampler2D queries;
layout(location=0) out vec4 result;
void main() {
    vec3 query = texelFetch(queries,ivec2(gl_FragCoord.xy),0).xyz;
    ivec2 size = textureSize(colortex7,0), pixel = ivec2(floor(query.xy));
    vec2 uv = (vec2(pixel)+.5)/vec2(size);
    float z = texelFetch(colortex7,pixel,0).a;
    vec4 front = gbufferProjectionInverse * vec4(uv*2.-1.,2.*z-1.,1.);
    vec3 source = front.xyz/front.w;
    vec3 ray = (gbufferProjectionInverse * vec4(query.xy*2./vec2(size)-1.,0.,1.)).xyz;
    // Invert Snell at a known target. The production trace must independently
    // recover it by marching, 3x3 inspection and endpoint refinement.
    vec3 toward = normalize(ray*(query.z/-ray.z)-source);
    vec3 normal = normalize(normalize(source)/1.333-toward);
    WaterRefractionHit hit;
    bool ok = traceWaterRefraction(source,vec3(0,0,1),normal,1.,1.333,128,hit);
    vec2 actual;
    result = vec4(-1.-float(hit.reason));
    if (!ok || hit.steps < 2 || hit.confidence < .999 || any(notEqual(hit.pixel,pixel))
        || !waterRefractProject(hit.position,size,actual)
        || distance(actual,query.xy) > .0005) return;
    vec2 offset = abs(actual-(vec2(pixel)+.5));
    float weight = max(offset.x,offset.y);
    if (all(greaterThan(abs(query.xy-(vec2(pixel)+.5)),vec2(.01)))) weight = offset.x*offset.y;
    result = vec4(hit.directRadiance.r,hit.indirectRadiance.g,hit.directShare,weight);
}
"""


def scene(height, fov):
    depth, uniforms = projection(height/(SIZE*math.tan(math.radians(fov)*.5)))

    def window(m):
        return f32(round(depth(m)[0]*16777215.)/16777215.)

    water = window(1.5)
    colors = grid(SIZE, BASE)
    share = grid(SIZE, (.25, 0., 0., 1.))
    bed = grid(SIZE, (window(3.), 0., 0., 1.))
    queries, labels = [], []
    for i, (dx, dy) in enumerate(DIRECTIONS):
        x = 11 + 4*i
        diagonal = bool(dx and dy)
        for planar in (False, True):
            y = 20 if planar else 30
            for u in (-1, 0, 1):
                for v in (-1, 0, 1):
                    # The center is 3 m away, and true depths along the
                    # queried axis are 2, 3 and 6 m. For diagonals both
                    # axes contribute half of the reciprocal-depth slope.
                    slope = (dx*u+dy*v)*(.25 if diagonal else .5)
                    lamp = (u, v) == (dx, dy)
                    z = 5. if lamp and not planar else 3./(1.-slope)
                    bed[y+v][x+u] = (window(z), 0., 0., 1.)
                    if lamp:
                        colors[y+v][x+u] = LAMP
                        share[y+v][x+u] = (1., 0., 0., 1.)
            # The actual production fit uses center, +X and +Y. A positive
            # axial step changes the fitted plane, not the intended offset.
            rate = .4 if not planar and not diagonal and dx+dy == 1 else .5
            for shift in OFFSETS:
                queries.append((x+.5+dx*shift, y+.5+dy*shift, 3./(1.-rate*shift), 0.))
                labels.append((diagonal, planar, shift))
    inputs = [('colortex5', colors, 'RGBA16F'), ('colortex6', bed, 'R32F'),
              ('colortex7', grid(SIZE, (0., 0., 1., water)), 'RGBA32F'),
              ('colortex8', grid(SIZE, (1./255, 0., 1., 0.)), 'RGBA8'),
              ('colortex9', share, 'R16F'), ('depthtex0', grid(SIZE, (water, 0., 0., 1.)), 'R32F'),
              ('depthtex1', bed, 'R32F'), ('queries', [queries], 'RGBA32F')]
    return inputs, uniforms, labels


def measure(runner, tree, old):
    digest = bind(tree)
    src = HEADER.replace('WATER_REFRACTION 1', 'WATER_REFRACTION 2')
    src += glsl.expand(glsl.SHADERS/'lib/water_refraction.glsl') + MAIN
    pair = runner.pair('composite1', wrapper=src)
    rows = []
    for height, fov in VIEWS:
        inputs, uniforms, labels = scene(height, fov)
        values = runner.render('Refraction wall', pair, len(labels), 1, inputs, uniforms)[0]
        require(len(values) == len(labels), 'Incomplete wall readback')
        for diagonal in (False, True):
            errors, leaks, controls = [], [], []
            for i, ((corner, planar, shift), sample) in enumerate(zip(labels, values)):
                if diagonal != corner:
                    continue
                red, green, q, measured = sample
                info = str((height, fov, i, planar, sample))
                require(all(map(math.isfinite, sample)) and abs(measured-shift**(1+int(corner))) < .00055,
                        'Strict ray missed its requested location '+info)
                w = measured if planar or old else 0.
                expected = ((1.-w)*BASE[0]*.25 + w*LAMP[0], (1.-w)*BASE[1]*.75, (1.-w)*.25+w)
                error = max(abs(a-b) for a,b in zip(sample, expected))
                require(error < .0001, 'Wrong direct or indirect light '+info)
                errors.append(error)
                (controls if planar else leaks).append(red-BASE[0]*.25)
            require(len(leaks) == len(controls) == 4*len(OFFSETS), 'Missing wall directions')
            require(max(controls) > 1. and all((v > 0.) if old else (v == 0.) for v in leaks),
                    'Wrong step response')
            rows.append(dict(height=height, fov=fov, diagonal=diagonal, true_plane=len(controls),
                             step=len(leaks), leaks=sum(v>0. for v in leaks),
                             peak_step_excess_direct_red=max(leaks), max_error=max(errors)))
    require(gpu.shader_digest() == digest, 'Shader inputs changed')
    print(digest[:9], 'leaks', sum(r['leaks'] for r in rows), 'max error', max(r['max_error'] for r in rows))
    return dict(shader_sha256=digest, rows=rows)


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    p.add_argument('--baseline', type=Path, help='Four-tap interpolator before the window-depth guard')
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--cxx', default=shutil.which('g++'))
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t.resolve() not in path.parents
            for t in (args.shaders, args.baseline) if t), 'Need new report outside shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='refraction-wall-') as tmp:
        with sequence(Path(tmp), args.cxx) as runner:
            before = measure(runner, args.baseline, True) if args.baseline else None
            after = measure(runner, args.shaders, False)
    report = dict(ok=True, scope=__doc__, shader_sha256=after['shader_sha256'], graphics=runner.gl,
                  views=VIEWS, crop=SIZE, directions=DIRECTIONS, offsets_px=OFFSETS, center_m=3.,
                  lamp_true_m=6., lamp_step_m=5., baseline=before, after=after)
    gpu.write_text(path, json.dumps(report, allow_nan=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
