'''Reproduce source water over a full-block receiver and two lowered controls.

Uses the existing GPU harness with a private D24 depth attachment. The camera
and both light views draw the same meshes. Screenshots, temporal behaviour and
Minecraft runtime compatibility remain separate checks.
'''
import argparse
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile

import compile_glsl as glsl
import lake_guard_capture as capture
import validate_gpu as gpu
import validate_gpu_lake_mirror as lake
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_water_depth import inverse_matrix

TOP = 8. / 9.
W, H = capture.W, capture.H
SW, SH = 1024, 384
V = lake.terrain


def depth_runner(root, cxx):
    '''Enable LEQUAL only in a temporary build. Never edit the shared harness.'''
    source = (gpu.ROOT / 'tools/gpu_harness.cpp').read_text(encoding='utf8')
    marker = '    gl.DrawBuffers(static_cast<GLsizei>(drawBuffers.size()), drawBuffers.data());'
    source = capture.replace_once(source, marker, '''    if (!spec.terrainMesh.empty()) {
        objects.targets.push_back(0);
        glGenTextures(1, &objects.targets.back());
        glBindTexture(GL_TEXTURE_2D, objects.targets.back());
        textureParameters();
        glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT24, spec.target.width, spec.target.height,
                     0, GL_DEPTH_COMPONENT, GL_UNSIGNED_INT, nullptr);
        gl.FramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, objects.targets.back(), 0);
    }
''' + marker)
    marker = '    glDisable(GL_BLEND); glDisable(GL_DEPTH_TEST); glDisable(GL_STENCIL_TEST);'
    source = capture.replace_once(source, marker, marker + '''
    if (!spec.terrainMesh.empty()) {
        glDepthMask(GL_TRUE);
        glClearDepth(1.0);
        glClear(GL_DEPTH_BUFFER_BIT);
        glDepthFunc(GL_LEQUAL);
        glEnable(GL_DEPTH_TEST);
    }''')
    (root / 'tools').mkdir()
    (root / 'tools/gpu_harness.cpp').write_text(source, encoding='utf8')
    original = gpu.ROOT
    try:
        gpu.ROOT = root
        return gpu.Runner(root, cxx)
    finally:
        gpu.ROOT = original


def planes(camera, bounds, floor_y):
    '''Alternate the top triangle diagonal, with signed at_midBlock components.'''
    x0,x1,z0,z1 = map(int, bounds)
    ground, water = [], []
    for x in range(x0-2, x1+2):
        for z in range(z0-2, z1+2):
            quad = ((x,z), (x,z+1), (x+1,z+1), (x+1,z))
            for liquid in (False, True):
                if liquid and not (x0 <= x < x1 and z0 <= z < z1):
                    continue
                level = TOP if liquid else floor_y
                center = (x+.5, .5 if liquid else -.5, z+.5)
                order = (0,1,3,1,2,3) if liquid and (x+z)%2 == 0 else (0,1,2,0,2,3)
                for i in order:
                    px,pz = quad[i]
                    pos = (px,level,pz)
                    packed = tuple(math.trunc(64*(a-b)) for a,b in zip(center,pos))
                    uv = (.01 + .14*(px-x), .01 + .98*(pz-z))
                    values = (*V.sub(pos,camera.eye), 0,1,0, *uv, .5/16,15.5/16,
                              10001 if liquid else 0, int(liquid), *packed, 0.)
                    (water if liquid else ground).append('vertex '+' '.join(map(str,values)))
    return ground, water


def mesh(runner, name, proj, model, vertices):
    heads = [key+' '+' '.join(map(str,matrix_uniform(m)))
             for key,m in [('projection',proj),('modelview',model)]]
    path = runner.scratch / (name+'.mesh')
    path.write_text('\n'.join(heads+vertices)+'\n', encoding='ascii')
    return path


def depth24(image):
    return [[(round(pixel[0]*16777215.)/16777215. if pixel[3]>0. else 1.,0.,0.,1.)
             for pixel in row] for row in image]


def camera_inputs(runner, camera, ground):
    '''Capture the opaque terrain RGB and depth before any water draw.'''
    atlas = []
    for y in range(16):
        row = []
        for x in range(48):
            u = x%16
            v = .25+.48*((u*13+y*7+(u^y))%19)/18.
            row.append((v,.58*v+.08,.24*v+.06,1.))
        atlas.append(row)
    source = glsl.expand(glsl.SHADERS / 'gbuffers_terrain.fsh')
    source = capture.replace_once(source, 'void main() {',
                                  'layout(location=3) out vec4 rawZ;\nvoid main() {')
    marker = '    color.rgb = sceneFromDisplay(color.rgb);'
    source = capture.replace_once(source, marker, marker+'\n    rawZ=vec4(gl_FragCoord.z,0.,0.,1.);')
    flags = dict(lake.OPTIONS, WATER_OPTICS=0, FOLIAGE_WIND=0, WATER_WAVES=0)
    uniforms = camera.uniforms(8.)
    lightmap = ('lightmap',[[(1.,1.,1.,1.)]],'RGBA32F')
    color = runner.render('opaque bed', runner.pair('gbuffers_terrain',flags,source), W,H,
                          [('gtexture',atlas,'RGBA32F'),lightmap], uniforms,
                          optional=[k for k,_,_ in uniforms],
                          terrain_mesh=mesh(runner,'bed',camera.proj,camera.model,ground),
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F'),(3,3,'RGBA32F')),
                          capture_all=True)
    depth = depth24(capture.attachment(runner,3))
    radiance = [[p if p[3]>=0 else (0.,0.,0.,0.) for p in row] for row in color]
    return [('gtexture',[[(.11,.22,.26,.7)]],'RGBA32F'), lightmap,
            ('colortex5',radiance,'RGBA16F'), ('colortex6',depth,'R32F'), ('depthtex1',depth,'R32F')]


def light_inputs(runner, camera, ground, water):
    '''Crop the 2048-square sun map at the same 1/16 m spacing and Z precision.'''
    a = math.radians(42.)
    sun = (math.sin(a),math.cos(a),0.)
    right = V.unit(V.cross((0.,0.,1.),sun))
    up = V.cross(sun,right)
    center = tuple(x-(math.fmod(struct.unpack('f',struct.pack('f',x))[0],2.)-1.) for x in camera.eye)
    model = [(*axis,-V.dot(axis,V.sub(center,camera.eye))) for axis in (right,up,sun)]+[(0.,0.,0.,1.)]
    proj = ((32./SW,0.,0.,-22.*32./SW),(0.,32./SH,0.,0.),
            (0.,0.,-1/128.,0.),(0.,0.,0.,1.))
    matrices = [('shadowModelView','m4',matrix_uniform(model)),
                ('shadowModelViewInverse','m4',matrix_uniform(inverse_matrix(model))),
                ('shadowProjection','m4',matrix_uniform(proj)),
                ('shadowProjectionInverse','m4',matrix_uniform(inverse_matrix(proj)))]
    uniforms = matrices + [u for u in camera.uniforms(8.) if u[0]=='cameraPositionFract']
    flags = dict(capture.FLAGS, WATER_LAKE_GUARD=1, FOLIAGE_WIND=0)
    source = glsl.expand(glsl.SHADERS / 'shadow.fsh')
    source = capture.replace_once(source, 'void main() {',
                                  'layout(location=1) out vec4 rawZ;\nvoid main() {')
    marker = '    // Rasterization also writes'
    source = capture.replace_once(source, marker, '    rawZ=vec4(gl_FragCoord.z,0.,0.,1.);\n'+marker)
    pair = runner.pair('shadow',flags,source)
    def render(name, vertices, slot):
        return runner.render(name,pair,SW,SH,[('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')],uniforms,
                             storage='R32F',optional=[k for k,_,_ in uniforms],
                             terrain_mesh=mesh(runner,name,proj,model,vertices),
                             extra_targets=((1,1,'RGBA32F'),),read_target=slot,capture_all=slot==0)
    marked = render('all',ground+water,0)
    near = depth24(capture.attachment(runner,1,SW,SH))
    far = depth24(render('opaque',ground,1))
    return [('shadowcolor0',marked,'R32F'),('shadowtex0',near,'R32F'),('shadowtex1',far,'R32F')], matrices


def observe(camera, bounds, floor_y, depth, rays, ends, enabled, baseline):
    '''Classify before looking at the optical difference. Audit every output pixel.'''
    hits = guards = changes = tiny_differences = 0
    max_outside = 0.
    center = None
    for y,row in enumerate(rays):
        for x,(dy,distance,confidence,tag) in enumerate(row):
            before,after = baseline[y][x],enabled[y][x]
            require(all(math.isfinite(c) for c in before+after), 'Non-finite color')
            require(before[3]==after[3], 'Water alpha changed')
            delta = max(abs(before[k]-after[k]) for k in range(3))
            protected = 2. <= tag <= 3.
            if not protected:
                max_outside = max(max_outside,delta)
                tiny_differences += delta>0.
            if not (protected or tag==1.) or dy>=-.00001 or confidence<=0.:
                require(not protected,'Protected a non-return or an upward ray')
                continue
            hx,hy,dx,dz = ends[y][x]
            hx,hy = int(hx),int(hy)
            require(0<=hx<W and 0<=hy<H,'Invalid W1 endpoint')
            raw = depth[hy][hx][0]
            t = camera.proj[2][3]/(2.*raw-1.+camera.proj[2][2])
            point = V.add(camera.eye,V.scale(lake.camera_ray(camera,hx,hy),t))
            ray = lake.camera_ray(camera,x,y)
            top = V.add(camera.eye,V.scale(ray,(TOP-camera.eye[1])/ray[1]))
            travel = -.01/dy
            crossing = (top[0]+dx*travel,top[2]+dz*travel)
            inside = (0.<travel<distance-.001 and 0.<raw<1. and abs(point[1]-floor_y)<.0005
                      and lake.footprint(crossing,bounds)=='water'
                      and lake.footprint((point[0],point[2]),bounds)=='water')
            if not inside:
                require(not protected,'Rejected an edge or unclassified return')
                continue
            hits += 1
            guards += protected
            changes += delta>.001
            if (x,y)==(W//2,H//2):
                center = dict(crossing=crossing, opaque_point=point, protected=protected,
                              confidence=confidence, rgb_delta=delta)
    require(max_outside<=1.e-6,'A non-guarded pixel changed by more than 1e-6')
    require(hits>=100 and center is not None,'The test has lost its real mirror returns')
    if floor_y==0.:
        require(center['protected'] and 2*guards>=hits and changes>100,'Full bed correction regressed')
    else:
        require(not guards and not changes,'A lowered bed was suppressed')
    return dict(mirror_returns=hits, guarded=guards, changed_gt_0_001=changes, center=center,
                outside_max_rgb=max_outside, outside_nonzero_rgb=tiny_differences)


def measure(runner, floor_y):
    case = 'shallow-lake'
    base,target,_,_ = lake.camera_for(case)
    up = (0.,TOP,0.)
    camera = V.Camera(V.add(base.eye,up),V.add(target,up))
    camera.proj,camera.focal = base.proj,base.focal
    bounds = lake.lake_limits(target,case)
    ground,water = planes(camera,bounds,floor_y)
    raw = camera_inputs(runner,camera,ground)
    lights,matrices = light_inputs(runner,camera,ground,water)
    raw += lights
    uniforms = camera.uniforms(8.) + matrices
    depth = next(img for name,img,fmt in raw if name=='colortex6')
    surface = mesh(runner,'surface',camera.proj,camera.model,water)
    flags = capture.FLAGS
    off,normals,owners,_,_ = capture.forward(runner,surface,raw,uniforms,flags,0)
    on,_,_,rays,ends = capture.forward(runner,surface,raw,uniforms,flags,1)
    forward = observe(camera,bounds,floor_y,depth,rays,ends,on,off)
    # Identical pre-resolve RGB, water record and owner map isolate the second consumer.
    common = capture.composite_inputs(raw,off,normals,owners)
    off,_,_ = capture.composite(runner,common,uniforms,flags,0)
    on,rays,ends = capture.composite(runner,common,uniforms,flags,1)
    composite = observe(camera,bounds,floor_y,depth,rays,ends,on,off)
    return dict(floor_y=floor_y,forward=forward,composite=composite)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=glsl.SHADERS)
    parser.add_argument('--cxx',default=shutil.which('g++') or 'g++')
    parser.add_argument('--expect-shader-sha256')
    args = parser.parse_args()
    output = args.output.resolve()
    require(not output.exists() and output.parent.is_dir(),'Choose an unused path with an existing parent')
    glsl.SHADERS = gpu.SHADERS = args.shaders.resolve()
    digest = gpu.shader_digest()
    if args.expect_shader_sha256:
        require(digest==args.expect_shader_sha256,'Shader digest mismatch')
    V.W,V.H = W,H
    rows = []
    with tempfile.TemporaryDirectory(prefix='lake-floor-',dir=output.parent) as td:
        runner = depth_runner(Path(td),args.cxx)
        for y in (0.,-.001,-.006):
            with tempfile.TemporaryDirectory(prefix='bed-',dir=td) as bed:
                runner.scratch = Path(bed)
                rows.append(measure(runner,y))
                print(rows[-1],flush=True)
    after = gpu.shader_digest()
    require(digest==after,'Shader sources changed during the test')
    report = dict(shader_sha256_before=digest,shader_sha256_after=after,gl=runner.gl,cases=rows,
                  surface_y=TOP,light_crop=[SW,SH],camera_crop=[W,H],
                  scope='Native synthetic D24 and cropped orthographic light. Controls lower the '
                        'receiver under an intact surface, not open dry channels. No gameplay measurements.')
    with output.open('x',encoding='utf8') as stream:
        json.dump(report,stream,indent=2)
        stream.write('\n')


if __name__=='__main__':
    main()
