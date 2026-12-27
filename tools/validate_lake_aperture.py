"""Measure the production lake aperture falloff against a real OpenGL driver."""
from pathlib import Path
import argparse,json,math,shutil,sys,tempfile
here=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--tools',type=Path,default=here);p.add_argument('--shaders',type=Path,default=here.parent/'shaders')
p.add_argument('--report',type=Path,required=True);a=p.parse_args();out=a.report.resolve()
if out.exists():raise FileExistsError(out)
sys.path.insert(0,str(a.tools.resolve()))
import compile_glsl as c,validate_gpu as g
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
c.SHADERS=g.SHADERS=a.shaders.resolve()
base=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_LAKE_GUARD=1,WATER_SCREEN_REFLECTIONS=1)
fs='#version 330 compatibility\n'+c.expand(c.SHADERS/'lib/water_optics_settings.glsl')+'\n'+c.expand(c.SHADERS/'lib/water_screen_reflection.glsl')+"""
uniform float eyeStep;
layout(location=0) out vec4 color;
void main(){
    // Centred and quantized light transforms agree on the middle of a block.
    // Test both edges of the aperture; each pixel advances one eighth of a metre.
    float x=(gl_FragCoord.x-512.5)*.125;
    vec3 player=vec3(x-eyeStep,0.,0.);
    vec4 clip=shadowProjection*(shadowModelView*vec4(player,1.0));
    vec3 uv=clip.xyz*.5+.5;
    float margin=waterLakeApertureMargin(uv,ivec2(2048));
    color=vec4(smoothstep(1.5,8.5,margin),margin,x,1);
}
"""
def mat(dx):
 return ((1,0,0,dx),(0,1,0,0),(0,0,1,0),(0,0,0,1))
proj=((1/64,0,0,0),(0,1/64,0,0),(0,0,1/128,0),(0,0,0,1))
inv=((64,0,0,0),(0,64,0,0),(0,0,128,0),(0,0,0,1))
with tempfile.TemporaryDirectory(dir=out.parent,prefix='lake-aperture-') as td:
 r=g.Runner(Path(td),shutil.which('g++') or r'C:\msys64\ucrt64\bin\g++.exe')
 pair=r.pair('composite1',base,fs);images={}
 for dx,eye in [(.9999,-.0001),(-.9999,.0001),(0.,0.),(18.,0.),(-1.0001,-.0001),(-2.9999,.0001)]:
  if dx in (-2.9999,-1.0001):world=(-57.9999 if dx < -2. else -58.0001)
  else:world=58.+eye if eye else 59.
  u=[('cameraPositionInt','i3',(math.floor(world),1,1)),('cameraPositionFract','f3',(world%1.,0.,0.)),('shadowProjection','m4',matrix_uniform(proj)),('shadowProjectionInverse','m4',matrix_uniform(inv)),
      ('shadowModelView','m4',matrix_uniform(mat(dx))),('eyeStep','f1',(eye,))]
  images[dx]=r.render('native aperture',pair,1025,1,uniforms=u)[0]
 dif=max(abs(a[0]-b[0]) for a,b in zip(images[.9999],images[-.9999]))
 require(dif<.00008,'World-stable band moved across a real two-metre lattice snap')
 neg=max(abs(a[0]-b[0]) for a,b in zip(images[-2.9999],images[-1.0001]))
 require(neg<.00009,'Negative signed-remainder grid lost stability')
 center=images[0.];mid=[q for q in center if 0.<q[0]<1.]
 require(110<=len(mid)<=114 and all(a[0]>=b[0] for a,b in zip(center[512:],center[513:])),'Expected monotone physical falloff')
 require(all(q[0]==1 for q in center if abs(q[2])<50.) and all(q[0]==0 for q in center if abs(q[2])>=60.),'Wrong interior or edge weights')
 # In a nonstandard frustum, the true geometric boundary still limits confidence.
 require(any(q[0]>.95 for q in images[18.] if 0.<q[2]<30.),'Off-centre crop lost its valid inner region')
 require(all(q[0]==0 for q in images[18.] if q[2]>46.),'Off-axis light crop escaped its physical limit')
 with out.open('x',encoding='utf8') as f:json.dump(dict(ok=True,shader_sha256=g.shader_digest(),gl=r.gl,readbacks=6150,negative_peak_weight_jump=neg,step_m=.125,source_eye_motion_m=.0002,light_center_jump_m=2.,peak_weight_jump=dif,transition_pixels=len(mid),interior_exact=True,outside_or_unknown_zero=True),f,indent=2)
