"""Measure the composite1 cost of waterfall foam or optical ripples in one GL context."""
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
import validate_gpu_waterfall_impact as fixture
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_water_transport import BASE_OPTIONS

W, H = 1280, 720
PIXEL = struct.Struct('<4f')
FORMATS = dict(colortex0='RGBA16F', colortex5='RGBA16F', colortex6='R32F', colortex7='RGBA32F',
               colortex8='RGBA8', colortex9='R16F', depthtex0='R32F', depthtex1='R32F')
OPTIONS = {**BASE_OPTIONS, **fixture.OPTS, 'SCENE_COLOR_MODE': 1,
           'WATER_FOAM': 1, 'WATER_DIAGNOSTIC': 0}


def bindings(uniforms):
    return ['uniform '+quote(name)+' '+kind+' '+' '.join(map(str, values))
            for name, kind, values in uniforms]


def texture(name, path, width, height, fmt):
    return 'texture {} {} {} {} {}'.format(quote(name), width, height, fmt, quote(path))


def manifest(path, pair, output, fmt, lines):
    text = ['shaders {} {}'.format(*map(quote, pair)),
            'target {} {} {} {}'.format(W, H, fmt, quote(output)), *lines]
    write_text(path, '\n'.join(text)+'\n')


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def geometry(runner, root, scene, camera, options, switch):
    mesh = root/'terrain.mesh'
    fixture.write_mesh(mesh, scene, camera)
    pair = runner.pair('gbuffers_water', {**options, switch:1})
    inputs = []
    for name, values in [('gtexture', (.20,.40,.46,fixture.ALPHA)), ('lightmap', (.91,.94,1.,1.))]:
        source = root/(name+'.bin')
        source.write_bytes(PIXEL.pack(*values))
        inputs.append(texture(name, source, 1, 1, 'RGBA32F'))
    inputs += bindings(camera.uniforms())
    paths = []
    for slot in range(3):
        output = root/('capture-{}.bin'.format(slot))
        m = output.with_suffix('.txt')
        manifest(m, pair, output, 'RGBA16F',
                 ['color_target 1 7 RGBA32F', 'color_target 2 1 RGBA8',
                  'read_target '+str(slot), 'additive_target 2', 'terrain_mesh '+quote(mesh), *inputs])
        runner.call('--render',m)
        paths.append(output)
    depth = root/'depth.bin'
    depth_shader = root/'front-depth.frag'
    write_text(depth_shader,fixture.DEPTH_FS)
    m = depth.with_suffix('.txt')
    manifest(m,(pair[0],depth_shader),depth,'RGBA32F',['terrain_mesh '+quote(mesh),*bindings(camera.uniforms())])
    runner.call('--render',m)
    return *paths,depth


def prepare(runner, root, scene, options, switch):
    camera = fixture.Camera(scene.eye)
    color, normal, owner, depth = geometry(runner, root, scene, camera, options, switch)
    require(all(p.stat().st_size == W*H*PIXEL.size for p in (color,normal,owner,depth)),
            'Unexpected producer output size')
    # This camera has no roll. Every pixel in a given row hits the level bed at the same depth.
    require(camera.right[1] == 0., 'Fixture bed depends on horizontal pixel position')
    bed_rgb = (.048,.083,.079)
    paths = {name:root/(name+'.raw') for name in FORMATS}
    paths.update(colortex7=normal,colortex8=owner)
    paths['depthtex1'] = paths['colortex6']
    paths['colortex5'].write_bytes(PIXEL.pack(*bed_rgb,1.) * (W*H))
    paths['colortex9'].write_bytes(PIXEL.pack(.35,0.,0.,1.) * (W*H))
    with color.open('rb') as colors, paths['colortex0'].open('xb') as composited, \
         depth.open('rb') as front, paths['depthtex0'].open('xb') as quantized, \
         paths['depthtex1'].open('xb') as bed:
        for y in range(H):
            bed.write(PIXEL.pack(camera.at_y(0,y,-1.45),0.,0.,1.)*W)
            color_row=bytearray(); depth_row=bytearray()
            for p in PIXEL.iter_unpack(colors.read(W*PIXEL.size)):
                a=max(0.,p[3])
                color_row.extend(PIXEL.pack(*(bed_rgb[k]*(1.-a)+a*p[k] for k in range(3)),1.))
            for z,_,_,alpha in PIXEL.iter_unpack(front.read(W*PIXEL.size)):
                z=round(max(0.,min(1.,z))*16777215.)/16777215. if alpha>=0. else 1.
                depth_row.extend(PIXEL.pack(z,0.,0.,1.))
            composited.write(color_row); quantized.write(depth_row)
    return resolve_pair(runner,root,scene,camera,paths,options,switch)


def resolve_pair(runner,root,scene,camera,paths,options=OPTIONS,switch='WATER_IMPACT_FOAM'):
    owner=paths['colortex8']
    inputs = [texture(name,paths[name],W,H,fmt) for name,fmt in FORMATS.items()]
    inputs += bindings(camera.uniforms())
    cases = []
    hashes = {}
    for enabled in (0,1):
        pair = runner.pair('composite1',{**options,switch:enabled})
        image = root/('composite-{}.raw'.format(enabled))
        spec = image.with_suffix('.txt')
        manifest(spec,pair,image,'RGBA16F',inputs)
        run=runner.call('--render',spec)
        require(run['read_format']=='RGBA16F' and run['width']==W and run['height']==H,
                'Wrong scene framebuffer')
        require(not set(run['inactive_bindings']).intersection(('colortex7','colortex8','depthtex0')),
                'Inactive water geometry inputs')
        cases.append((spec,pair,image,hash_file(image)))
        hashes[enabled]=[hash_file(src) for src in pair]
    ordinary=side=changed=0
    max_delta=0.
    for off,on,tag in zip(*(PIXEL.iter_unpack(path.read_bytes()) for path in (cases[0][2],cases[1][2],owner))):
        require(all(math.isfinite(v) for v in (*off,*on)) and off[3]==on[3]==1.,'Bad HDR result or alpha')
        receiver=round(tag[0]*255)==1 and round(tag[3]*255)==0
        ordinary+=receiver; side+=round(tag[0]*255)==254
        if off!=on:
            require(receiver,'Changed pixel outside the receiving water')
            changed+=1
            max_delta=max(max_delta,*(abs(a-b) for a,b in zip(off[:3],on[:3])))
    require(ordinary>W*H//6,'Scene has too little pool coverage')
    require(side>0 and changed>1000 if scene.sheet else side==changed==0,
            'Unexpected contact coverage')
    details=dict(receiver_pixels=ordinary,falling_side_pixels=side,changed_hdr_pixels=changed,
                 largest_rgb_difference=max_delta,alpha_exact=True,input_sha256={k:hash_file(v) for k,v in paths.items()},
                 stage_sha256=hashes,output_sha256=[v[3] for v in cases])
    print(scene.label,ordinary,side,changed,'pixels',flush=True)
    return cases,details


def distribution(values):
    q=statistics.quantiles(values,n=100,method='inclusive')
    return dict(n=len(values),median=statistics.median(values),p10=q[9],p90=q[89])


def measure(runner,cases):
    elapsed={0:[],1:[]}; diffs=[]; samples=[]
    for first in (0,1):
        m,_,image,image_hash=cases[first]
        _,second_pair,_,_=cases[1-first]
        timed_image=image.with_name('timed-'+image.name)
        timed_manifest=timed_image.with_suffix('.txt')
        # The harness deliberately refuses to overwrite an existing readback.
        text=m.read_text(encoding='utf8')
        require(text.count(quote(image))==1,'Expected one readback target')
        write_text(timed_manifest,text.replace(quote(image),quote(timed_image)))
        run=runner.call('--time-render-pair',timed_manifest,*second_pair)
        ns=run['gpu_nanoseconds']
        require(len(ns)==64 and all(isinstance(v,int) and v>0 for v in ns),'Invalid paired GPU query')
        require(hash_file(timed_image)==image_hash,'Timed output mismatch on final primary-program draw')
        order=[first,1-first,1-first,first]*16
        for flag,n in zip(order,ns):
            elapsed[flag].append(n/1e6)
        for i in range(0,len(order),2):
            pair=dict(zip(order[i:i+2],ns[i:i+2]))
            diffs.append((pair[1]-pair[0])/1e6)
        samples.append(dict(order=order,ns=ns))
    return dict(off_ms=distribution(elapsed[0]),on_ms=distribution(elapsed[1]),
                paired_on_minus_off_ms=distribution(diffs),ordered_runs=samples)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    parser.add_argument('--effect', choices=('foam','ripples'), default='foam')
    parser.add_argument('--report',required=True,type=Path)
    args=parser.parse_args()
    report=args.report.resolve()
    require(not report.exists() and report.parent.is_dir(),'Use a fresh report path')
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    before=shader_digest()
    options=dict(OPTIONS)
    switch='WATER_IMPACT_FOAM'
    if args.effect=='ripples':
        switch='WATER_IMPACT_RIPPLES'
        options.update(WATER_IMPACT_FOAM=0, WATER_REFLECTION_STRENGTH=.75,
                       WATER_SCREEN_REFLECTIONS=1, WATER_TRACE_TILES=0,
                       WATER_CELESTIAL_GLINT=1, SKY_STYLE=1)
    fixture.W,fixture.H=W,H
    with tempfile.TemporaryDirectory(prefix='impact-paired-',dir=report.parent) as tmp:
        scratch=Path(tmp);r=Runner(scratch,args.cxx)
        prepared={}
        for s in (fixture.Scene('pool',sheet=False,packed=True),
                  fixture.Scene('fall',sheet_z=-.001,bottom=.001,packed=True)):
            folder=scratch/s.label;folder.mkdir()
            prepared[s.label]=prepare(r,folder,s,options,switch)
        results={}
        for label,(cases,details) in prepared.items():
            results[label]=dict(**details,**measure(r,cases))
            print(label,results[label]['paired_on_minus_off_ms'],flush=True)
    require(shader_digest()==before,'Shader changed during measurement')
    result=dict(ok=True,shader_sha256=before,gl=r.gl,viewport=[W,H],program='composite1',options=options,
                effect=args.effect,compared_option=switch,
                scene_color_format='RGBA16F',texture_formats=FORMATS,
                warmups_per_program_per_run=8,draws_per_program_per_scene=64,results=results,
                falling_geometry=dict(midpoint='signed byte truncated toward zero',bottom_inset_m=.001,sheet_face_inset_m=.001),
                scope='Native GL_TIME_ELAPSED around one production composite fullscreen draw. Each paired run keeps '
                      'one context, framebuffer, both programs and all rasterized scene inputs resident; program selection, '
                      'uploads, preparation and readback are outside the GPU query. Both orders are used. Local foam '
                      'and HDR water optics are on in both programs. Cached active producer data is shared to isolate '
                      'the composite cost. Independent HDR readbacks check changed coverage and alpha. Geometry '
                      'capture, a full Minecraft frame and Iris transformations are outside this measurement.')
    with report.open('x',encoding='utf8') as f: json.dump(result,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
