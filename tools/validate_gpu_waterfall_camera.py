"""Test a moving camera against dense samples of two illuminated waterfall faces."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import tempfile

from compile_glsl import ROOT, SHADERS, expand
from validate_gpu import Runner, require, shader_digest

W, H, FRAMES = 24, 16, 8
CAMERA = """
uniform int poseIndex;
vec3 hitSheet(vec2 pixel, vec3 camera, vec3 forward, vec3 right, vec3 cameraUp, int axis, out float ndotv) {
    // A central 24 x 16 crop of a 1280 x 720 frame at 70 degrees vertical FOV.
    vec2 film = (pixel-vec2(12.0,8.0)) * (2.0 * tan(radians(35.0)) / 720.0);
    vec3 direction = forward + film.x * right + film.y * cameraUp;
    vec2 hit = (camera - camera.z / direction.z * direction).xy;
    ndotv = -normalize(direction).z;
    return axis == 0 ? vec3(13.451 + hit.x, 44.854 + hit.y, -17.547)
                     : vec3(13.451, 44.854 + hit.y, -17.547 - hit.x);
}
vec3 readWater(vec3 p, vec3 dx, vec3 dy, vec2 levels, vec3 lamp, float facing) {
    const vec3 bed = vec3(.034, .052, .082);
    const vec3 water = vec3(.015, .034, .058);
    return mix(bed, waterFallingStreaks(water, p, dx, dy, levels, lamp, facing), .55);
}
void main() {
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    int scenario = pixel.y / 16;
    int axis = scenario / 4;
    bool torch = ((scenario / 2) % 2) != 0;
    float distanceMetres = (scenario % 2) == 0 ? 28.0 : 55.0;
    float phase = float(poseIndex) / 30.0;
    float yaw = radians(23.0 + 6.8 * phase);
    float pitch = radians(-2.0 + 2.4 * phase);
    vec3 right = vec3(cos(yaw), 0.0, sin(yaw));
    vec3 horizontal = vec3(sin(yaw), 0.0, -cos(yaw));
    vec3 forward = cos(pitch) * horizontal + vec3(0.0, sin(pitch), 0.0);
    vec3 cameraUp = -sin(pitch) * horizontal + vec3(0.0, cos(pitch), 0.0);
    vec3 camera = vec3(-distanceMetres * tan(radians(23.0)) + 1.7 * phase,
                       -distanceMetres * tan(radians(-2.0)) / cos(radians(23.0)) + .15 * phase,
                       distanceMetres + .45 * phase);
    vec2 levels = torch ? vec2(12.5, .5) / 16.0 : vec2(.5, 15.5) / 16.0;
    vec3 lamp = torch ? vec3(.96, .71, .43) : vec3(.92, .96, 1.0);
    vec2 uv = vec2(pixel.x % 24, pixel.y % 16) + .5;
    float facing;
    vec3 world = hitSheet(uv, camera, forward, right, cameraUp, axis, facing);
    vec3 dx = dFdx(world), dy = dFdy(world);
    int column = pixel.x / 24;
    if (column == 0) {
        color = vec4(readWater(world, dx, dy, levels, lamp, facing), 1.0);
    } else if (column == 1) {
        color = vec4(readWater(world, vec3(0.0), vec3(0.0), levels, lamp, facing), 1.0);
    } else {
        int count = column == 2 ? 8 : 16;
        vec3 sumColor = vec3(0.0);
        for (int y = 0; y < count; ++y) {
            for (int x = 0; x < count; ++x) {
                vec2 offset = (vec2(x,y) + .5) / float(count) - .5;
                vec3 p = hitSheet(uv + offset, camera, forward, right, cameraUp, axis, facing);
                sumColor += readWater(p, vec3(0.0), vec3(0.0), levels, lamp, facing);
            }
        }
        color = vec4(sumColor / float(count * count), 1.0);
    }
}
"""


def rms(values):
    return math.sqrt(statistics.mean(v*v for v in values))


def display(y):
    value = 1.055*y**(1/2.4)-.055 if y > .0031308 else 12.92*y
    return round(255*min(1.,max(0.,value)))


def measure(captures, case):
    channels = ('reference', 'point', 'prior', 'candidate', 'dense8')
    spatial = {name: [] for name in channels}
    temporal = {name: [] for name in channels}
    raw = {name: [] for name in channels}
    display_error = {name: [] for name in channels}
    previous = None
    for base, candidate in captures:
        sources = (candidate, candidate, base, candidate, candidate)
        columns = (3, 1, 0, 0, 2)
        values = {}
        for name, source, col in zip(channels,sources,columns):
            samples = [p for row in source[case*H:(case+1)*H] for p in row[col*W:(col+1)*W]]
            require(len(samples)==W*H and all(p[3]==1. for p in samples),'Invalid aperture')
            values[name] = [sum(a*b for a,b in zip(p,(.2126,.7152,.0722))) for p in samples]
        ref = values['reference']
        for name in channels:
            spatial[name].extend(a-b for a,b in zip(values[name], ref))
            if previous:
                for a,b,c,d in zip(values[name],previous[name],ref,previous['reference']):
                    raw[name].append(a-b)
                    temporal[name].append((a-b)-(c-d))
                    display_error[name].append(abs((display(a)-display(b))-(display(c)-display(d))))
        previous = values
    metrics = {}
    for name in channels:
        errors = sorted(map(abs,temporal[name]))
        metrics[name] = dict(spatial_rms=rms(spatial[name]), temporal_error_rms=rms(temporal[name]),
                             p95_temporal_error=errors[int(.95*(len(errors)-1))], max_temporal_error=errors[-1],
                             temporal_signal_rms=rms(raw[name]), worst_display_step_error=max(display_error[name]),
                             display_step_errors_above_one_code=sum(v>1 for v in display_error[name]))
    require(metrics['reference']['temporal_signal_rms']>.0005,'Dark or static camera path')
    require(metrics['dense8']['temporal_error_rms'] < .00015, 'Fine perspective reference insufficiently converged')
    return dict(varying_axis='x' if case//4==0 else 'z',lighting='torch' if case//2%2 else 'skylight',
                camera_depth_metres=(28.,55.)[case%2], frame_delta_samples=len(raw['reference']), metrics=metrics)


def check_aggregate(cases):
    for metric in ('spatial_rms', 'temporal_error_rms'):
        prior = rms([c['metrics']['prior'][metric] for c in cases])
        current = rms([c['metrics']['candidate'][metric] for c in cases])
        require(current < prior, 'The camera comparison lost aggregate ' + metric)
    def display_errors(name):
        return sum(c['metrics'][name]['display_step_errors_above_one_code'] for c in cases)
    require(display_errors('candidate') <= display_errors('prior'), 'Excess visible step errors increased')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    previous=ap.add_mutually_exclusive_group(required=True)
    previous.add_argument('--previous-helper',type=Path)
    previous.add_argument('--previous-ref')
    ap.add_argument('--report',required=True,type=Path)
    ap.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=ap.parse_args()
    report=(SHADERS.parent/args.report).resolve()
    require(SHADERS.parent.resolve() in report.parents and not report.exists(), 'Use a fresh project report')
    current=(SHADERS/'lib/water_falling_streaks.glsl').read_text(encoding='utf8')
    if args.previous_helper:
        prior=args.previous_helper.read_text(encoding='utf8')
    else:
        prior=subprocess.check_output(['git','-C',str(ROOT),'show',args.previous_ref+':shaders/lib/water_falling_streaks.glsl'],
                                      text=True,encoding='utf8')
    # Isolate the frequency window as the only change in this experiment.
    require(current!=prior and prior.replace('smoothstep(0.32, 0.50, frequency)',
                                             'smoothstep(0.42, 0.50, frequency)')==current,
            'This camera comparison requires matched pre/post cutoff sources')
    shader=expand(SHADERS/'gbuffers_water.fsh')
    require(shader.count('void main() {')==1,'Unexpected geometry entry point')
    source=shader.split('void main() {')[0]+CAMERA
    require(source.count(current)==1,'Unable to isolate the candidate helper')
    options=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_FLOW=1,WATER_FALLING_STREAKS=2,
                 WATER_STYLE=1,WATER_SURFACE_DETAIL=1,WATER_WAVES=1,WATER_WAVE_STRENGTH=.6,WATER_WAVE_SPEED=1)
    before=shader_digest()
    with tempfile.TemporaryDirectory(dir=SHADERS.parent.parent,prefix='waterfall-camera-') as folder:
        runner=Runner(Path(folder),args.cxx)
        pair=[runner.pair('composite', options, wrapper=v) for v in (source.replace(current,prior),source)]
        captures=[]
        for frame in range(FRAMES):
            uniforms=[('poseIndex','i1',(frame,)),('hasSkylight','i1',(1,)),('frameTimeCounter','f1',(17.+frame/30.,))]
            captures.append([runner.render('moving waterfall camera',program,w,H*8,uniforms=uniforms)
                             for program,w in zip(pair,(W,4*W))])
    require(before==shader_digest(),'Shader changed while drawing')
    rows=[measure(captures,i) for i in range(8)]
    check_aggregate(rows)
    data=dict(ok=True,shader_sha256=before,prior_helper_sha256=hashlib.sha256(prior.encode('utf8')).hexdigest(),
              gl=runner.gl,frames=FRAMES,hz=30,authored_camera=dict(fov_y=70.,viewport=[1280,720],crop=[W,H],
              yaw_deg_s=6.8,pitch_deg_s=2.4,local_translation_m_s=[1.7,.15,.45]),
              cases=rows,scope='Two infinite cardinal water sheets. Perspective ray/plane hits, fragment derivatives, '
                'production scattering and Fresnel, analytic camera movement and actual shader clock. 16x16 '
                'point evaluations integrate each pixel; 8x8 checks convergence. Linear luminance metrics, '
                'sRGB-equivalent step counts at fixed exposure. Resource packs, game, human flicker and FPS unmeasured.')
    with report.open('x',encoding='utf8') as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write('\n')
    print('PASS eight moving perspectives',before)


if __name__=='__main__':
    main()
