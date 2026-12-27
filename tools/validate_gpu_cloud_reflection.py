"""Check native cloud capture, deferred certification and flat-lake reflected radiance.

Uses the real pack passes. A mirrored camera independently rasterizes the fixture
clouds. Synthetic below-horizon water G-buffer values describe a flat calm lake.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import validate_cloud_water_observation as o
from validate_gpu_water_transport import FORMATS
from render_water_bench import png, draw_text


def constant(pixel):
    return [[pixel] * o.W for _ in range(o.H)]


def gpu_runner(work):
    # The shared harness's additive_target mode normally sums all channels.
    # This scratch-only variant loads the factors declared for the cloud tag.
    old = o.gpu.ROOT
    original = (old / 'tools/gpu_harness.cpp').read_text(encoding='utf8')
    line = 'factors(spec.additiveTarget,GL_ONE,GL_ONE,GL_ONE,GL_ONE);'
    o.gpu.require(original.count(line) == 1, 'Harness blending interface changed')
    flags = 'factors(spec.additiveTarget,GL_ONE,GL_ZERO,GL_ONE,GL_ONE);'
    source = work / 'tools'
    source.mkdir()
    (source / 'gpu_harness.cpp').write_text(original.replace(line, flags), encoding='utf8')
    o.gpu.ROOT = work
    try:
        return o.gpu.Runner(work, shutil.which('g++'))
    finally:
        o.gpu.ROOT = old


def capture(r, camera, altitude, alpha, name, double=False, slope=0., blend=None):
    mesh = o.cloud_sheet_mesh(camera, altitude, r.scratch/(name+'.mesh'))
    if slope or double:
        lines = mesh.read_text().splitlines()
        vertices = [line for line in lines if line.startswith('vertex ')]
        if slope:
            bent = []
            for line in vertices:
                args = line.split()
                args[2] = str(float(args[2]) + slope*float(args[1]))
                bent.append(' '.join(args))
            vertices = bent
        mesh.write_text('\n'.join(lines[:2]+vertices*(2 if double else 1))+'\n',encoding='ascii')
    u = o.scene_uniforms(camera)
    if blend:
        u = [(n,k,blend if n=='blendFunc' else v) for n,k,v in u]
    tex = [('gtexture',[[(.71,.74,.78,alpha)]],'RGBA32F')]
    out = r.render(name, r.pair('gbuffers_clouds', OPTIONS), o.W, o.H, tex, u,
                   extra_targets=((1,1,'RGBA8'),(2,2,'RGBA32F')),
                   terrain_mesh=mesh,additive_target=1,capture_all=True,optional=[n for n,_,_ in tex+u])
    return out,o.extract(r,2),o.extract(r,1)


def certify(r,camera,rgb,first,tag,opaque=False):
    zero = constant((0.,0.,0.,0.))
    far = constant((1.,0.,0.,1.))
    surf = constant((.5,1.,.5,1. if opaque else 0.))
    tex = [('colortex0',rgb,'RGBA32F'),('colortex1',surf,'RGBA16'),('colortex2',zero,'RGBA16'),
           ('colortex7',first,'RGBA32F'),('colortex8',tag,'RGBA8'),('depthtex1',far,'R32F'),('depthtex2',far,'R32F')]
    u = o.scene_uniforms(camera)
    r.render('Production deferred',r.pair('deferred',OPTIONS),o.W,o.H,tex,u,
             extra_targets=((1,1,'RGBA16F'),(2,2,'R32F'),(3,3,'RGBA32F'),(4,4,'RGBA8'),(5,5,'R16F')),
             optional=[n for n,_,_ in tex+u],capture_all=True)
    carried=o.extract(r,3)
    if OPTIONS['WATER_REFLECTED_CLOUDS']==2 and not opaque:
        check_native_carry(first,tag,carried,o.extract(r,1))
    return carried,o.extract(r,4)


def check_native_carry(first,tag,carried,w1):
    # No opaque geometry in this fixture. Native clouds must leave all W1 channels clear.
    for y,row in enumerate(carried):
        for x,value in enumerate(row):
            o.gpu.require(w1[y][x]==(0.,0.,0.,0.),('Nonempty cloud W1',x,y))
            if value[2]>=-1.:continue
            raw=first[y][x]
            code=tuple(round(c*255.) for c in tag[y][x][1:3])
            o.gpu.require(code==(0,0) or all(1<=b<=254 for b in code),('Invalid cell bytes',code))
            full=raw[0]<=-1.
            o.gpu.require((value[0]<=-1.)==full and value[2:]==(-(1.+raw[2]),raw[3]),'Native record flags or plane changed')
            rg=(-1.-value[0] if full else value[0],value[1])
            source=(-1.-raw[0] if full else raw[0],raw[1])
            for i,c in enumerate(rg):
                # At most one float32 ULP at the upper end of the encoded range.
                o.gpu.require(math.floor(c*.5)==code[i] and abs((c-2.*code[i])-source[i])<=3.1e-5,
                              ('Native cell byte or radiance changed',x,y,i,c,code,source))


def check_sources(r,camera,alt,alpha,objects):
    rgb,first,tag=objects
    record,owner=certify(r,camera,rgb,first,tag)
    o.gpu.require(all(p==(0.,0.,0.,0.) for row in owner for p in row),'Deferred late-owner reset')
    n=certified=0
    for y,row in enumerate(rgb):
        for x,p in enumerate(row):
            if p[3]<=0.:
                o.gpu.require(record[y][x]==(0.,0.,0.,0.),'Sky acquired a cloud')
                continue
            n+=1
            src=first[y][x]
            o.gpu.require([round(v*255) for v in tag[y][x]]==[128,0,0,1],'Raw native owner')
            if src[2]<65536.:
                o.gpu.require(record[y][x]==(0.,0.,0.,0.),'Unqualified tangent admitted')
                continue
            byte,blue=divmod(round(src[2]),65536)
            o.gpu.require(byte==math.floor(alpha*255.+.5) and src[:2]==p[:2]
                          and abs(blue/32767.5-p[2])<=.5/32767.5+1.e-7,
                          'Source radiance or alpha was encoded incorrectly')
            o.gpu.require(record[y][x]==(*src[:2],-(1.+src[2]),src[3]),'Deferred lineage')
            certified+=1
    o.gpu.require(n>100 and certified>n*.7,(n,certified))
    return record,owner,dict(cloud_fragments=n,certified_early_clouds=certified)


def draw_probe(r,data,options):
    # Add a write-only observation at the accepted branch; do not replace any shading code.
    source=o.cg.expand(o.cg.SHADERS/'composite1.fsh')
    loc='bool sampleReflectedCloud('
    accept='                vec3 cloudLight = waterReflectedAtmosphere'
    egress='    // Full-resolution water optics'
    for marker in (loc,accept,egress,'void main() {'):
        o.gpu.require(source.count(marker)==1, 'Cloud measurement site changed: '+marker)
    source=source.replace(loc,'vec4 observedCloud = vec4(0.);\n'+loc)
    source=source.replace(accept,'                observedCloud = vec4(cloudView, opacity);\n'+accept)
    source=source.replace('void main() {','layout(location=1) out vec4 cloudProbe;\nvoid main() {')
    source=source.replace(egress,'    cloudProbe = observedCloud;\n'+egress)
    tex=[(n,img,FORMATS[n]) for n,img in data['textures'].items()]
    u=data['uniforms']
    color=r.render('Production water and observation MRT',r.pair('composite1',options,source),o.W,o.H,tex,u,
                   extra_targets=((1,1,'RGBA32F'),),capture_all=True,optional=[n for n,_,_ in tex+u])
    return color,o.extract(r,1)


def optics(r,c,v,alt,alpha,objects,record,owner,sky,mirror_sky,plate):
    rgb,raw,_=objects
    truth,_,_=o.cloud_draw(r,v,alt,alpha,'oracle-'+str(alt))
    values=[];probes=[]
    raw_depth=[[(max(-p[3],0.),0.,0.,1.) for p in row] for row in raw]
    for glow in (0,1):
        data,wet=o.water_scene(c,sky[glow],rgb,raw_depth,owner,True,True)
        # Preserve the fixture's water ABI in the lake, install actual carried records in the sky.
        for y in range(o.H):
            for x in range(o.W):
                if not wet[y][x]:
                    data['textures']['colortex7'][y][x]=record[y][x]
        options=dict(OPTIONS,CELESTIAL_GLOW=glow)
        off=o.render_resolve(r,data,dict(options,WATER_REFLECTED_CLOUDS=0))
        on,probe=draw_probe(r,data,options)
        # This independent, uninstrumented draw verifies that the readback probe is passive.
        if glow:
            o.gpu.require(o.render_resolve(r,data,options)==on,'Readback changed production pixels')
        values.append((off,on));probes.append(probe)
    o.gpu.require(probes[0]==probes[1],'Sky emission altered observations')
    changed=positive=wrong=0;rgb_error=alpha_error=0.
    for y in range(o.H):
        for x in range(o.W):
            ix=(o.H-1-y,x)
            probe=probes[1][y][x];direct=truth[ix[0]][ix[1]]
            before,after=[img[y][x] for img in values[1]]
            if probe[3]<=0.:
                o.gpu.require(all(a[y][x]==b[y][x] for a,b in values),'Unknown cloud changed output')
                continue
            positive+=1
            if direct[3]<=0.:
                wrong+=1;continue
            byte=math.floor(direct[3]*255.+.5)/255.
            o.gpu.require(abs(probe[3]-byte)<6e-8 and before[3]==after[3],'Opacity or native water alpha changed')
            w=o.flat_mirror_share(c,x,y)
            for k in range(3):
                oracle=before[k]+w*byte*(direct[k]-mirror_sky[1][ix[0]][ix[1]][k])
                rgb_error=max(rgb_error,abs(after[k]-oracle))
                off0,on0=[img[y][x][k] for img in values[0]]
                alpha_error=max(alpha_error,abs((after[k]-on0)-(1.-byte)*(before[k]-off0)))
            changed+=any(abs(a-b)>1e-5 for a,b in zip(before,after))
    o.gpu.require(positive>90 and wrong==0 and changed>50 and rgb_error<4e-5 and alpha_error<2e-6,
                  (alt,positive,wrong,changed,rgb_error,alpha_error))
    evidence={}
    for damage,tag in [('late-glass',(1.,0.,0.,0.)),('late-water',(1/255.,0.,1.,0.)),
                       ('late-native-cloud',(128/255.,0.,0.,1/255.))]:
        alternate={**data,'textures':dict(data['textures'])}
        alternate['textures']['colortex8']=[[tag if not wet[y][x] and record[y][x][2]<-1. else p
                                             for x,p in enumerate(row)] for y,row in enumerate(data['textures']['colortex8'])]
        rejected=o.render_resolve(r,alternate,options)
        o.gpu.require(rejected==values[1][0],damage+' must retain baseline')
        evidence[damage]=o.W*o.H
    plate.append([o.display(r,im,OPTIONS) for im in values[1]])
    return dict(height_m=alt,raw_alpha=alpha,decoded_alpha=byte,accepted=positive,mirror_false_cloud=wrong,
                visible_changes=changed,maximum_flat_mirror_rgb_error=rgb_error,
                maximum_halo_transmittance_error=alpha_error,rejected_rgba_identical=evidence)


def producer_controls(r,c,objects):
    def rejected(first,tag,rgb,opaque=False):
        record,reset=certify(r,c,rgb,first,tag,opaque)
        count=sum(p[2]<-1. for row in record for p in row)
        o.gpu.require(count==0 and all(p==(0.,0.,0.,0.) for row in reset for p in row),
                      'Invalid source admitted: '+str(count))
        return sum(p[3]>0. for row in rgb for p in row)
    report={}
    rgb,first,tag=objects
    report['opaque_backdrop']=rejected(first,tag,rgb,True)
    glass,_,glass_tag=o.cloud_draw(r,c,128.,1.,'glass-on-top',glass=True,neutral=True)
    overlay=[[glass_tag[y][x] if glass[y][x][3]>0. else p for x,p in enumerate(row)] for y,row in enumerate(tag)]
    report['opaque_or_glass_over_early_cloud']=rejected(first,overlay,rgb)
    for name,kw in [('overdraw',{'double':True}),('tilted-face',{'slope':.35}),
                    ('unsupported_blend',{'blend':(1,1,1,1)})]:
        rgb,first,tag=capture(r,c,128.,1.,name,**kw)
        if name=='overdraw':
            o.gpu.require(all([round(tag[y][x][i]*255) for i in (0,3)]==[128,2]
                              for y in range(o.H) for x in range(o.W) if rgb[y][x][3]>0.),
                          'Per-target RGB replace and A sum must identify overdraw')
        report[name]=rejected(first,tag,rgb)
    rgb,first,tag=capture(r,c,128.,.65,'opaque-state',blend=(1,0,1,0))
    count=sum(p[2]>=255*65536. for row in first for p in row)
    o.gpu.require(count>100,'Opaque blending must cover fully even for tinted source alpha')
    report['opaque_blend_uses_alpha_255']=count
    return report


OPTIONS=dict(o.BASE,WATER_REFLECTED_CLOUDS=1,WATER_SCREEN_REFLECTIONS=1)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',required=True,type=Path);ap.add_argument('--plate',required=True,type=Path)
    args=ap.parse_args();out,plate=args.report.resolve(),args.plate.resolve()
    o.gpu.require(not out.exists() and not plate.exists(),'Supply fresh output paths')
    o.terrain.W,o.terrain.H=o.W,o.H
    o.cg.SHADERS=o.gpu.SHADERS=args.shaders.resolve();o.cg.expand.cache_clear()
    props=(o.cg.SHADERS/'shaders.properties').read_text()
    o.gpu.require('blend.gbuffers_clouds.colortex8 = ONE ZERO ONE ONE' in props,
                  'Harness indexed blend differs from declared cloud blend')
    digest=o.gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='cloud-complete-') as tmp:
        work=Path(tmp);r=gpu_runner(work)
        c,v=o.cam(4.),o.cam(4.,True)
        sky=[o.sky(r,c,j) for j in (0,1)];mirror_sky=[o.sky(r,v,j) for j in (0,1)]
        tiles=[];rows=[]
        for alt,a in ((128.,1.),(32.,.65)):
            objects=capture(r,c,alt,a,'native-'+str(alt))
            record,owner,stats=check_sources(r,c,alt,a,objects)
            print('capture',alt,stats,flush=True)
            if alt==128.:
                controls=producer_controls(r,c,objects)
                print('producer controls',controls,flush=True)
            stats.update(optics(r,c,v,alt,a,objects,record,owner,sky,mirror_sky,tiles))
            print('complete',stats,flush=True);rows.append(stats)
        board=[[(16,22,28)]*(o.W*2) for _ in range((o.H+14)*2+18)]
        draw_text(board,3,2,'REFLECTED CLOUD OFF');draw_text(board,o.W+3,2,'REFLECTED CLOUD ON')
        for j,block in enumerate(tiles):
            y0=16+j*(o.H+14);draw_text(board,3,y0,'OPAQUE 128 M' if j==0 else '65 PERCENT 32 M')
            for col,im in enumerate(block):
                for h,row in enumerate(im):board[y0+12+h][col*o.W:(col+1)*o.W]=row
        png(plate,board)
        report=dict(ok=True,shader_sha256=digest,driver=r.gl,dimensions=[o.W,o.H],
                    geometry=dict(camera_y_m=4.,mirror_y_m=-4.,pitch_down_deg=o.PITCH,fov_y_deg=o.FOV),
                    cases=rows,producer_controls=controls,
                    scope='Native production gbuffers_clouds with indexed write, deferred and composite1. Cloud mesh is real raster geometry; planar lake G-buffer is analytic, sky RGB source-over and pass transfers are explicit. The mirror oracle is an independently rasterized camera. Foreground owner negatives use supplied late records. Not a Minecraft capture. Unobserved/subpixel cloud coverage remains indeterminate.')
    with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)

if __name__=='__main__':
    main()
