"""GPU elapsed time for the actual water geometry program, 1280 x 720 terrain mesh."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import struct
import tempfile

import compile_glsl
import validate_gpu
from compile_glsl import ROOT
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_waterfall import Face, OPTIONS, mesh
from validate_foliage import IDENTITY4
from validate_gpu_depth import matrix_uniform
from validate_water_depth import inverse_matrix, perspective_matrix

WIDTH,HEIGHT = 1280,720
PIXELS = WIDTH*HEIGHT
COVERED = WIDTH*640


def measure(runner, face):
    target = runner.scratch
    projection = perspective_matrix(math.degrees(2*math.atan(2.25/4.)),WIDTH/HEIGHT,.05,128.)
    geometry=target/(face.label+'.mesh')
    mesh(geometry,face,projection,IDENTITY4,columns=range(-4,4))
    uniforms = [('gbufferProjectionInverse','m4',matrix_uniform(inverse_matrix(projection))),
                ('gbufferModelViewInverse','m4',matrix_uniform(IDENTITY4)),('upPosition','f3',(0.,100.,0.)),
                ('sunPosition','f3',(21.,82.,54.)),('viewWidth','f1',(WIDTH,)),('viewHeight','f1',(HEIGHT,)),
                ('cameraPositionInt','i3',(32,64,16)),('cameraPositionFract','f3',(0.,0.,0.)),
                ('frameTimeCounter','f1',(17.,)),('blendFunc','i4',(770,771,1,771)),
                ('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),('isEyeInWater','i1',(0,)),
                ('blindness','f1',(0.,)),('darknessFactor','f1',(0.,)),('rainStrength','f1',(0.,)),
                ('eyeBrightnessSmooth','i2',(240,240)),('fogColor','f3',(.24,.35,.42))]
    bindings=['uniform '+quote(n)+' '+k+' '+' '.join(map(str,v)) for n,k,v in uniforms]
    for name,color in [('gtexture',(.23,.45,.49,.625)),('lightmap',(*face.lamp,1.))]:
        raw=target/(face.label+name+'.raw')
        raw.write_bytes(struct.pack('<4f',*color))
        bindings.append('texture '+quote(name)+' 1 1 RGBA32F '+quote(raw))
    def draw(setting,mode,label):
        vertex,fragment=runner.terrain_programs[setting]
        image=target/(face.label+'-'+label+'.raw')
        manifest=image.with_suffix('.txt')
        fields=['shaders '+quote(vertex)+' '+quote(fragment),
                'target {} {} RGBA16F {}'.format(WIDTH,HEIGHT,quote(image)),
                'color_target 1 7 RGBA32F','color_target 2 1 RGBA8','read_target 0',
                'terrain_mesh '+quote(geometry),*bindings]
        write_text(manifest,'\n'.join(fields)+'\n')
        result=runner.call(mode,manifest)
        require(result['width']==WIDTH and result['height']==HEIGHT and result['read_format']=='RGBA16F',
                'Wrong geometry or target format')
        return image,result

    # Separate, ordinary non-timed draws use immediate-mode block vertices.
    # Timed VBO draws must reproduce each pixel from that independent input path.
    reference={s:draw(s,'--render','reference-'+str(s))[0] for s in (0,2)}
    raw0,raw2=(reference[s].read_bytes() for s in (0,2))
    require(len(raw0)==len(raw2)==16*PIXELS,'Missing framebuffer pixels')
    changed=covered=0
    maximum=0.
    for p,q in zip(struct.iter_unpack('<4f',raw0),struct.iter_unpack('<4f',raw2)):
        require(p[3]==q[3] and math.isfinite(p[3]),'Coverage or alpha drift')
        if p[3]==.625:
            covered+=1
            require(all(math.isfinite(v) for v in (*p[:3], *q[:3])),'Nonfinite scene color')
            if p != q:
                changed += 1
                maximum = max(maximum, *(abs(a-b) for a,b in zip(p[:3],q[:3])))
        else:
            require(p[3]==-13. and p==q,'Unwritten border changed')
    require(covered==COVERED,'Unexpected rasterized sheet pixel count')
    require(changed>covered//4 if face.label=='day-falls' else changed==0,
            'Unexpected active area for '+face.label)
    hashes={s:hashlib.sha256(buf).hexdigest() for s,buf in ((0,raw0),(2,raw2))}
    groups={0:[],2:[]}
    order=[]
    for i,setting in enumerate((0,2,2,0)):
        resource,run=draw(setting,'--time-render',str(i))
        require(hashlib.sha256(resource.read_bytes()).hexdigest()==hashes[setting],
                'Timed vertex-buffer rendering diverged from ordinary vertex input')
        times=[sample/1e6 for sample in run['gpu_nanoseconds']]
        require(len(times)==25 and all(math.isfinite(x) and x>0 for x in times),'Invalid time query')
        median=statistics.median(times)
        groups[setting].append(median)
        order.append(dict(setting=setting,samples_ms=times,median_ms=median))
    percentiles={}
    for setting in (0,2):
        samples=[t for run in order if run['setting']==setting for t in run['samples_ms']]
        quantiles=statistics.quantiles(samples,n=100,method='inclusive')
        percentiles[setting]=dict(n=len(samples),p05_ms=quantiles[4],median_ms=statistics.median(samples),
                                  p95_ms=quantiles[94])
    result=dict(sample_percentiles=percentiles,covered_pixels=covered,changed_rgb_pixels=changed,alpha_exact=True,max_rgb_delta=maximum,
                timed_matches_ordinary=True,ordered_runs=order,source_rgba_sha256=hashes,
                difference_mean_run_medians_ms=statistics.mean(groups[2])-statistics.mean(groups[0]))
    print(face.label,groups,result['difference_mean_run_medians_ms'],changed,flush=True)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    parser.add_argument('--report',required=True,type=Path)
    args=parser.parse_args()
    destination=args.report.resolve()
    require(not destination.exists(),'Use a new report path')
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    digest=shader_digest()
    with tempfile.TemporaryDirectory(prefix='waterfall-timer-',dir=ROOT.parent) as tmp:
        runner=Runner(Path(tmp),args.cxx)
        runner.terrain_programs={s:runner.pair('gbuffers_water',dict(OPTIONS,WATER_FALLING_STREAKS=s))
                                 for s in (0,2)}
        program_hashes={setting:{stage:hashlib.sha256(path.read_bytes()).hexdigest()
                                 for stage,path in zip(('vertex','fragment'),pair)}
                        for setting,pair in runner.terrain_programs.items()}
        faces=[Face('day-falls'),Face('day-still-bank',material=10001),Face('unlit-falls',light=(0.,0.),lamp=(.12,.15,.2))]
        results={face.label:measure(runner,face) for face in faces}
    require(shader_digest()==digest,'Source changed while timing')
    report=dict(ok=True,shader_sha256=digest,gl=runner.gl,viewport=[WIDTH,HEIGHT],water_fraction=COVERED/PIXELS,
                program='gbuffers_water',program_sha256=program_hashes,
                warmup_per_run=6,measured_draws_per_run=25,run_order=[0,2,2,0],options=OPTIONS,cases=results,
                scope='GPU elapsed query encloses one resident VBO draw of 64 triangles through the real gbuffers_water shader. All three output formats active; isolated producer with blending disabled. Mesh parsing, vertex and texture uploads, source expansion, program linking, warmup, readback and output hashing outside the queries. Preconfigured material and local lighting. Single shared Intel GPU session, not a world frame or FPS estimate.')
    with destination.open('x',encoding='utf8') as stream: json.dump(report,stream,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
