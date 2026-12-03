"""Independent water diagnostic4 actual final shader; no visible optical correction."""
import argparse,copy,json,math,re,shutil,tempfile
from pathlib import Path
from compile_glsl import ROOT,SHADERS,expand
from validate_gpu import Runner,require,compare,write_text,shader_digest
from validate_gpu_water_nearclip import World,OPTIONS,capture,camera_uniforms,matrix_shadow
from nearclip_reference import near_point,f32
from render_water_bench import png,draw_text
W,H=64,36
PALETTE={0:tuple(map(f32,(.35,.35,.35))),1:tuple(map(f32,(.88,.65,.24))),2:tuple(map(f32,(.05,.16,.30)))}
SETTINGS=dict(OPTIONS,WATER_NEARCLIP=0,WATER_DIAGNOSTIC=4,DEBUG_VIEW=0)

def baseline_source():
 text=(ROOT/'tools/water_diagnostic_final_baseline.fsh').read_text(encoding='utf-8')
 return re.sub(r'^#include "([^"]+)"\s*$',lambda m:expand(SHADERS/m[1].lstrip('/')),text,flags=re.M)

def inputs(world,shadow,offset):
 eye,uniforms=camera_uniforms(world,offset)
 native=[[(f32(.12),f32(.23),f32(.34),f32(.625))]*W for _ in range(H)]
 data=dict(colortex0=(native,'RGBA32F'),colortex8=([[(0,0,0,0)]*W for _ in range(H)],'RGBA8'),
   colortex9=([[ (.25,0,0,1)]*W for _ in range(H)],'R32F'),
   depthtex0=([[ (.99,0,0,1)]*W for _ in range(H)],'R32F'),depthtex1=([[ (.99,0,0,1)]*W for _ in range(H)],'R32F'))
 data.update({name:(image,format) for name,image,format in shadow})
 uniforms+=matrix_shadow(world)+[('shadowLightPosition','f3',world.light),('upPosition','f3',(0,1,0))]
 return dict(textures=data,uniforms=uniforms,eye=eye)

def render(runner,data,options=None,size=(W,H),baseline=False):
 options=dict(SETTINGS,**(options or {}));pair=runner.pair('final',options,baseline_source() if baseline else None)
 fields=[(n,image,format) for n,(image,format) in data['textures'].items()]
 return runner.render('water diagnostic4 final',pair,*size,fields,data['uniforms'],
   optional=[n for n,_,_ in fields]+[n for n,_,_ in data['uniforms']])

def mode(p):
 for k,color in PALETTE.items():
  if all(abs(p[i]-color[i])<1e-7 for i in range(3)):return k
 raise RuntimeError('Unknown diagnostic color:'+str(p))

def tests(runner,plate):
 accepted=0;total=0;cases=[];strips=[];first=None
 for light in ((.3,.9,.2),(.7,.5,.3),(.9,.2,.1)):
  world=World(light);shadow,_=capture(runner,world);strip=[]
  for offset in (-.04,-.01,0.,.01,.04):
   data=inputs(world,shadow,offset);image=render(runner,data);counts={0:0,1:0,2:0}
   for y,row in enumerate(image):
    for x,p in enumerate(row):
     k=mode(p);counts[k]+=1;total+=1;require(p[3]==f32(.625),'Diagnostic changed alpha')
     if k:
      truth=2 if near_point(data['eye'],x,y)[1]<world.top else 1
      require(k==truth,'Per-pixel medium mismatches independent geometry');accepted+=1
   require(counts[1]+counts[2]>1000,'Evidence path inactive')
   if abs(offset)<=.01:require(counts[1] and counts[2],'Missing split classification')
   cases.append(dict(light=light,offset=offset,counts=counts));strip.append(image)
   if first is None and offset==0:first=(world,shadow,data,image)
  strips.append(strip);print('light direction passed',light,flush=True)
 world,shadow,data,first_image=first;unknown=[]
 controls=[('no-caustics',dict(WATER_CAUSTICS=0)),('no-optics',dict(WATER_OPTICS=0)),
   ('no-feature',dict(IRIS_FEATURE_PER_BUFFER_BLENDING=False)),('no-shadows',dict(SHADOWS_ENABLED=False))]
 for name,options in controls:
  image=render(runner,data,options);require(all(mode(p)==0 for row in image for p in row),name+' not gray');unknown.append(name)
 for name,field,value in (('missing-record','shadowcolor0',(0,0,0,0)),('overlay','colortex8',(1,0,0,0)),
    ('front-mismatch','depthtex0',(.5,0,0,1)),('invalid-share','colortex9',(-1,0,0,1)),
    ('nan-share','colortex9',(float('nan'),0,0,1))):
  broken=copy.deepcopy(data);old,format=broken['textures'][field]
  broken['textures'][field]=([[value]*len(old[0]) for _ in old],format)
  image=render(runner,broken);require(all(mode(p)==0 for row in image for p in row),name+' not gray');unknown.append(name)
 broken=copy.deepcopy(data);broken['uniforms']=[(n,k,(0,0,0) if n=='shadowLightPosition' else v) for n,k,v in data['uniforms']]
 require(all(mode(p)==0 for row in render(runner,broken) for p in row),'Zero raw light direction not gray');unknown.append('zero-raw-light')
 broken=copy.deepcopy(data);image,format=broken['textures']['colortex8'];broken['textures']['colortex8']=([row[:-1] for row in image],format)
 require(all(mode(p)==0 for row in render(runner,broken) for p in row),'Attachment size mismatch not gray');unknown.append('attachment-size')
 # Legacy debug wins; diagnostic0 and existing debug4/7/8/9 match the cumulative baseline.
 bypass=[]
 for diagnostic,debug in ((4,4),(0,0),(4,7),(4,8),(4,9)):
  options=dict(WATER_DIAGNOSTIC=diagnostic,DEBUG_VIEW=debug)
  legacy=copy.deepcopy(data)
  if debug in (7,8,9):
   legacy['textures']['colortex7']=([[(0,0,0,0)]*W for _ in range(H)],'RGBA32F')
   legacy['textures']['depthtex2']=([[(1,0,0,1)]*W for _ in range(H)],'R32F')
  compare(render(runner,legacy,options),render(runner,legacy,options,baseline=True),'legacy final priority');bypass.append([diagnostic,debug])
 scaled=render(runner,data,size=(97,53))
 for y,row in enumerate(scaled):
  for x,p in enumerate(row):
   sx=math.floor((x+.5)*W/97);sy=math.floor((y+.5)*H/53)
   require(p==first_image[sy][sx],'Different output/source viewport selected wrong evidence texel')
 # Demonstrate that requesting diagnostic4 with color option off does not enable
 # the optical replacement in actual composite1.
 from validate_gpu_water_nearclip_color import scene as color_scene,render as render_color
 color_data=color_scene(world,-.01)
 color_output=render_color(runner,color_data,shadow,dict(WATER_DIAGNOSTIC=4,WATER_NEARCLIP=0))
 compare(color_output,color_data['textures']['colortex0'],'diagnostic did not force visible water correction')
 rows=[];scale=3
 for strip in strips:
  header=[[(24,27,33)]*(W*5*scale) for _ in range(14)]
  for i,text in enumerate(('-4 CM','-1 CM','0 CM','+1 CM','+4 CM')):draw_text(header,i*W*scale+4,3,text)
  rows.extend(header)
  for y in range(H-1,-1,-1):
   line=[]
   for panel in strip:
    for p in panel[y]:line.extend([tuple(round(max(0,min(1,v))*255) for v in p[:3])]*scale)
   rows.extend([line]*scale)
 png(plate,rows)
 return dict(samples=total,accepted_medium_pixels=accepted,cases=cases,gray_controls=unknown,
   exact_legacy_pairs=bypass,scaled_viewport_samples=97*53,visible_color_option_off_exact=True,
   palette_display_rgb=PALETTE,scope='Actual final.fsh invokes same-pixel production eye/near classifier using actual shadow.fsh records and authored current opaque metadata. No inferred mask, no color correction, no Minecraft/FPS claim.')

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,default=Path('docs/validation/NEARCLIP_DIAGNOSTIC4_GPU_01.json'));parser.add_argument('--plate',type=Path,default=Path('docs/validation/NEARCLIP_DIAGNOSTIC4_GPU_01.png'));args=parser.parse_args()
 root=ROOT.resolve();report=(root/args.report).resolve();plate=(root/args.plate).resolve();require(root in report.parents and root in plate.parents and not report.exists() and not plate.exists(),'New local outputs required')
 scratch=Path(tempfile.mkdtemp(prefix='nearclip-diagnostic-',dir=root)).resolve();digest=shader_digest()
 try:
  runner=Runner(scratch,r'C:\msys64\ucrt64\bin\g++.exe');result=tests(runner,plate)
  require(shader_digest()==digest,'Source changed');write_text(report,json.dumps(dict(ok=True,shader_sha256=digest,gl=runner.gl,checks=result),indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='cases'},indent=2))
 finally:
  require(scratch.parent==root and scratch.name.startswith('nearclip-diagnostic-'),'Unsafe cleanup');shutil.rmtree(scratch)
if __name__=='__main__':main()
