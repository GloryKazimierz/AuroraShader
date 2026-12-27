"""Actual water capture/composite/final: 3 views x 3 times x W2/M6/M6B.
Authored geometry and source textures; not Minecraft/Iris screenshots or FPS.
"""
import argparse,hashlib,json,shutil,tempfile,subprocess
from pathlib import Path
from compile_glsl import ROOT,SHADERS,expand,configure
from validate_gpu import Runner,require,write_text,half,shader_digest
from validate_gpu_water_fft_dynamics import read as read_field, f32
from validate_gpu_water_fft import OPTIONS as FFT_OPTIONS
from validate_water_fft_integration import expanded
from validate_gpu_water_transport import FORMATS
import render_water_bench as bench
from render_water_bench import WIDTH,HEIGHT,WATER_VERTEX,png,display_rows,draw_text,finite_image

OPTIONS=dict(WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_COMPUTE_SHADERS=True,
             IRIS_FEATURE_CUSTOM_IMAGES=True,WATER_FFT=1,WATER_FOAM=1,WATER_CELESTIAL_GLINT=1,
             WATER_REFRACTION=0,WATER_REFLECTION_STRENGTH=.5,WATER_SCREEN_REFLECTIONS=1,WATER_TRACE_TILES=0,
             WATER_WAVE_STRENGTH=.6,WATER_FLOW=0,WATER_INTERACTIONS=0,WATER_CAUSTICS=0,
             WATER_BODY=0,WATER_UNDERWATER=0,WATER_BIOLUMINESCENCE=0,FOG_ENABLED=0,SHADOWS_ENABLED=False,BLOOM_ENABLED=0,AURORA_ENABLED=0,SCENE_COLOR_MODE=1,DEBUG_VIEW=0)


def capture(runner,pitch,seconds,frame,fft,index,authored=None):
 if authored is None: authored=bench.make_scene(pitch)
 mask=authored['mask'];height,width=len(mask),len(mask[0])
 common={n:(n,k,v) for n,k,v in authored['uniforms']}
 common['frameTimeCounter']=('frameTimeCounter','f1',(seconds,))
 vertex=runner.scratch/('gallery-plane-{}.vert'.format(index))
 declarations='out vec2 lmcoord,texcoord;out vec4 glcolor;out vec3 normalView;flat out int waterSurface;'
 setup='texcoord=gl_MultiTexCoord0.xy;lmcoord=vec2(.5/16.,15.5/16.);glcolor=vec4(1);normalView=benchNormal;waterSurface=1;'
 write_text(vertex,WATER_VERTEX.replace('void main() {',declarations+'\nvoid main() {'+setup))
 atlas=[[(.18,.32,.38,.55 if p[0] else 0.) for p in row] for row in mask]
 textures=[('gtexture',atlas,'RGBA32F'),('lightmap',[[(1,1,1,1)]],'RGBA32F'),
           ('colortex5',authored['color'],'RGBA16F'),('colortex6',authored['depth'],'R32F'),
           ('depthtex1',authored['depth'],'R32F'),('depthtex2',authored['depth'],'R32F')]
 if fft:textures.append(('waterFftOutputSampler',frame['field'],'RGBA32F'))
 _,fragment=runner.pair('gbuffers_water',dict(OPTIONS,WATER_FFT=fft,WATER_SCREEN_REFLECTIONS=0))
 uniforms=list(common.values());optional=[n for n,_,_ in uniforms]+[n for n,_,_ in textures]
 data=[runner.render('gallery actual water capture',(vertex,fragment),width,height,textures,uniforms,optional=optional,
                     extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),read_target=slot) for slot in (0,1,2)]
 native,record,count=data;color=[];depth=[];water=0
 for y in range(height):
  crow=[];drow=[]
  for x in range(width):
   background=authored['color'][y][x]
   if mask[y][x][0]:
    water+=1;require(record[y][x][3]!=-13 and count[y][x][0]>0,'Missing actual water metadata')
    alpha=native[y][x][3]
    crow.append(tuple(half(max(0.,native[y][x][c]*alpha+background[c]*(1-alpha))) for c in range(3))+(1.,))
    drow.append((record[y][x][3],0,0,1))
   else:
    require(native[y][x][3]==-13,'Atlas hole failed to discard')
    record[y][x]=(0,0,0,0);count[y][x]=(0,0,0,0);crow.append(background);drow.append(authored['depth'][y][x])
  color.append(crow);depth.append(drow)
 uniforms=[common[n] for n in ('gbufferProjection','gbufferProjectionInverse','gbufferModelViewInverse','upPosition','sunPosition',
             'fogColor','hasSkylight','hasCeiling','isEyeInWater','blindness','darknessFactor','rainStrength','eyeBrightnessSmooth',
             'cameraPositionInt','cameraPositionFract','frameTimeCounter')]
 uniforms += [('shadowLightPosition','f3',common['sunPosition'][2]),('moonPhase','i1',(0,))]
 textures={'colortex0':color,'colortex5':authored['color'],'colortex6':authored['depth'],'colortex7':record,'colortex8':count,
           'colortex9':[[(.25,0,0,1)]*width for _ in range(height)],'depthtex0':depth,'depthtex1':authored['depth']}
 return dict(textures=textures,uniforms=uniforms,water_pixels=water,mask=mask)


def gallery(runner,native,times,output,baseline):
 # Fixed world sun across all camera angles and frames, also used when authoring
 # opaque source radiance. This places a reflection path within all three views.
 bench.SUN=bench.unit((.15,.6,-.785))
 sheet=[[(19,24,31)]*(WIDTH*3) for _ in range(25+9*(HEIGHT+22))]
 draw_text(sheet,5,7,'NATIVE GLSL / SYNTHETIC WATER / W2 - M6 - M6B / NOT MINECRAFT')
 cases=[];counter=0
 for view_index,(label,pitch) in enumerate(bench.CAMERAS):
  for time_index,frame_index in enumerate((1,2,4)):
   seconds=times[frame_index];frame=native[frame_index];scenes={}
   for fft in (0,1):
    counter+=1;scenes[fft]=capture(runner,pitch,seconds,frame,fft,counter)
   images=[];linear=[]
   for variant in ('W2','M6','M6B'):
    fft=int(variant!='W2');scene=scenes[fft];opts=dict(OPTIONS,WATER_FFT=fft)
    texture_list=[(n,img,FORMATS[n]) for n,img in scene['textures'].items()]
    if variant=='M6B':texture_list += [('waterFftDisplacementSampler',frame['displacement'],'RG32F'),
             ('waterFftPreviousDisplacementSampler',frame['previous'],'RG32F'),('waterFftMomentSampler',frame['moments'],'RGBA32F')]
    # The prior M6 release deliberately used identity foam flow and base glint
    # roughness. Feed its actual program the SAME native captured FFT surface.
    previous=expanded(baseline/'composite1.fsh',baseline) if variant=='M6' else None
    pair=runner.pair('composite1',opts,wrapper=previous)
    uniforms=scene['uniforms'];optional=[n for n,_,_ in uniforms]+[n for n,_,_ in texture_list]
    rgb=runner.render('gallery actual resolve '+variant,pair,WIDTH,HEIGHT,texture_list,uniforms,optional=optional)
    require(finite_image(rgb),'Nonfinite full-water output');linear.append(rgb)
    image=runner.render('gallery actual final',runner.pair('final',dict(BLOOM_ENABLED=0)),WIDTH,HEIGHT,[('colortex0',rgb,'RGBA32F')])
    require(finite_image(image),'Nonfinite display output');images.append(image)
    filename='{}_t{}_{}.png'.format(label.lower(),int(seconds),variant.lower());png(output/filename,display_rows(image))
    row=view_index*3+time_index;x=len(images)*WIDTH-WIDTH;y=25+row*(HEIGHT+22)
    draw_text(sheet,x+4,y+7,label+' T'+str(int(seconds))+' / '+variant)
    for dy,pixels in enumerate(display_rows(image)):sheet[y+22+dy][x:x+WIDTH]=pixels
   require(all(a[3]==b[3] for ar,br in zip(linear[1],linear[2]) for a,b in zip(ar,br)),'M6B changed alpha')
   require(all(a==b for y,(ar,br) in enumerate(zip(linear[1],linear[2])) for x,(a,b) in enumerate(zip(ar,br)) if not scenes[1]['mask'][y][x][0]),'M6B changed nonwater pixel')
   changed=sum(max(abs(a-b) for a,b in zip(p[:3],q[:3]))>1e-6 for ar,br in zip(images[1],images[2]) for p,q in zip(ar,br))
   delta=max(abs(a-b) for ar,br in zip(images[1],images[2]) for p,q in zip(ar,br) for a,b in zip(p[:3],q[:3]))
   cases.append(dict(view=label,pitch=pitch,seconds=seconds,water_pixels=scenes[1]['water_pixels'],changed_M6B_display_pixels=changed,max_display_change=delta))
   print('Gallery',label,seconds,'M6B changed',changed,flush=True)
 require(any(c['changed_M6B_display_pixels']>0 for c in cases),'M6B made no visible change')
 png(output/'contact_sheet.png',sheet)
 return dict(cases=cases,sun_world=list(bench.SUN),options=OPTIONS,resolution=[WIDTH,HEIGHT],variants=['W2 six waves','M6 spectral normals, shore-only foam/base roughness','M6B spectral foam/global filtered power'],
             resolve_program='composite1', baseline_commit='5ab6f4c085e6c2e8a50d2a542a5067d8640020ef', scope='Actual water fragment capture -> current production composite1 -> final; refraction explicitly disabled to isolate spectral deformation/highlights; authored analytic geometry/radiance, explicit CPU source-alpha composition. No Minecraft/Iris runtime, actual transparent sorting, geometry displacement, visual temporal stability or FPS claim.')


def native_frames(runner,cxx,times=(0.,2.,17.,17.+1/60.,48.,600.,3599.984375,0.)):
 # Reuse the cumulative seven-image harness and production compute programs.
 # Full independent DFT/speed/mode validation is a separate completed suite.
 executable=runner.scratch/'gallery-compute.exe'
 built=subprocess.run([cxx,'-std=c++17','-O2','-Wall','-Wextra','-Wpedantic','-static',str(ROOT/'tools/gpu_fft_dynamics_harness.cpp'),'-lopengl32','-lgdi32','-luser32','-o',str(executable)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8',timeout=120,env=runner.environment)
 require(built.returncode==0 and not built.stdout.strip(),'Compute build failed/warned: '+built.stdout)
 paths=[]
 for program in ('setup','begin','begin1','begin2'):
  p=runner.scratch/(program+'.comp');write_text(p,configure(expand(SHADERS/(program+'.csh')),FFT_OPTIONS));paths.append(p)
 output=runner.scratch/'images';output.mkdir()
 times=tuple(map(f32,times))
 result=subprocess.run([str(executable),'--run']+list(map(str,paths))+[str(output)]+list(map(str,times)),stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',timeout=90,env=runner.environment)
 require(result.returncode==0 and not result.stderr.strip(),result.stdout+result.stderr)
 driver=json.loads(result.stdout);require(driver['ok'] and driver['frames']==len(times),'Incomplete compute frames')
 layout = {526400:(128,2), 592992:(192,3)}
 require(driver['image_bytes'] in layout, 'Unknown spectral atlas layout')
 field_width, moment_width = layout[driver['image_bytes']]
 sizes = {'seed': (128,64), 'field': (field_width,64), 'displacement': (128,64),
          'previous': (128,64), 'moments': (moment_width,66)}
 frames = [{kind:read_field(output/(kind+'-{}.raw'.format(i)),*shape)
            for kind,shape in sizes.items()} for i in range(len(times))]
 for i,frame in enumerate(frames):
  require(all(finite_image(frame[k]) for k in frame),'Nonfinite compute field')
  require(frame['moments'][65][0]==(times[i],times[i-1] if i else 0.,1.,1. if i else 0.),'Compute timestamp differs')
  if i:require(frame['previous']==frames[i-1]['displacement'],'Previous displacement changed')
 return frames,times,driver


def main():
 parser=argparse.ArgumentParser();parser.add_argument('--expected-digest',required=True);parser.add_argument('--output',required=True);parser.add_argument('--baseline',required=True);parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe');args=parser.parse_args()
 before=shader_digest();require(before==args.expected_digest,'Cumulative shader digest differs from requested frozen revision')
 baseline=Path(args.baseline).resolve();require((baseline/'composite1.fsh').is_file(),'M6 Git5ab6f4c composite1 baseline required')
 base_hash={str(p.relative_to(baseline)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in baseline.rglob('*') if p.is_file()}
 output=(ROOT/args.output).resolve();require(ROOT.resolve() in output.parents and not output.exists(),'New candidate output directory required');output.mkdir(parents=True)
 scratch=Path(tempfile.mkdtemp(prefix='.m6b-gallery-',dir=str(ROOT))).resolve()
 try:
  runner=Runner(scratch,args.cxx);frames,times,driver=native_frames(runner,args.cxx)
  report=gallery(runner,frames,times,output,baseline)
  require(before==shader_digest(),'Shader changed during gallery')
  require(base_hash=={str(p.relative_to(baseline)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in baseline.rglob('*') if p.is_file()},'M6 baseline changed during gallery')
  report.update(shader_digest=before,baseline_sha256=base_hash,gl=runner.gl,compute=driver,compute_times=times,
                script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),compute_harness_sha256=hashlib.sha256((ROOT/'tools/gpu_fft_dynamics_harness.cpp').read_bytes()).hexdigest())
  write_text(output/'report.json',json.dumps(report,indent=2)+'\n')
 finally:
  require(scratch.parent==ROOT.resolve() and scratch.name.startswith('.m6b-gallery-'),'Unsafe scratch cleanup');shutil.rmtree(str(scratch))

if __name__=='__main__':main()
