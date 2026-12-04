"""Rasterize actual shadow capture using packed vertices and real MRT attachments."""
from pathlib import Path
import shutil
import argparse,json,math,struct,sys,tempfile
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--tools',type=Path,default=Path(__file__).resolve().parent)
p.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
p.add_argument('--report',required=True,type=Path)
a=p.parse_args();out=a.report.resolve();assert not out.exists()
sys.path.insert(0,str(a.tools.resolve()))
import compile_glsl as c,validate_gpu as g
from validate_gpu import Runner,require,write_text
from validate_gpu_depth import matrix_uniform
c.SHADERS=g.SHADERS=a.shaders.resolve()
# Top-down orthographic shadow camera so the expected D24 fraction is analytic.
model=((1,0,0,-.5),(0,0,-1,.5),(0,-1,0,0),(0,0,0,1))
inverse=((1,0,0,.5),(0,0,-1,0),(0,-1,0,.5),(0,0,0,1))
proj=((1.5,0,0,0),(0,1.5,0,0),(0,0,.6,0),(0,0,0,1))
opts=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_LAKE_GUARD=1,WATER_OPTICS=1,WATER_SCREEN_REFLECTIONS=1,FOLIAGE_WIND=0,WATER_WAVES=0,WATER_SURFACE_DETAIL=0)
with tempfile.TemporaryDirectory(dir=out.parent,prefix='lake-native-capture-') as t:
 t=Path(t);r=Runner(t,(shutil.which('g++') or r'C:\msys64\ucrt64\bin\g++.exe'));rows=[]
 pair=r.pair('shadow',opts);dual=r.pair('shadow',dict(opts,WATER_CAUSTICS=1))
 for name,material,fluid,height,cut,slope,normal,seen,both in (
  ('full fluid top',10001,1,.875,0,0,1,True,0),('full-height fluid',10001,1,1,0,0,1,True,0),
  ('full over elevated channel',10001,1,.875,0,0,1,True,1),
  ('signed byte 31 inset',10001,1,.875,.014,0,1,True,0),
  ('only original triangle missing corner 1',10001,1,.875,0,0,1,True,0),
  ('only original triangle missing corner 2',10001,1,.875,0,0,1,True,0),
  ('laterally cropped top',10001,1,.875,.18,0,1,False,0),('low partial fluid',10001,1,.25,0,0,1,False,0),
  ('flat normal on sloping actual geometry',10001,1,.78,0,.06,1,False,0),
  ('falling top',10006,1,.875,0,0,1,False,0),('glass',-1,0,.875,0,0,1,False,0),
  ('lower face of elevated channel',10001,1,.875,0,0,-1,False,0),('cutout',10001,1,.875,0,0,1,False,0)):
  lines=[k+' '+' '.join(map(str,matrix_uniform(m))) for k,m in [('projection',proj),('modelview',model)]]
  corners=[(cut,0),(cut,1),(1,1),(1,0)]
  order=(0,1,2,0,2,3)
  if name.endswith('corner 1'):order=(0,1,2)
  if name.endswith('corner 2'):order=(0,2,3)
  for i in order:
   x,z=corners[i];y=height+z*slope
   mid=[math.trunc((.5-v)*64) for v in (x,y,z)]
   row=(x,y,z,0,normal,0,x,z,.5,.5,material,fluid,*mid,0.)
   lines.append('vertex '+' '.join(map(str,row)))
  geom=t/(str(len(rows))+'.mesh');write_text(geom,'\n'.join(lines)+'\n')
  values=[('shadowModelView','m4',matrix_uniform(model)),('shadowModelViewInverse','m4',matrix_uniform(inverse)),('gbufferModelView','m4',matrix_uniform(model)),('gbufferModelViewInverse','m4',matrix_uniform(inverse))]
  img=r.render(name,dual if both else pair,32,32,[('gtexture',[[(1.,1.,1.,0. if name=='cutout' else 1.)]],'RGBA32F')],values,storage='RGBA16' if both else 'R32F',optional=[u[0] for u in values],terrain_mesh=geom,extra_targets=[(1,1,'R32F')] if both else (),read_target=1 if both else 0)
  samples=[img[y][x][0] for x in range(8,24) for y in range(8,24)]
  tags=[];exact_count=0
  if seen:
   exact=.5-.3*height
   words=[struct.unpack('<I',struct.pack('<f',v))[0] for v in samples if v>0.]
   require(bool(words) and all((u&0xf0000000)==0x20000000 for u in words),'Bad finite code '+name)
   require(all(abs(((u>>3)&0xffffff)/16777215.-exact)<1.e-6 for u in words),'Depth mismatch '+name)
   tags=sorted(set(u&7 for u in words if (u&7)<4))
   good=[u for u in words if (u&7)<4];exact_count=sum(bool(u&0x08000000) for u in good)
   require(exact_count==(0 if name=='signed byte 31 inset' else len(good)),'Real integer-corner classification '+name)
   if name.startswith('only original'):
    expected=int(name[-1]);require(tags==[expected] and 80<len(words)<190,'Wrong triangle:'+name+str(tags))
   else:
    require(tags==[1,2] and len(words)==len(samples),'Missing full-quad triangles or samples: '+name+str(tags))
  elif name=='cutout':require(len(set(samples))==1 and samples[0] <= 0.,'Alpha holes wrote data')
  else:require(all(v==0. for v in samples),'False-positive capture '+name)
  rows.append(dict(name=name,active=seen,certified_missing_corners=tags,exact_triangles=exact_count,round_trip_values=sorted(set(samples))[:4],central_pixels=len(samples)))
 # Compare the pack's original ground shadow filters in a scene with both a
 # real opaque bridge and a transparent water sheet. Draw the nonintersecting
 # planar layers in increasing height, including the opaque-only depth snapshot.
 def planar_rect(x0,z0,x1,z1,height,material):
  result=[]
  corners=((x0,z0),(x0,z1),(x1,z1),(x1,z0))
  for index in (0,1,2,0,2,3):
   x,z=corners[index]
   mid=tuple(max(-127,min(127,math.trunc(64*(.5-k)))) for k in (x,height,z))
   result.append('vertex '+' '.join(map(str,(x,height,z,0,1,0,x,z,.5,.5,material,material==10001 and 1 or 0,*mid,0.))))
  return result
 header=[k+' '+' '.join(map(str,matrix_uniform(m))) for k,m in [('projection',proj),('modelview',model)]]
 ground=planar_rect(-1,-1,2,2,0,0)
 liquid=planar_rect(.5,-1,2,2,.375,10001)
 bridge=planar_rect(-1,.35,2,.65,.75,0)
 atlas=[('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')]
 caster_src=c.expand(c.SHADERS/'shadow.fsh')
 assert caster_src.count('    // Rasterization also writes')==1
 caster_src=caster_src.replace('void main() {','layout(location=1) out vec4 physicalDepth;\nvoid main() {').replace('    // Rasterization also writes','    physicalDepth=vec4(gl_FragCoord.z,0,0,1);\n    // Rasterization also writes')
 layers=[]
 for guard,translucent in [(0,False),(1,False),(1,True)]:
  mesh=t/('dry-shadow-'+str(guard)+str(int(translucent))+'.mesh')
  write_text(mesh,'\n'.join(header+ground+(liquid if translucent else [])+bridge)+'\n')
  producer=r.pair('shadow',dict(opts,WATER_LAKE_GUARD=guard,WATER_CAUSTICS=0),caster_src)
  depth=r.render('original dry shadows',producer,48,48,atlas,values,terrain_mesh=mesh,optional=[u[0] for u in values],extra_targets=[(1,1,'R32F')],read_target=1)
  layers.append(depth)
 require(layers[0]==layers[1],'Water guard modified the opaque light depth')
 front_changed=sum(a!=b for l,r0 in zip(layers[1],layers[2]) for a,b in zip(l,r0))
 require(front_changed>500,'The new transparent pass did not substantially change first-layer depth')
 shadow_tests=[]
 kernel='#version 330 compatibility\n'+c.expand(c.SHADERS/'lib/shadow.glsl')+"""
 layout(location=0) out vec4 color;
 void main() {
     vec2 uv=gl_FragCoord.xy/vec2(48.0);
     float groundVisibility=filterShadow(vec3(uv,0.5),0.0001);
     color=vec4(groundVisibility);
 }
 """
 for shape in range(4):
  pictures=[]
  for mode,(first,opaque) in enumerate(((layers[0],layers[0]),(layers[2],layers[1]))):
   program=r.pair('deferred',dict(opts,WATER_LAKE_GUARD=mode,SHADOW_FILTER=shape,SHADOW_SOFTNESS=1),kernel)
   pictures.append(r.render('dry hard and soft shadows',program,48,48,[('shadowtex0',first,'R32F'),('shadowtex1',opaque,'R32F')],optional=['shadowtex0']))
  require(pictures[0]==pictures[1],'Opaque ground shadows changed '+str(shape))
  samples=[p[0] for row in pictures[0] for p in row]
  require(samples.count(0.)>100 and samples.count(1.)>500,'Missing actual illuminated or occluded ground')
  if shape:require(any(0.<x<1. for x in samples),'Missing penumbra')
  shadow_tests.append(dict(filter=shape,identical_pixels=len(samples),shadowed=samples.count(0.),lit=samples.count(1.),partial=sum(0.<x<1. for x in samples)))
 report=dict(ok=True,gl=r.gl,shader_sha256=g.shader_digest(),cases=rows,original_ground_filters=shadow_tests,changed_first_layer_pixels=front_changed,scope='Real pack shadow vertex and fragment, packed Sodium-style material and midpoint bytes. Raw R32F single and combined RGBA16/R32F two-target writes.')
 with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2)
 print(out,len(rows))
