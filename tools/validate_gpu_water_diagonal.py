"""Measure the native slope-current field on four diagonal stream planes.

The probe calls waterFlowFrame on actual world-space tangents and normals.
It isolates the flow perturbation before wind waves, local lighting and reflection.
All translations describe an optical target, not a measured Minecraft flow rate.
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


SIDES = ((1,1), (-1,1), (-1,-1), (1,-1))
PITCH = .09
DELTA = .5
SPEED = 1.28
AXES = ((1,0), (-1,0), (0,1), (0,-1))
IDENTITY = tuple(float(i%5 == 0) for i in range(16))


def instrument():
    # Supply per-tile clocks instead of a single uniform for the whole atlas.
    source = ('#version 330 compatibility\n' +
              glsl.expand(glsl.SHADERS/'lib/water_filtered_waves.glsl') + '\n' +
              glsl.expand(glsl.SHADERS/'lib/water_flow.glsl'))
    clock = 'uniform float frameTimeCounter;'
    require(source.count(clock) == 1, 'Expected one shared clock')
    return source.replace(clock, 'float frameTimeCounter;') + '''
uniform sampler2D planeClock, travelPitch;
uniform int tileSize;
layout(location=0) out vec4 result;
void main() {
    ivec2 pixel=ivec2(gl_FragCoord.xy);
    ivec2 cell=pixel/tileSize;
    vec4 plane=texelFetch(planeClock,cell,0);
    vec4 travel=texelFetch(travelPitch,cell,0);
    frameTimeCounter=plane.w;
    // On a sloping river the horizontal axes increase in grid x and y.
    // A vertical wall uses its own XY grid and faces +Z.
    vec3 dx=vec3(1,-plane.x,0)*travel.w;
    vec3 dy=(plane.y==0.0 ? vec3(0,1,0) : vec3(0,-plane.z,1))*travel.w;
    vec2 uv=vec2(pixel-cell*tileSize);
    vec3 p=uv.x*dx+uv.y*dy+travel.xyz;
    vec3 ripple;
    float side;
    bool valid=waterFlowFrame(dx,dy,normalize(plane.xyz),p,ripple,side);
    result=vec4(ripple,valid?1.0:0.0);
}
'''


def draw(runner, pair, cases, size, columns):
    # All cases share the same compiled code, including rejection controls.
    names = list(cases)
    rows = math.ceil(len(cases)/columns)
    data = list(cases.values())+[cases[names[0]]]*(rows*columns-len(cases))
    textures = [(name, [[e[index] for e in data[i:i+columns]] for i in range(0,len(data),columns)],'RGBA32F')
                for index,name in enumerate(('planeClock','travelPitch'))]
    image = runner.render('downslope flow', pair, size*columns, size*rows, textures,
                          [('tileSize','i1',(size,)),('cameraPositionInt','i3',(0,0,0)),
                           ('cameraPositionFract','f3',(0.,0.,0.)), ('gbufferModelViewInverse','m4',IDENTITY)])
    samples = {}
    for index,name in enumerate(names):
        y,x = divmod(index,columns)
        slab = [p for row in image[y*size:y*size+size] for p in row[x*size:x*size+size]]
        active = cases[name][0][:3] != (0,1,0)
        require(all(p[3] == active and all(map(math.isfinite,p)) for p in slab), 'Invalid flow '+str(name))
        samples[name] = [v for p in slab for v in p[:3]]
    return samples


def peak(a,b):
    return max(abs(x-y) for x,y in zip(a,b))


def compare(a,b):
    aa = sum(x*x for x in a)
    bb = sum(x*x for x in b)
    require(min(aa,bb)>1e-6, 'No measurable flow')
    return dict(correlation=sum(x*y for x,y in zip(a,b))/math.sqrt(aa*bb),
                rms_ratio=math.sqrt(bb/aa),
                relative_error=math.sqrt(sum((x-y)**2 for x,y in zip(a,b))/aa))


def evaluate(runner,tree):
    digest = bind(tree)
    pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1.,WATER_WAVE_SPEED=1),wrapper=instrument())
    cases = {}
    def add(key,n,t,shift=(0.,0.,0.),pitch=PITCH):
        cases[key] = (n+(t,),shift+(pitch,))
    for key in SIDES:
        sx,sz = key
        n = (sx/8,1.,sz/8)
        d = (sx,-.25,sz)
        add((key,'initial'),n,0.)
        add((key,'wrap'),n,3600.)
        for name,sign in (('down',1), ('up',-1), ('fixed',0)):
            add((key,name),n,DELTA,tuple(sign*i*SPEED*DELTA/math.sqrt(2.) for i in d))
        add((key,'distant'),n,DELTA,pitch=8.)
    for x,z in AXES:
        add((x,z),(x/8,1.,z/8),17.375)
    add('flat',(0,1,0),DELTA)
    add('fall',(0,0,1),0.)
    add('fall-shifted',(0,0,1),1.,(0.,-2.56,0.))
    add('fall-moving',(0,0,1),17.375)
    shots = draw(runner,pair,cases,64,8)
    streams = {}
    for key in SIDES:
        first = shots[key,'initial']
        streams[str(key)] = {k:compare(first,shots[key,k]) for k in ('down','up','fixed')}
    wrap = max(peak(shots[key,'initial'],shots[key,'wrap']) for key in SIDES)
    far = max(abs(x) for key in SIDES for x in shots[key,'distant'])
    falling = peak(shots['fall'],shots['fall-shifted'])
    require(not any(shots['flat']) and wrap==far==0 and falling<1e-5, 'Bypass or wrap changed')
    print(digest, streams, flush=True)
    # Sweep a fixed slope around the compass at an unrelated phase. Include
    # all axis and diagonal boundaries, including the last step through zero.
    cases = {}
    count = 1440
    for i in range(count):
        angle = i*math.tau/count
        slope = math.sqrt(2.)/8
        add(i,(math.cos(angle)*slope,1.,math.sin(angle)*slope),17.375,(5.,8.,6.))
    angles = draw(runner,pair,cases,12,48)
    steps = [peak(angles[i],angles[(i+1)%count]) for i in range(count)]
    require(gpu.shader_digest()==digest,'Shader changed during test')
    result = dict(sha256=digest,diagonals=streams, wrap_max=wrap, far_max=far, fall_max=falling,
                  angle_step_deg=360/count, angle_step_peak=max(steps), peak_at_deg=steps.index(max(steps))*360/count)
    return result,{name:shots[name] for name in (*AXES, 'flat','fall','fall-shifted','fall-moving')}



def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', type=Path, required=True)
    p.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--cxx', default=shutil.which('g++'))
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and not any(tree.resolve() in path.parents
            for tree in (args.baseline,args.shaders)), 'Use a fresh output outside both shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='diagonal-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            before,reference = evaluate(runner,args.baseline)
            after,current = evaluate(runner,args.shaders)
    require(before['sha256']!=after['sha256'], 'Two distinct revisions required')
    same = {str(k):peak(v,current[k]) for k,v in reference.items()}
    require(max(same.values())<1e-6,'Changed axial flow, waterfall or still control: '+str(same))
    require(after['angle_step_peak']<.004,'Current field discontinuity')
    for key,row in after['diagonals'].items():
        old = before['diagonals'][key]['down']
        down = row['down']
        require(old['rms_ratio']<.6 and old['correlation']<.75, key+' baseline beat not reproduced')
        require(down['correlation']>.995 and abs(down['rms_ratio']-1)<.01 and down['relative_error']<.025,
                key+' lost downslope translation')
        require(down['correlation']>max(row[k]['correlation'] for k in ('up','fixed'))+.1,
                key+' wrong or stationary direction')
    report = dict(ok=True, shader_sha256=after['sha256'], baseline_sha256=before['sha256'],
                  graphics=runner.gl, scope=__doc__, pixels_per_stream=64**2, pitch_m=PITCH,
                  horizontal_speed_m_s=SPEED, seconds=DELTA, slope_per_axis=1/8,
                  metric='Cosine similarity and RMS relative to the initial tangent field, all three components',
                  before=before, after=after, control_max_errors=same)
    gpu.write_text(path,json.dumps(report,indent=2,allow_nan=False)+'\n')
    print('Peak angular step and control error', after['angle_step_peak'],max(same.values()))


if __name__ == '__main__':
    main()
