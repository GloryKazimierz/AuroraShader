"""Measure the waterfall strand filter against a double-precision subpixel integral."""
import argparse
import json
import math
from pathlib import Path
import statistics
import tempfile

from compile_glsl import SHADERS, expand
from validate_gpu import Runner, require, shader_digest

WIDTH, HEIGHT, FRAMES = 32, 24, 4
SPANS = (.005, .02, .035, .06, .12, .25, .5)
# Linear red radiance for unit strand density under the specified white light.
RED_PER_DENSITY = .29 * 2. * .6 * (1. - .02) * .80
MAIN = """
uniform float footprintScale;
void main() {
    const float spans[7] = float[7](0.005, 0.02, 0.035, 0.06, 0.12, 0.25, 0.5);
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    float span = spans[pixel.x / 32];
    int row = pixel.y / 24;
    vec3 sampleDx = row < 4 ? vec3(span, 0.0, 0.0) : vec3(0.0, 0.0, span);
    vec3 sampleDy = vec3(0.0, 0.8 * span, 0.0);
    vec3 p = vec3(13.451, 44.854, -17.547) + float(pixel.x % 32) * sampleDx + float(pixel.y % 24) * sampleDy;
    // Moving up in the continuous field by v*dt yields the next phase of a
    // downward-moving pattern. The full geometry test advances Iris time itself.
    p.y += (2.56 / 30.0) * float(row % 4);
    color = vec4(waterFallingStreaks(vec3(0.0), p, footprintScale * sampleDx, footprintScale * sampleDy,
                 vec2(15.5 / 16.0), vec3(1.0), 1.0), 1.0);
}
"""


def strand_density(x, y, z):
    # Reference is the continuous, unfiltered pattern in world metres at t=0.
    scale = math.tau / 128.
    warp = math.sin(scale * (43*x + 17*y - 31*z))
    packet = .5 + .5 * math.cos(scale * (29*x + 71*y + 37*z))
    broad = (.5 + .5 * math.cos(scale * (301*x + 31*y + 267*z) + 1.45*warp + .2))**3
    fine = (.5 + .5 * math.cos(scale * (523*x - 37*y + 541*z) - 1.2*warp + 1.84))**3
    return .68 * broad * packet + .32 * fine * (1. - packet)


def reference_at(position, span, axis, samples):
    x, y, z = position
    offsets = [((i+.5)/samples-.5)*span for i in range(samples)]
    if axis == 'x':
        return sum(strand_density(x+u, y+.8*v, z) for v in offsets for u in offsets) / samples**2
    return sum(strand_density(x, y+.8*v, z+u) for v in offsets for u in offsets) / samples**2


def rms(values):
    return math.sqrt(statistics.mean(v*v for v in values))


def measure(images, span_index, axis_index):
    axis, span = ('x', 'z')[axis_index], SPANS[span_index]
    values = [[], []]
    temporal = [[], []]
    terms = [[], []]
    reference = []
    convergence = agreement = 0.
    previous = None
    for frame in range(FRAMES):
        errors = [[], []]
        for j in range(HEIGHT):
            for i in range(WIDTH):
                p = (13.451 + (i*span if axis == 'x' else 0.),
                     44.854 + j*.8*span + 2.56*frame/30.,
                     -17.547 + (i*span if axis == 'z' else 0.))
                dense = reference_at(p, span, axis, 16)
                reference.append(dense)
                if (j*WIDTH+i) % 31 == 0:
                    convergence = max(convergence, abs(dense-reference_at(p, span, axis, 32)))
                x, y = WIDTH*span_index+i, HEIGHT*(axis_index*FRAMES+frame)+j
                for mode, image in enumerate(images):
                    density = image[y][x][0] / RED_PER_DENSITY
                    require(math.isfinite(density) and -.00001 <= density <= 1.00001, 'Invalid strand coverage')
                    if mode == 0:
                        agreement = max(agreement, abs(density - strand_density(*p)))
                    errors[mode].append(density - dense)
                    terms[mode].append(density)
        for mode in range(2):
            values[mode].extend(errors[mode])
            if previous is not None:
                temporal[mode].extend(v - w for v,w in zip(errors[mode], previous[mode]))
        previous = errors
    metrics = {label: dict(rms=rms(values[k]), temporal_rms=rms(temporal[k]), mean=statistics.mean(terms[k]))
               for k,label in enumerate(('point', 'filtered'))}
    require(agreement < .0001, 'Point shader disagrees with the continuous reference')
    return dict(axis=axis, metres_per_pixel=span, point_oracle_max_error=agreement,
                reference_mean=statistics.mean(reference), midpoint16_to_32_spot_max=convergence, **metrics)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    output=(SHADERS.parent/args.report).resolve()
    require(SHADERS.parent.resolve() in output.parents and not output.exists(), 'Choose a fresh project report')
    before=shader_digest()
    options=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_OPTICS=1, WATER_FLOW=1,
                 WATER_FALLING_STREAKS=2, WATER_STYLE=1, WATER_SURFACE_DETAIL=1, WATER_WAVES=1,
                 WATER_WAVE_STRENGTH=.6, WATER_WAVE_SPEED=1, DEBUG_VIEW=0, WATER_DIAGNOSTIC=0)
    source=expand(SHADERS/'gbuffers_water.fsh')
    require(source.count('void main() {')==1,'Unexpected geometry entry point')
    source=source.split('void main() {')[0]+MAIN
    with tempfile.TemporaryDirectory(dir=SHADERS.parent.parent,prefix='waterfall-integral-') as scratch:
        runner=Runner(Path(scratch),args.cxx)
        pair=runner.pair('composite', options, wrapper=source)
        images = []
        for mode in (0., 1.):
            uniforms = [('footprintScale','f1',(mode,)), ('hasSkylight','i1',(1,)), ('frameTimeCounter','f1',(0.,))]
            images.append(runner.render('waterfall harmonic atlas', pair, WIDTH*len(SPANS), HEIGHT*2*FRAMES,
                                        uniforms=uniforms))
        rows = [measure(images,i,a) for a in (0,1) for i in range(len(SPANS))]
    require(before==shader_digest(),'Shader pack changed during the native comparison')
    # A spatial cutoff can trade error between scales. Report all rows, including
    # regressions, and check both the mean-light and the aggregate error properties.
    aggregate = {label: {metric: rms([r[label][metric] for r in rows]) for metric in ('rms','temporal_rms')}
                 for label in ('point','filtered')}
    for metric in ('rms','temporal_rms'):
        require(aggregate['filtered'][metric] < .8 * aggregate['point'][metric], 'Lost aggregate ' + metric)
    for row in rows:
        if row['metres_per_pixel']<=.02:
            require(row['filtered']['rms']<.25*row['point']['rms'], 'Fine footprint lost resolved detail')
        if row['metres_per_pixel']>=.25:
            require(abs(row['filtered']['mean']-row['reference_mean'])<.005,'Unresolved scattered light was lost')
        require(row['midpoint16_to_32_spot_max']<.006,'Subpixel integral has not converged')
    report=dict(ok=True,shader_sha256=before,gl=runner.gl,axes=['x','z'],size=[WIDTH,HEIGHT],
                midpoint_samples_per_pixel=256,frames=FRAMES,phase_step_metres=2.56/30.,aggregate=aggregate,records=rows,
                scope='Native production radiance helper with prescribed position and differentials. '
                      'Independent analytical double-precision midpoint integration on two upright sheet axes. '
                      'All metrics use normalized strand density under white light and normal incidence. '
                      'Temporal errors compare differences across four successive 30 Hz advected phases. The separate '
                      'geometry test covers Minecraft material inputs, actual clock and complete gbuffer outputs.')
    with output.open('x',encoding='utf8') as stream:
        json.dump(report,stream,indent=2,allow_nan=False)
        stream.write('\n')
    print('PASS', before, len(rows), 'native projected footprints')


if __name__=='__main__':
    main()
