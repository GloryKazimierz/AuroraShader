"""Near-plane internal reflections on a finite pool. Production composite1,
synthetic data, no Minecraft runtime or claims about off-screen receivers.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import half, require
from validate_gpu_water_clip_edge import OPTIONS, _pool
from validate_gpu_water_transport import analytical_transport, render_resolve, smooth
from validate_gpu_water_underwater import finite_pool_scene

SETTINGS = dict(OPTIONS, WATER_REFLECTION_STRENGTH=1., WATER_REFLECTION_STEPS=128)
DEPTHS = (.0499,.05005,.0505,.051,.052,.053,.05350,.05353,.054,.05875,.0675,.068)
S, C = math.sin(math.radians(20)), math.cos(math.radians(20))
V = -1.5/32.
K = S + V*C


def floor_reference(x, z, native):
    # Camera tilted up 20 degrees. z is axial depth at row 30. The exit
    # is horizontal and the reflected ray lands well inside the pool.
    u = (x-47.5)/32.
    eye_depth = z*K
    cosine = K/math.sqrt(1.+u*u+V*V)
    require(1.333*math.sqrt(1.-cosine*cosine)>1., 'Expected total internal reflection')
    if z<=.0501:
        return native
    bias = min(.01, max(0., (z-.050101)/S))
    # Independent ray / horizontal floor intersection, three metres below
    # the water. First prove the physical hit lies inside the recorded cell.
    t_real = (3.-bias)/K
    depth_real = z-S*bias + (1.-2.*S*K)*t_real
    y_real = V*z-C*bias + (V-2.*C*K)*t_real
    hit_row = math.floor(32.+32.*y_real/depth_real)
    require(hit_row==7 and abs(u*(z+t_real))<6., 'Missed the finite floor')
    # The screen trace samples depth at the centre of that receiver pixel.
    # Project the reflected ray to the measured depth, then integrate both
    # water legs with no incoming solar leg or transmission factor.
    depth = (eye_depth-3.)/(S+(hit_row-31.5)*C/32.)
    t = (depth-z+S*bias)/(1.-2.*S*K)
    y = V*z-C*bias+(V-2.*C*K)*t
    screen_y = 32.+32.*y/depth
    screen_x = 48.+32.*u*(z+t)/depth
    require(7.<screen_y<8. and 8.<screen_x<88.,'Receiver or edge factor mismatch')
    path = z*math.hypot(u,V,1.) + math.hypot(u*t,y-V*z,depth-z)
    floor = tuple(map(half,(.16,.26,.11)))
    rgb = analytical_transport(floor,0.,path,0.,0.,1.,(0.,0.,0.))
    opacity = smooth(.05,.0675,z)*smooth(0.,8.,screen_y)
    return tuple(a+opacity*(b-a) for a,b in zip(native,rgb))+(native[3],)


def verify(scene, before, after):
    # No colour change is allowed outside the independently predicted
    # set of TIR pixels whose old offset started inside the clip guard.
    changed = []
    for y,row in enumerate(scene['front']):
        for x,front in enumerate(row):
            a,b = before[y][x],after[y][x]
            native = scene['textures']['colortex0'][y][x]
            require(a[3]==b[3]==native[3] and all(map(math.isfinite,a+b)), 'Nonfinite or changed alpha')
            if a==b:
                continue
            require(a==native and front is not None,'Previously valid light changed')
            cosine = sum(i*j for i,j in zip(scene['up'],scene['rays'][y][x]))
            require(1.333**2*(1.-cosine*cosine)>1., 'Non-TIR ray changed')
            require(-front[2]>.0501 and -front[2]+.01*scene['up'][2]<=.0501,
                    'Changed an already usable or completely clipped ray')
            changed.append((x,y))
    return changed


def draw(runner,scene,options=SETTINGS):
    return render_resolve(runner,scene,options,label='internal edge')


def horizon_checks(runner,old,tree):
    # Keep the initial timing fixture even though it produced no new
    # reflections. The horizon falls BETWEEN a ray endpoint and the
    # sample centre used to prove that water continues above the floor.
    reports = []
    for pitch in (-20.,-19.5):
        scene = finite_pool_scene(192,128,pitch=pitch,eye_height=-.017)
        frames = []
        for path in (old,tree):
            bind(path)
            frames.append(draw(runner,scene))
        changed = verify(scene,*frames)
        angle = math.radians(-pitch)
        s,c = math.sin(angle),math.cos(angle)
        horizon = 64.*(1.-s/c)
        end_rows = []
        for y,row in enumerate(scene['front']):
            point = row[96]
            if point is None or not .0501 < -point[2] <= .0501+.01*s:
                continue
            z = -point[2]
            slope = (y-63.5)/64.
            k = s+slope*c
            # Physical mirror point on the three-metre floor, vertically
            # projected to the water plane, then projected onto the screen.
            distance = 3./k
            depth = z+(1.-2.*s*k)*distance
            height = z*slope+(slope-2.*c*k)*distance
            projected = 64.*(1.+(height+3.*c)/(depth+3.*s))
            centre = math.floor(projected)+.5
            present = scene['front'][int(projected)][96] is not None
            require(present==(centre>horizon),'Horizon proof does not match water raster')
            end_rows.append(dict(source_row=y,projected=projected,sample=centre,present=present))
        require(end_rows and all(r['present']==(pitch==-19.5) for r in end_rows),'Expected horizon cases')
        require((len(changed)>0)==(pitch==-19.5),'Unexpected recovery at the horizon')
        reports.append(dict(pitch=pitch,horizon=horizon,rows=end_rows,recovered=len(changed)))
    return reports


def compare(runner,old,tree):
    hashes = [bind(path) for path in (old,tree)]
    require(hashes[0]!=hashes[1],'Two shader trees required')
    def pair(scene):
        frames = []
        for path,digest in zip((old,tree),hashes):
            require(bind(path)==digest,'Shader change during test')
            frames.append(draw(runner,scene))
        return frames,verify(scene,*frames)

    retained = []
    for pitch,depth in ((-5.,.04),(-5.,.03),(-20.,.028),(-30.,.032),(-10.,.017)):
        scene = finite_pool_scene(96,64,pitch=pitch,eye_height=-depth)
        _,changed = pair(scene)
        if (pitch,depth)==(-5.,.04):
            require(len(changed)==82 and {y for x,y in changed}=={54},'Unexpected shallow recovery')
        else:
            require(not changed, 'Off-screen, clipped or valid reflections changed')
        retained.append(dict(pitch=pitch,immersion_m=depth,recovered=len(changed)))
    rows = []
    for z in DEPTHS:
        scene = finite_pool_scene(96,64,pitch=-20.,eye_height=-z*K)
        (before,after),changed = pair(scene)
        active = .0501<z<=.0501+S*.01
        require(sum(y==30 for x,y in changed)==(76 if active else 0),
                f'Unexpected recovery at {z} m')
        errors = []
        for x in range(36,60):
            native = scene['textures']['colortex0'][30][x]
            reference = floor_reference(x,z,native)
            errors.append(max(abs(a-b) for a,b in zip(after[30][x],reference)))
        require(max(errors)<.00002, f'FP64 floor reference at {z} m: {max(errors)}')
        rows.append(dict(depth_m=z,immersion_m=z*K,recovered_row30=sum(y==30 for x,y in changed),
                         recovered_frame=len(changed),max_error=max(errors),
                         before=before[30][48],after=after[30][48]))
    jumps = {key:max(abs(i-j) for i,j in zip(rows[6][key],rows[7][key])) for key in ('before','after')}
    require(jumps['before']>.009 and jumps['after']<.0002,'Unresolved 30 micrometre step')
    print('Peak channel jump',jumps,flush=True)
    guards = []
    for condition in ('surface','receiver','late layer','footprint','zero strength','disabled','ray switch'):
        data = finite_pool_scene(96,64,pitch=-20.,eye_height=-.052*K)
        fields = data['textures']
        settings = dict(SETTINGS)
        if condition=='surface':
            fields['colortex8'][30][48] = (0.,)*4
        elif condition=='receiver':
            fields['colortex8'][7][48] = (1.,0.,0.,0.)
        elif condition=='late layer':
            fields['depthtex0'][7][48] = (.4,0.,0.,1.)
        elif condition=='footprint':
            fields['colortex8'][24][48] = (0.,)*4
        elif condition=='zero strength':
            settings['WATER_REFLECTION_STRENGTH'] = 0.
        elif condition=='disabled':
            settings['WATER_UNDERWATER'] = 0
        else:
            settings['WATER_SCREEN_REFLECTIONS'] = 0
        require(draw(runner,data,settings)[30][48]==fields['colortex0'][30][48],
                'Unverified reflected light on '+condition)
        guards.append(condition)
    for depth in (.05875,.1):
        scene = _pool(.05,depth)
        frames = []
        for path in (old,tree):
            bind(path)
            frames.append(draw(runner,scene))
        require(frames[0]==frames[1],'Changed transmission or blending below the critical angle')
    return dict(ok=True,scope=__doc__,baseline_sha256=hashes[0],shader_sha256=hashes[1],
                graphics=runner.gl,settings=SETTINGS,probe=[48,30],probe_pitch=-20.,
                max_error=max(r['max_error'] for r in rows),compared_samples=len(rows)*24,
                camera_sweep=rows, jump=jumps, guards=guards, other_views=retained,
                horizon=horizon_checks(runner,old,tree),transmission_frames_identical=2)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    tree = gpu.SHADERS
    require(not args.report.exists() and tree not in args.report.resolve().parents,
            'Choose a fresh output outside the pack')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-internal-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            report = compare(runner,args.baseline,tree)
    require(report['shader_sha256']==gpu.shader_digest(),'Shader change during test')
    with args.report.open('x',encoding='utf8',newline='\n') as output:
        output.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
