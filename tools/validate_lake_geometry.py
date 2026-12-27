"""Exercise finite-ray and solid-visibility counterexamples against the production GLSL predicate."""
import shutil
import argparse,json,math,struct,sys,tempfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--tools',type=Path,default=Path(__file__).resolve().parent)
p.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
p.add_argument('--report',required=True,type=Path)
a=p.parse_args();out=a.report.resolve();assert not out.exists()
sys.path.insert(0,str(a.tools.resolve()))
import compile_glsl as c,validate_gpu as g
from validate_gpu import Runner,require
from validate_gpu_depth import matrix_uniform
c.SHADERS=g.SHADERS=a.shaders.resolve()
I=((1,0,0,0),(0,1,0,0),(0,0,1,0),(0,0,0,1))
# Top-down independent light; central view below uses an off-axis perspective camera.
sm=((1,0,0,0),(0,0,1,8),(0,-1,0,0),(0,0,0,1))
si=((1,0,0,0),(0,0,-1,0),(0,1,0,-8),(0,0,0,1))
sp=((.125,0,0,0),(0,.125,0,0),(0,0,.25,0),(0,0,0,1))
spi=((8,0,0,0),(0,8,0,0),(0,0,4,0),(0,0,0,1))
opts=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_LAKE_GUARD=1,WATER_SCREEN_REFLECTIONS=1,WATER_TRACE_TILES=0)
fs='#version 330 compatibility\n'+c.expand(c.SHADERS/'lib/water_optics_settings.glsl')+'\n'+c.expand(c.SHADERS/'lib/water_screen_reflection.glsl')+"""
uniform vec3 start, origin, direction, end;
layout(location=0) out vec4 color;
void main(){float weight;bool proven=waterLakeSubmergedHit(start,origin,direction,ivec2(0),end,weight);color=vec4(float(proven),weight,0,1);}
"""
def code(d,missing,exact=False):
 return struct.unpack('<f',struct.pack('<I',0x20000000 | (0x08000000 if exact else 0) | (int(round(d*16777215.))<<3) | missing))[0]
def d(y):return .5-y*.125

with tempfile.TemporaryDirectory(dir=out.parent,prefix='lake-proof-') as t:
 t=Path(t);r=Runner(t,(shutil.which('g++') or r'C:\msys64\ucrt64\bin\g++.exe'));pair=r.pair('composite1',opts,fs);rows=[]
 for case,want in [('wet',True),('shared-internal-diagonal',True),('shared-block-boundary',True),('shared-measured-grid-corner',True),('shared-true-notch',False),('shared-unmatched-height',False),('shared-unknown-neighbor',False),('shared-diagonal-partial-right',False),('wet-negative-camera-fract',True),('unshifted-near-diagonal',True),('solved-crossing-exits-safe-region',False),('missing-target-triangle',False),('crossing-over-small-notch',False),('uncertified-shared-edge',False),('target-in-31-byte-boundary',False),('dry-bank',False),('endpoint-cap-only',False),('high-canal',False),
   ('waterlogged-roof',False),('separate-lower-pool',False),('glass-over-crossing',False),
   ('narrow-water-strip',False),('off-image',False),('unknown-opaque-depth',False),
   ('opaque-before-entry',False),('elevated-source-over-deep-bed',False),('wrong-depth-owner',False)]:
  sy=-.125;by=-.5;sz=-1.3;oy=sy+.01
  ray_y=-.06;ray_z=-math.sqrt(1-ray_y*ray_y)
  if case in ('unshifted-near-diagonal','solved-crossing-exits-safe-region'):
   sz=-1.743-ray_z*(-.01/ray_y);by=-.45
  if case=='elevated-source-over-deep-bed':sy=.25;oy=sy+.01
  if case in ('shared-internal-diagonal','shared-diagonal-partial-right'):
   sz=-1.79-ray_z*(-.01/ray_y);by=-.435
  if case=='shared-measured-grid-corner':
   sz=-2.-ray_z*(-.01/ray_y);by=-.435
  travel=(by-oy)/ray_y
  if case=='opaque-before-entry':travel=.08;by=oy+travel*ray_y
  bx=9. if case=='off-image' else (.014 if case=='target-in-31-byte-boundary' else .21)
  if case in ('shared-block-boundary','shared-true-notch','shared-unmatched-height','shared-unknown-neighbor','shared-measured-grid-corner'):bx=0.
  bz=sz+travel*ray_z
  mark=[];front=[];solid=[]
  for j in range(128):
   aa=[];bb=[];cc=[]
   for i in range(128):
    x=(i+.5)/8.-8.;z=(j+.5)/8.-16.
    cap=sy-.001 if case=='solved-crossing-exits-safe-region' and z>-2.5 else sy;bed=by
    if case=='dry-bank' and z<-2.:cap=None
    if case=='endpoint-cap-only' and -2.<z<-1.34:cap=None
    if case=='high-canal' and z<-3.:cap=sy+1.2
    if case=='waterlogged-roof' and z<-3.:bed=sy-.08
    if case=='separate-lower-pool' and z<-3.:cap=sy-.22
    if case=='narrow-water-strip' and abs(x-bx)>.04:cap=None
    fd=d(cap) if cap is not None else d(bed)
    anchor=-.49 if case=='wet-negative-camera-fract' else 0.
    # For negative world positions Iris sends floor+positive fraction. Subtracting
    # an integer from each coordinate keeps the same cell and true triangle identity.
    fraction=1.+anchor if anchor else 0.
    relx=(x+fraction)%1.;relz=(z+fraction)%1.
    missing=1 if relz > relx else 2
    # Each control retains the surrounding water samples but removes the ONLY primitive
    # that could cover the true crossing or target. No proof may cross that diagonal.
    if case=='missing-target-triangle' and z<-6. and missing==1:cap=None
    if case=='crossing-over-small-notch' and z>-2. and missing==1:cap=None
    if case=='shared-true-notch' and x<0. and z>-2.:cap=None
    if case=='shared-diagonal-partial-right' and z>-2. and missing==2:cap=None
    if case=='shared-unmatched-height' and x<0.:cap-=.001
    fd=d(cap) if cap is not None else d(bed)
    exact=case.startswith('shared') and not(case=='shared-unknown-neighbor' and x<0.)
    md=code(fd,missing,exact) if cap is not None else 0.
    if case=='uncertified-shared-edge' and cap is not None:md=code(fd,4)
    if case=='glass-over-crossing' and -1.6<z<-.8:md=0.;fd=d(sy+.12)
    if case=='wrong-depth-owner' and cap is not None:md=code(max(0.,fd-.001),missing)
    aa.append((md,0,0,1));bb.append((fd,0,0,1))
    cc.append((1. if case=='unknown-opaque-depth' else d(bed),0,0,1))
   mark.append(aa);front.append(bb);solid.append(cc)
  # Legally unprojects the real stored opaque point at the test pixel even if pitch changes.
  near,far=.05,128.;az=-(far+near)/(far-near);bzproj=-2.*far*near/(far-near)
  offset=-by/bz;ox=-bx/bz
  inverse=((1,0,0,ox),(0,1,0,offset),(0,0,0,-1),(0,0,1./bzproj,az/bzproj))
  w1=.5+.5*(az*bz+bzproj)/(-bz)
  unis=[('start','f3',(bx,sy,sz)),('origin','f3',(bx,oy,sz)),('direction','f3',(0.,ray_y,ray_z)),('end','f3',(bx,by,bz)),
    ('cameraPositionFract','f3',(.51 if case=='wet-negative-camera-fract' else 0.,0.,.51 if case=='wet-negative-camera-fract' else 0.))]
  unis += [(n,'m4',matrix_uniform(v)) for n,v in [('shadowProjection',sp),('shadowProjectionInverse',spi),('shadowModelView',sm),('shadowModelViewInverse',si),('gbufferModelViewInverse',I),('gbufferProjectionInverse',inverse)]]
  textures=[('colortex6',[[(w1,0,0,1)]],'R32F'),('shadowcolor0',mark,'R32F'),('shadowtex0',front,'R32F'),('shadowtex1',solid,'R32F')]
  result=r.render(case,pair,1,1,textures,unis)[0][0][0]
  require(result==float(want),case+' expected '+str(want)+' got '+str(result))
  rows.append(dict(name=case,rejected=result==1,wet=want))
 # An extra sample is allowed only for the same cell's actually measured opposite
 # triangle. Read each possible supplied half independently, on both diagonals.
 mate_fs=fs[:fs.index("void main(){float weight;")]+"""
 uniform int observed;
 void main(){
     bool certified = waterLakeObservedMate(ivec2(0,-2), uint(observed), -0.125,
                                            textureSize(waterLakeTopMap,0));
     color=vec4(float(certified),0,0,1);
 }
 """
 mate_pair=r.pair('composite1',opts,mate_fs)
 mate_cases=[('pair-0-to-3',1,True),('pair-3-to-0',8,True),
             ('pair-1-to-2',2,True),('pair-2-to-1',4,True),
             ('wrong-diagonal',2,False),('missing-opposite',2,False),
             ('uncertified-opposite',2,False),('separate-tile',2,False),
             ('different-height',2,False),('glass-over-opposite',2,False),
             ('closed-roof',2,False),('no-local-tile-evidence',0,False),
             ('incompatible-ambiguous-evidence',3,False)]
 for case,bits,want in mate_cases:
  mark=[];front=[];solid=[];sy=-.125
  for j in range(128):
   mr=[];fr=[];sr=[]
   for i in range(128):
    x=(i+.5)/8.-8.;z=(j+.5)/8.-16.;fx=x%1.;fz=z%1.
    alt=case in ('pair-0-to-3','pair-3-to-0','wrong-diagonal')
    missing=(0 if fx+fz>1. else 3) if alt else (1 if fz>fx else 2)
    witness=0<=x<1 and -2<=z<-1 and missing==2
    cap=sy+.002 if witness and case=='different-height' else sy
    fd=d(cap);md=code(fd,missing,not(witness and case=='uncertified-opposite'))
    if witness and case=='missing-opposite':md=0.
    if witness and case=='glass-over-opposite':fd=d(sy+.05)
    sd=fd if witness and case=='closed-roof' else d(sy-.5)
    mr.append((md,0,0,1));fr.append((fd,0,0,1));sr.append((sd,0,0,1))
   mark.append(mr);front.append(fr);solid.append(sr)
  reconstruction=(((1,0,0,1),)+si[1:]) if case=='separate-tile' else si
  uniforms=[('observed','i1',(bits,)),('cameraPositionFract','f3',(0.,0.,0.))]+[
    (n,'m4',matrix_uniform(v)) for n,v in [('shadowProjection',sp),('shadowProjectionInverse',spi),
                                          ('shadowModelView',sm),('shadowModelViewInverse',reconstruction)]]
  textures=[('shadowcolor0',mark,'R32F'),('shadowtex0',front,'R32F'),('shadowtex1',solid,'R32F')]
  actual=r.render(case,mate_pair,1,1,textures,uniforms)[0][0][0]
  require(actual==float(want),case+': real opposite face expected '+str(want)+' got '+str(actual))
  rows.append(dict(name=case,observed_mask=bits,complement_proven=bool(actual)))
 with out.open('x',encoding='utf8') as f:json.dump(dict(ok=True,gl=r.gl,cases=rows,shader_sha256=g.shader_digest(),scope='Exact production predicate on a physical off-axis perspective ray with controlled light-camera first-layer and opaque depth fields. This is a geometry counterexample suite; the real shadow writer and two final shader paths are tested independently.'),f,indent=2)
 print(out,len(rows))
