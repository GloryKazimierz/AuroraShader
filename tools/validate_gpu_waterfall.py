"""Rasterize adjacent fluid blocks through both production gbuffers_water stages.

The sheet moves in world space. Integer-pixel camera calibration lets the test
compare the same material feature one quarter block lower on the next frame.
"""
import argparse
import hashlib
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import statistics
import tempfile
from zipfile import ZipFile

import compile_glsl
import validate_gpu
from render_water_bench import draw_text, png
from validate_foliage import IDENTITY4
from validate_gpu import Runner, require, shader_digest, write_text
from validate_settings_profiles import parse_properties
from validate_gpu_depth import matrix_uniform
from validate_water_depth import inverse_matrix, perspective_matrix

SIZE = 144
HALF_EXTENT = 2.25
DISTANCE = 4.0
TIME = 17.0
STEP = .25 / 2.56
OPTIONS = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_OPTICS=1, WATER_FLOW=1,
               WATER_STYLE=1, WATER_WAVES=1, WATER_SURFACE_DETAIL=1, WATER_DEPTH_TINT=0,
               WATER_SCREEN_REFLECTIONS=0, WATER_WAVE_SPEED=1, WATER_WAVE_STRENGTH=.6,
               WATER_FFT=0, WATER_INTERACTIONS=0, WATER_UNDERWATER=0, FOG_ENABLED=0)
TOP_VIEW = ((1.,0.,0.,0.), (0.,0.,-1.,0.), (0.,1.,0.,0.), (0.,0.,0.,1.))


@dataclass(frozen=True)
class Face:
    label: str
    material: int = 10006
    fluid: int = 1
    side: str = 'front'
    light: tuple = (0.,1.)
    lamp: tuple = (.87,.94,1.)
    rain: float = 0.
    distance: float = DISTANCE
    yaw: float = 0.


def xyz(u, v, face):
    if face.side=='top': return (u,-face.distance,-v)
    angle = math.radians(face.yaw)
    return (u+face.distance*math.sin(angle), v, -face.distance*math.cos(angle))


def mesh(path, face, projection, model, columns=range(-2,2)):
    """Emit each one-block quad independently, including its own block centre."""
    lines = [name+' '+' '.join(map(str,matrix_uniform(m))) for name,m in
             (('projection',projection),('modelview',model))]
    normal = ((0,1,0) if face.side=='top' else (0,0,-1) if face.side=='reversed' else (0,0,1))
    light = tuple((.5 + 15. * c) / 16. for c in face.light)
    order = (0,2,1,0,3,2) if face.side=='reversed' else (0,1,2,0,2,3)
    for y in range(-2,2):
        for x in columns:
            centre = list(xyz(x+.5,y+.5,face))
            axis = 1 if face.side=='top' else 2
            centre[axis] += .5 if face.side=='inside' else -.5
            for index in order:
                a,b = ((0,0),(1,0),(1,1),(0,1))[index]
                point = xyz(x+a,y+b,face)
                mid = tuple((c-p)*64 for c,p in zip(centre,point))
                values = (*point,*normal,a,b,*light,face.material,face.fluid,*mid,0)
                lines.append('vertex '+' '.join(map(str,values)))
    write_text(path,'\n'.join(lines)+'\n')


def rms(values):
    return math.sqrt(statistics.mean(v*v for v in values))


def luma(pixel):
    return sum(a*b for a,b in zip((.2126,.7152,.0722),pixel))


def render_case(runner, face, setting, seconds, slot, size=SIZE, speed=1, half_extent=HALF_EXTENT, color_format='RGBA32F'):
    angle = math.radians(face.yaw)
    c,s = math.cos(angle),math.sin(angle)
    view = TOP_VIEW if face.side=='top' else ((c,0.,s,0.),(0.,1.,0.,0.),(-s,0.,c,0.),IDENTITY4[3])
    fov = math.degrees(2*math.atan(half_extent/DISTANCE))
    projection = perspective_matrix(fov,1.,.05,128.)
    source = runner.scratch / ('mesh-'+face.label+'-'+str(half_extent)+'.txt')
    if not source.exists(): mesh(source,face,projection,view)
    bindings = [('gbufferProjectionInverse','m4',matrix_uniform(inverse_matrix(projection))),
                ('gbufferModelViewInverse','m4',matrix_uniform(inverse_matrix(view))),
                ('upPosition','f3',tuple(100*view[i][1] for i in range(3))),
                ('sunPosition','f3',tuple(sum(view[i][j]*v for j,v in enumerate((21,82,54))) for i in range(3))),
                ('viewWidth','f1',(size,)),('viewHeight','f1',(size,)),
                ('cameraPositionInt','i3',(32,64,16)),('cameraPositionFract','f3',(0.,0.,0.)),
                ('frameTimeCounter','f1',(seconds,)),('blendFunc','i4',(770,771,1,771)),
                ('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),('isEyeInWater','i1',(0,)),
                ('blindness','f1',(0.,)),('darknessFactor','f1',(0.,)),('rainStrength','f1',(face.rain,)),
                ('eyeBrightnessSmooth','i2',(240,240)),('fogColor','f3',(.24,.35,.42))]
    tex = [('gtexture',[[ (.23,.45,.49,.625) ]],'RGBA32F'),
           ('lightmap',[[ (*face.lamp,1.) ]],'RGBA32F')]
    key = (setting,speed)
    if key not in runner.terrain_programs:
        options = dict(OPTIONS,WATER_FALLING_STREAKS=setting,WATER_WAVE_SPEED=speed)
        runner.terrain_programs[key] = runner.pair('gbuffers_water',options)
    return runner.render(face.label,runner.terrain_programs[key],size,size,tex,bindings,storage=color_format,
                         optional=['eyeBrightnessSmooth','fogColor','sunPosition','rainStrength',
                                   'cameraPositionInt','cameraPositionFract','frameTimeCounter'],
                         extra_targets=((1,7,'RGBA32F'),(2,1,'RGBA8')),read_target=slot,
                         terrain_mesh=source)


def measure_case(runner, face, active):
    pairs = [[render_case(runner,face,setting,TIME,slot) for setting in (0,2)]
             for slot in (0,1,2)]
    (off,on), (surface0,surface1), (owner0,owner1) = pairs
    require(surface0==surface1 and owner0==owner1,face.label+': water data changed')
    pixels = [(x,y) for y,row in enumerate(off) for x,p in enumerate(row) if p[3]>=0]
    require(len(pixels)==128*128,face.label+': expected calibrated four-block sheet')
    require(all(a[3]==b[3] for ra,rb in zip(off,on) for a,b in zip(ra,rb)),
            face.label+': coverage/alpha differs')
    require(all(off[y][x][3]==.625 for x,y in pixels),face.label+': atlas alpha was modified')
    if face.side=='top':
        require(all(0<surface0[y][x][3]<1 and .0038<owner0[y][x][0]<.004 for x,y in pixels),
                face.label+': falling top lost native water ownership')
    else:
        require(all(owner0[y][x]==(1.,0.,0.,0.) and surface0[y][x]==(0.,)*4 for x,y in pixels),
                face.label+': vertical face unexpectedly claimed optical ownership')
    changed = sum(off[y][x]!=on[y][x] for x,y in pixels)
    if active:
        require(changed>len(pixels)//20,face.label+': too few active pixels')
    else:
        require(off==on,face.label+': leaking sheet radiance')
    delta = [luma(on[y][x])-luma(off[y][x]) for x,y in pixels]
    require(all(math.isfinite(x) for x in delta),face.label+': non-finite output')
    return dict(label=face.label,water_pixels=len(pixels),changed_pixels=changed,
                luma_rms_change=rms(delta),luma_min=min(delta),luma_max=max(delta),
                alpha_exact=True,surface_exact=True,owner_exact=True), (off,on)


def motion_test(runner, face, first):
    def signal(off,on):
        return [[luma(b)-luma(a) for a,b in zip(ra,rb)] for ra,rb in zip(off,on)]
    base = signal(*first)
    second = signal(*(render_case(runner,face,s,TIME+STEP,0) for s in (0,2)))
    offsets = (-8,0,8)
    errors = {str(shift):rms(second[y][x]-base[y+shift][x]
                              for y in range(20,SIZE-20) for x in range(16,SIZE-16))
              for shift in offsets}
    require(errors['8'] < .6*min(errors['0'],errors['-8']), 'Downward motion not resolved: '+str(errors))
    hold = [render_case(runner,face,2,t,0,speed=0) for t in (0.,.75)]
    require(hold[0]==hold[1],'Zero-speed sheet moved')
    wrap = [signal(*(render_case(runner,face,s,t,0) for s in (0,2))) for t in (0.,3600.)]
    wrap_error = max(abs(p-q) for a,b in zip(*wrap) for p,q in zip(a,b))
    require(wrap_error<1e-5,'Clock wrap mismatch: '+str(wrap_error))
    return dict(frame_separation_s=STEP,world_descent_m=.25,pixels_down=8,
                shift_rms=errors,zero_speed_exact=True,clock_wrap_max=wrap_error)



def spatial_test(runner):
    metrics = []
    for face in (Face('grazing',yaw=68.), Face('distant',distance=32.)):
        off,on = [render_case(runner,face,setting,TIME,0) for setting in (0,2)]
        points = [(a,b) for ra,rb in zip(off,on) for a,b in zip(ra,rb) if a[3]>=0]
        require(len(points)>100 and all(a[3]==b[3] for a,b in points),'Missing coverage at '+face.label)
        diffs = [luma(b)-luma(a) for a,b in points]
        require(all(math.isfinite(v) for v in diffs),'Nonfinite '+face.label)
        changed = sum(a!=b for a,b in points)
        if face.label=='distant':
            require(changed>100,'Unresolved four-block sheet lost its mean scattering')
        else:
            require(changed>100,'Daylight water sheet lost all grazing structure')
        metrics.append(dict(label=face.label,view_angle_degrees=face.yaw,distance_m=face.distance,
                            covered=len(points),changed=changed,luma_rms_change=rms(diffs)))
    return metrics


def far_reference(runner):
    # A centered 24x24 crop of the 144x144 camera. The 32m sheet is 16px
    # wide in both views. Each high-resolution render redraws the original
    # mesh, depth, direction-dependent lighting and production shader.
    face = Face('supersampled-distant',distance=32.)
    images = []
    for scale in (1,8,16):
        size = 24*scale
        off,on = [render_case(runner,face,s,TIME,0,size=size,half_extent=.375) for s in (0,2)]
        signal = [[luma(b)-luma(a) for a,b in zip(ra,rb)] for ra,rb in zip(off,on)]
        values=[]
        for y in range(4,20):
            for x in range(4,20):
                sample=[signal[j][i] for j in range(y*scale,(y+1)*scale)
                        for i in range(x*scale,(x+1)*scale)]
                require(all(on[j][i][3]==.625 for j in range(y*scale,(y+1)*scale)
                            for i in range(x*scale,(x+1)*scale)),'Subpixel left the sheet')
                values.append(statistics.mean(sample))
        images.append(values)
    coarse,eight,dense=images
    # Coarse v1 faded all positive energy to zero. Compare the new resolved
    # signal to the same dense target, independent of any absolute exposure.
    reference=rms(dense)
    error=rms(a-b for a,b in zip(coarse,dense))
    convergence=rms(a-b for a,b in zip(eight,dense))
    require(reference>1e-3 and convergence<.12*reference and error<.45*reference,
            f'Distant mean did not converge or exceeded error budget: {reference}, {convergence}, {error}')
    return dict(distance_m=32,pixels=len(dense),reference_8x_to_16x_rms=convergence,
                dense_rms=reference,coarse_rms_error=error,
                zero_scattering_rms_error=reference,mean_coarse=statistics.mean(coarse),
                mean_dense=statistics.mean(dense),max_error=max(abs(a-b) for a,b in zip(coarse,dense)))

def plate(path, views):
    # All radiance panels share one fixed linear-to-sRGB mapping. Display the
    # isolated radiance change separately, at the same gain across every light.
    def encode(v):
        v=min(1.,max(0.,v))
        return round(255*(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055))
    field=128
    rows=[[(19,24,33)]*(3*field) for _ in range(19)]
    draw_text(rows,3,5,'WATERFALL / PRODUCTION VERTEX + FRAGMENT')
    for label,(off,on) in views:
        header=[[(19,24,33)]*(3*field) for _ in range(16)]
        for i,text in enumerate((label+' OFF','ACTIVE','LUMA DELTA X4')):
            draw_text(header,field*i+3,4,text)
        rows.extend(header)
        for y in reversed(range(8,136)):
            a,b=off[y][8:136],on[y][8:136]
            rows.append([tuple(encode(v) for v in p[:3]) for p in a+b]+[
                (encode(4*abs(luma(v)-luma(u))),)*3 for u,v in zip(a,b)])
    png(path,rows)



def falling_render_id(shaders):
    # The installed fluid dispatch normalizes falling water to render level 8.
    # Both historical unsplit maps and the pack's explicit per-state tokens occur.
    properties = parse_properties((shaders/'block.properties').read_text(encoding='utf8'))
    tokens = {'minecraft:water', 'minecraft:water:level=8'}
    matches = [int(key[6:]) for key, value in properties.items()
               if key.startswith('block.') and tokens.intersection(value.split())]
    require(len(matches)==1, 'Expected one material mapping for falling water in '+str(shaders))
    return matches[0]


def compare_release(runner, pack, candidate):
    # Falling and lateral flow used to share 10001. Hold the represented
    # physical block constant across the old and new Iris material mappings.
    unpack = runner.scratch / 'release'
    with ZipFile(pack) as archive:
        require(archive.testzip() is None,'Baseline ZIP failed CRC')
        for entry in archive.infolist():
            if entry.is_dir() or not entry.filename.startswith('shaders/'): continue
            dst = (unpack/entry.filename).resolve()
            require(dst.is_relative_to(unpack),'Invalid path in baseline pack')
            dst.parent.mkdir(parents=True,exist_ok=True)
            with dst.open('xb') as out: out.write(archive.read(entry))
    baseline = unpack/'shaders'
    require((baseline/'gbuffers_water.vsh').is_file(),'Missing water vertex shader in baseline')
    faces = [Face('fall-front'),Face('fall-top',side='top'),Face('glass',material=-1,fluid=-1)]
    frames = []
    digests = []
    material_ids = [falling_render_id(shaders) for shaders in (baseline,candidate)]
    for shaders,water_id,prefix in zip((baseline,candidate),material_ids,('old-','new-')):
        compile_glsl.SHADERS=validate_gpu.SHADERS=shaders
        compile_glsl.expand.cache_clear()
        runner.terrain_programs={}
        digests.append(shader_digest())
        buffers = []
        for physical in faces:
            material = water_id if physical.material==10006 else physical.material
            face = replace(physical,label=prefix+physical.label,material=material)
            buffers.append([render_case(runner,face,0,TIME,slot,color_format='RGBA16F') for slot in (0,1,2)])
        frames.append(buffers)
    checks=[]
    for face,prior,now in zip(faces,*frames):
        labels=['scene_rgba16f','normal_depth_rgba32f','ownership_rgba8']
        for label,old,new in zip(labels,prior,now):
            require(old==new,face.label+' differs in release comparison: '+label)
        checks.append(dict(face=face.label,prior_material=material_ids[0] if face.material==10006 else face.material,
                           current_material=material_ids[1] if face.material==10006 else face.material,exact_attachments=labels))
    return dict(ok=True,shader_sha256=digests[1],baseline_shader_sha256=digests[0],
                archive_sha256=hashlib.sha256(pack.read_bytes()).hexdigest(),archive=pack.name,
                size=[SIZE,SIZE],gl=runner.gl,comparisons=checks,
                scope='Existing release vs new pack with waterfall streaks explicitly off. Same physical geometry and baked light, old/new fluid IDs. Compares all native values from the scene color, normal/depth and ownership attachments.')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--plate',type=Path)
    parser.add_argument('--baseline-zip',type=Path,help='Compare a prior pack at setting zero and write only a JSON report')
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    out=args.report.resolve()
    require(not out.exists(),'Use a fresh report path')
    shader_path=args.shaders.resolve()
    if args.baseline_zip:
        require(args.plate is None,'Baseline comparison produces JSON only')
        with tempfile.TemporaryDirectory(dir=compile_glsl.ROOT.parent,prefix='waterfall-baseline-') as work:
            runner=Runner(Path(work),args.cxx)
            result=compare_release(runner,args.baseline_zip,shader_path)
        require(shader_digest()==result['shader_sha256'],'Candidate changed during comparison')
        with out.open('x',encoding='utf-8') as stream: json.dump(result,stream,indent=2,allow_nan=False)
        print('PASS release comparison',result['shader_sha256'])
        return
    require(args.plate is not None,'Provide --plate for the rendering suite')
    figure=args.plate.resolve()
    require(not figure.exists() and figure!=out,'Use fresh distinct output paths')
    compile_glsl.SHADERS=shader_path
    validate_gpu.SHADERS=shader_path
    digest=shader_digest()
    positive=Face('day')
    cases=[(positive,True),(replace(positive,label='torch',light=(1.,0.),lamp=(1.,.64,.25)),True),
           (replace(positive,label='rain',rain=.9),True),
           (replace(positive,label='unlit',light=(0.,0.),lamp=(.12,.15,.2)),False),
           (replace(positive,label='ordinary-bank',material=10001),False),
           (replace(positive,label='fall-top',side='top'),False),
           (replace(positive,label='back-quad',side='reversed'),False),
           (replace(positive,label='inside-quad',side='inside'),False),
           (replace(positive,label='glass',material=-1,fluid=-1),False),
           (replace(positive,label='nonfluid',fluid=-1),False)]
    with tempfile.TemporaryDirectory(dir=compile_glsl.ROOT.parent,prefix='waterfall-render-') as work:
        runner=Runner(Path(work),args.cxx)
        runner.terrain_programs={}
        records=[];views=[]
        for face,active in cases:
            entry,images=measure_case(runner,face,active)
            records.append(entry)
            if face.label in ('day','torch','ordinary-bank'): views.append((face.label.upper(),images))
            print(face.label,entry['changed_pixels'],entry['luma_rms_change'],flush=True)
        motion=motion_test(runner,positive,views[0][1])
        spatial=spatial_test(runner)
        far=far_reference(runner)
        info=runner.gl
    require(shader_digest()==digest,'Shaders changed during readback')
    report=dict(ok=True,shader_sha256=digest,gl=info,size=[SIZE,SIZE],options=OPTIONS,
                cases=records,motion=motion,spatial=spatial,far_reference=far,
                scope='Native full vertex/fragment pair with per-block terrain triangles, material ID, fluid flag, packed mid-block, normals, two UV sets and camera matrices. Fixed materials/lightmap. Tests source radiance before native transparency blending. No Minecraft/Sodium frame, scene sorting or FPS claim.')
    plate(figure,views)
    with out.open('x',encoding='utf-8') as f: json.dump(report,f,indent=2,allow_nan=False)
    print('PASS',digest)


if __name__=='__main__':
    main()
