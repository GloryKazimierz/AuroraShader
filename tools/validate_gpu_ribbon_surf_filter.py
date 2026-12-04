"""Compare moving FFT water against finer spatial samples of the same continuous surface.

Only the reflected-ribbon contribution is evaluated. The production capture and
optical composite run at every resolution. A cropped off-axis projection retains
the full camera's angular pixel size, incl. its derivative-driven FFT band LOD.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import statistics
import tempfile

from compile_glsl import ROOT
from render_water_fft_gallery import native_frames
from render_water_bench import png, draw_text
from validate_gpu import Runner, require, shader_digest, write_text
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import render_resolve
from validate_water_depth import inverse_matrix, perspective_matrix

FULL = (1280, 720)
PITCH = 24.
EYE = 4.
BED = 1.25
FOV = 70.
PATCHES = (((320,180),(160,90)),((320,180),(40,112)),(FULL,(640,360)),
           (FULL,(160,450)),(FULL,(552,492)))
SIZE = 24
TIMES = (17., 17.+1/30., 17.+2/30., 17.+3/30.)
OPTIONS = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, IRIS_FEATURE_COMPUTE_SHADERS=True,
               IRIS_FEATURE_CUSTOM_IMAGES=True, WATER_FFT=1, WATER_OPTICS=1, WATER_WAVES=1,
               WATER_STYLE=1, WATER_SURFACE_DETAIL=1, WATER_WAVE_STRENGTH=.6, WATER_BODY=0,
               WATER_FLOW=0, WATER_INTERACTIONS=0, WATER_FOAM=0, WATER_CELESTIAL_GLINT=0,
               WATER_REFRACTION=0, WATER_SCREEN_REFLECTIONS=0, WATER_TRACE_TILES=0,
               WATER_REFLECTION_STRENGTH=.35, FOG_ENABLED=0, AURORA_ENABLED=1, SKY_STYLE=1,
               WATER_AURORA_REFLECTION=1, AURORA_INTENSITY=.6)

CAPTURE_VERTEX = """#version 330 compatibility
uniform mat4 gbufferProjection, gbufferProjectionInverse;
uniform vec3 upPosition;
uniform float eyeMetres;
out vec2 lmcoord,texcoord;
out vec4 glcolor;
out vec3 normalView;
flat out int waterSurface;
void main() {
    vec4 nearH=gbufferProjectionInverse*vec4(gl_Vertex.xy,-1,1);
    vec3 ray=nearH.xyz/-nearH.z;
    float depth=-gbufferProjection[2][2]-gbufferProjection[3][2]*dot(ray,upPosition)/eyeMetres;
    gl_Position=vec4(gl_Vertex.xy,depth,1);
    texcoord=gl_MultiTexCoord0.xy; lmcoord=vec2(.5/16.,15.5/16.);
    glcolor=vec4(1);normalView=upPosition;waterSurface=1;
}
"""


def unit(v):
    scale=1./math.sqrt(sum(x*x for x in v))
    return tuple(x*scale for x in v)


def camera(full, rect, scale, seconds):
    # clip'=(clip-centre*clip.w)*full/crop. Both resolutions cover exactly
    # the same original subrectangle, including where a subpixel falls.
    width,height=full
    left,bottom,w,h=rect
    proj=[list(row) for row in perspective_matrix(FOV,width/height,.05,256.)]
    for k,(start,span,nominal) in enumerate(((left,w,width),(bottom,h,height))):
        centre=(2*start+span)/nominal-1
        proj[k]=[(a-centre*b)*(nominal/span) for a,b in zip(proj[k],proj[3])]
    c,s=math.cos(math.radians(PITCH)),math.sin(math.radians(PITCH))
    model=((1,0,0,0),(0,c,s,0),(0,-s,c,0),(0,0,0,1))
    up=(0.,c,s)
    return [('gbufferProjection','m4',matrix_uniform(proj)),
            ('gbufferProjectionInverse','m4',matrix_uniform(inverse_matrix(proj))),
            ('gbufferModelViewInverse','m4',matrix_uniform(model)),('upPosition','f3',up),
            ('sunPosition','f3',tuple(-v for v in up)),('shadowLightPosition','f3',up),
            ('viewWidth','f1',(w*scale,)),('viewHeight','f1',(h*scale,)),
            ('eyeMetres','f1',(EYE,)),('frameTimeCounter','f1',(seconds,)),
            ('cameraPositionInt','i3',(12,68,-19)),('cameraPositionFract','f3',(.25,.0,.5)),
            ('fogColor','f3',(.045,.06,.095)),('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),
            ('isEyeInWater','i1',(0,)),('rainStrength','f1',(0.,)),('blendFunc','i4',(770,771,1,771)),
            ('blindness','f1',(0.,)),('darknessFactor','f1',(0.,)),('eyeBrightnessSmooth','i2',(240,240))]


def capture(runner, frame, uniforms, w, h, vertex):
    textures=[('gtexture',[[(.10,.16,.24,.55)]],'RGBA32F'),
              ('lightmap',[[(1.,1.,1.,1.)]],'RGBA32F'),
              ('waterFftOutputSampler',frame['field'],'RGBA32F')]
    _,frag=runner.pair('gbuffers_water',dict(OPTIONS,WATER_REFLECTION_STRENGTH=0.))
    return runner.render('FFT open water surface',(vertex,frag),w,h,textures,uniforms,
                         optional=[n for n,_,_ in uniforms],extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),
                         read_target=1)


def reflected(normal, x, y, full):
    fov=math.tan(math.radians(FOV)*.5)
    incident=unit(((2*x/full[0]-1)*fov*full[0]/full[1],(2*y/full[1]-1)*fov,-1.))
    twice_dot=2*sum(a*b for a,b in zip(incident,normal))
    return tuple(v-twice_dot*n for v,n in zip(incident,normal))


def angle_width(record,x,y,offset,full):
    rays=[]
    for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
        n=record[y+dy][x+dx]
        if not 0 <= n[3] < 1: return None
        rays.append(reflected(n,x+dx+.5+offset[0],y+dy+.5+offset[1],full))
    return math.degrees(max(math.dist(rays[0],rays[1]),math.dist(rays[2],rays[3]))*.5)


def survey(runner,frame,vertex,full):
    w,h=full
    record=capture(runner,frame,camera(full,(0,0,w,h),1,TIMES[0]),w,h,vertex)
    widths=[]
    tiles=[]
    # Representative regular samples across the whole visible water, plus a
    # simple spatial map. Keep below-horizon, well-conditioned front surfaces.
    for y in range(2,h-2,4):
        for x in range(2,w-2,4):
            if not 0<record[y][x][3]<1:continue
            value=angle_width(record,x,y,(0,0),full)
            if value is not None:widths.append(value)
    widths.sort()
    require(len(widths)>1000,'Empty open-water survey')
    for x,y in ((w//2,h//2),(w//8,h*5//8),(w*7//8,h*5//8),(w*3//8,h*3//4),(w//8,h*3//4)):
        values=[]
        for j in range(y-10,y+10):
            for i in range(x-10,x+10):
                a=angle_width(record,i,j,(0,0),full)
                if a is not None:values.append(a)
        if values:tiles.append(dict(centre=[x,y],median_deg=statistics.median(values),above_half_deg=sum(v>.5 for v in values)))
    metrics=dict(viewport=list(full),sample_stride=4,samples=len(widths),
                p50_deg=statistics.median(widths),p95_deg=widths[int(.95*len(widths))],max_deg=widths[-1],
                above_half_deg=sum(v>.5 for v in widths),above_one_deg=sum(v>1. for v in widths),tiles=tiles)

    controls={}
    for viewport,centre in PATCHES:
        if viewport==full:
            cx,cy=centre
            controls[centre]=[row[cx-SIZE//2:cx+SIZE//2] for row in record[cy-SIZE//2:cy+SIZE//2]]
    return metrics,controls


def resolve(runner,record,uniforms,w,h,modes):
    values={n:v for n,_,v in uniforms}
    a=-values['gbufferProjection'][10]
    def bed(raw):return (.5+.5*(a+(2*raw-1-a)*EYE/(EYE+BED)),0.,0.,1.)
    back=[[bed(n[3]) for n in row] for row in record]
    constant=lambda p:[[p]*w for _ in range(h)]
    textures=dict(colortex0=constant((.021,.032,.056,.5)),colortex5=constant((.021,.032,.056,1.)),
                  colortex6=back,depthtex1=back,depthtex0=[[(p[3],0.,0.,1.) for p in row] for row in record],
                  colortex7=record,colortex8=constant((1/255.,0.,1.,0.)),colortex9=constant((0.,0.,0.,1.)))
    scene=dict(width=w,height=h,textures=textures,uniforms=uniforms)
    reference=render_resolve(runner,scene,dict(OPTIONS,WATER_AURORA_REFLECTION=0,WATER_AURORA_FILTER=0))
    images=[]
    for mode in modes:
        image=render_resolve(runner,scene,dict(OPTIONS,WATER_AURORA_FILTER=mode))
        require(all(a[3]==b[3]==.5 for ar,br in zip(image,reference) for a,b in zip(ar,br)),'Water alpha differed')
        images.append([[sum(weight*(p-q) for weight,p,q in zip((.2126,.7152,.0722),a,b))
                        for a,b in zip(ar,br)] for ar,br in zip(image,reference)])
    return images


def reduce_image(image,step):
    return [[sum(sum(row[x:x+step]) for row in image[y:y+step])/(step*step)
             for x in range(0,len(image[0]),step)] for y in range(0,len(image),step)]


def rms(values):
    return math.sqrt(sum(e*e for e in values)/len(values))


def test_patch(runner,vertex,frames,times,full,centre,whole_capture=None):
    x,y=centre;rect=(x-SIZE//2,y-SIZE//2,SIZE,SIZE)
    # Exclude the crop edge from all metrics. Only the interior is independent
    # of per-image borders in the water compositor and in its neighbour checks.
    coords=[(x,y) for y in range(3,SIZE-3) for x in range(3,SIZE-3)]
    errors=[[],[]];temporal=[[],[]];old=None;differences=0;signal=[];convergence=[]
    above=[];present=[];normal_error=depth_error=0.
    for i in range(1,len(times)):
        images=[]
        for scale in (1,4,8):
            uniforms=camera(full,rect,scale,times[i])
            record=capture(runner,frames[i],uniforms,SIZE*scale,SIZE*scale,vertex)
            if scale==1:
                above.extend(angle_width(record,x,y,rect[:2],full) for x,y in coords)
                if i==1 and whole_capture is not None:
                    for yy in range(2,SIZE-2):
                        for xx in range(2,SIZE-2):
                            a,b=record[yy][xx],whole_capture[yy][xx]
                            normal_error=max(normal_error,math.dist(a[:3],b[:3]))
                            depth_error=max(depth_error,abs(a[3]-b[3]))
                    require(normal_error<.0003 and depth_error<5e-7,'Crop no longer matches whole-frame geometry')
            for im in resolve(runner,record,uniforms,SIZE*scale,SIZE*scale,(0,1) if scale==1 else (0,)):
                images.append(reduce_image(im,scale))
        series=[[img[y][x] for x,y in coords] for img in images]
        p,f,ref4,ref8=series
        signal.extend(ref8);convergence.extend(a-b for a,b in zip(ref4,ref8))
        differences+=sum(a!=b for a,b in zip(p,f))
        for k in range(2):
            err=[a-b for a,b in zip(series[k],ref8)]
            errors[k].extend(err)
            if old:temporal[k].extend((a-b)-(c-d) for a,b,c,d in zip(series[k],old[k],ref8,old[3]))
        old=series
        if i==1:present=images
    require(all(a is not None and math.isfinite(a) for a in above),'Missing sampled open water')
    require(all(math.isfinite(a) for a in signal+errors[0]+errors[1]) and max(signal)>1e-5,'No ribbon at this camera')
    return dict(full=list(full),centre=list(centre),samples=len(signal),independent_times=len(times)-1,
                full_to_crop_normal_error=normal_error,full_to_crop_depth_error=depth_error,
                point_rms=rms(errors[0]),filtered_rms=rms(errors[1]),point_peak=max(map(abs,errors[0])),
                filtered_peak=max(map(abs,errors[1])),point_temporal_delta_rms=rms(temporal[0]),
                filtered_temporal_delta_rms=rms(temporal[1]),reference_4x_to_8x_rms=rms(convergence),
                changed_samples=differences,reflected_width_p50_deg=statistics.median(above),
                reflected_width_max_deg=max(above),reference_signal_peak=max(signal)),present



def validate_cases(cases):
    require(all(row['reference_4x_to_8x_rms'] < .15*row['point_rms'] for row in cases),
            'Subpixel reference has not converged enough for these patches')
    broad=cases[1]
    require(broad['changed_samples']>100 and broad['filtered_rms'] < .98*broad['point_rms']
            and broad['filtered_temporal_delta_rms'] < .95*broad['point_temporal_delta_rms'],
            'Wide moving FFT water lost its measured spatial or temporal benefit')
    stress = cases[4]
    require(stress['changed_samples'] > 100 and stress['filtered_rms'] < .8 * stress['point_rms']
            and stress['filtered_temporal_delta_rms'] < .8 * stress['point_temporal_delta_rms']
            and stress['filtered_peak'] < stress['point_peak'],
            'The preselected bright 720p footprint lost its spatial, temporal or peak benefit')
    narrow=cases[2]
    require(narrow['reflected_width_max_deg']<.5 and narrow['changed_samples']==0,
            'Narrow 720p patch should retain the point result')


def plate_rows(case,images):
    # Per-row scales are shared across all radiance columns and both error columns.
    coords=range(3,SIZE-3)
    panel_width=len(coords)*6
    peak=max(images[3][y][x] for y in coords for x in coords)
    err=max(abs(images[k][y][x]-images[3][y][x]) for k in (0,1) for y in coords for x in coords)
    header=[[(17,22,28)]*(5*panel_width) for _ in range(31)]
    desc='{}X{} / PIXEL {},{} / LINEAR LUMA / INDIVIDUAL ROW SCALES'.format(*case['full'],*case['centre'])
    draw_text(header,4,3,desc)
    for j,label in enumerate(('POINT','FILTER','8X8 REFERENCE','POINT ABS ERR','FILTER ABS ERR')):
        draw_text(header,j*panel_width+3,18,label)
    for y in reversed(coords):
        line=[]
        for panel in range(5):
            for x in coords:
                if panel < 3:
                    value=images[(0,1,3)[panel]][y][x]/max(peak,1e-12)
                    intensity=round(255*max(0.,min(1.,value)))
                    color=(intensity,)*3
                else:
                    value=abs(images[panel-3][y][x]-images[3][y][x])/max(err,1e-12)
                    intensity=round(255*min(1.,value))
                    color=(intensity,round(.56*intensity),round(.18*intensity))
                line.extend([color]*6)
        header.extend([line]*6)
    return header


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--plate',type=Path)
    parser.add_argument('--survey',action='store_true')
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    if not args.survey:require(args.report and args.plate,'Report and plate required')
    digest=shader_digest()
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-ribbon-fft-') as name:
        runner=Runner(Path(name),args.cxx)
        vertex=runner.scratch/'plane.vert';write_text(vertex,CAPTURE_VERTEX)
        frames,times,driver=native_frames(runner,args.cxx,(16.,*TIMES))
        surveys=[]; controls={}
        for full in ((320,180),FULL):
            metrics,controls[full]=survey(runner,frames[1],vertex,full)
            surveys.append(metrics)
        print('SURVEY',json.dumps(surveys),flush=True)
        if args.survey:return
        def run_patch(spec):
            full,centre=spec
            # Each native job owns its paths and WGL context. Share only the
            # immutable spectral frames. No elapsed-time metrics use this run.
            with tempfile.TemporaryDirectory(dir=name,prefix='crop-') as crop:
                local=Runner(Path(crop),args.cxx)
                case,images=test_patch(local,vertex,frames,times,full,centre,controls[full][centre])
                require(local.gl==runner.gl,'Different GPU between viewport and crop')
                print('PATCH',case,flush=True)
                return case,images
        rows=[];sheet=[]
        with ThreadPoolExecutor(max_workers=2) as pool:
            for case,images in pool.map(run_patch,PATCHES):
                rows.append(case)
                sheet.extend(plate_rows(case,images))
        validate_cases(rows)
        data=dict(ok=True,shader_sha256=digest,gl=runner.gl,compute=driver['gl'],surveys=surveys,cases=rows,
                  water_strength=.6,pitch_deg=PITCH,eye_height_m=EYE,fov_y_deg=FOV,frame_times=list(times[1:]),
                  selection='Centre and left oblique at both resolutions. The additional 720p stress patch was chosen by the initial field: widest median ray footprint on a sparse grid of visibly emissive sky, before candidate comparisons.',
                  scope='Production GPU FFT, gbuffers_water and composite1. Authored open plane and constant bottom; sky fallback isolated, no SSR/foam/glints. '
                        'Metrics compare isolated linear ribbon luma to unfiltered 8x8 actual subpixel draws; 4x4 convergence reported. Four successive frames, static camera. '
                        'The strata are explicit angular crops; they do not represent all worlds or gameplay FPS. Plate shows the first instant, per-row normalized linear luma and paired absolute error.')
    require(shader_digest()==digest,'Shader changed during experiment')
    report,plate=((ROOT/p).resolve() for p in (args.report,args.plate))
    require(all(ROOT in p.parents and not p.exists() for p in (report,plate)),'Provide fresh outputs in the checkout')
    png(plate,sheet)
    with report.open('x',encoding='utf8') as f:json.dump(data,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
