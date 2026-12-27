"""Native water and light-space observations shared by the finite-lake guard test."""
import math
import struct
from pathlib import Path

import compile_glsl
import validate_gpu_lake_mirror as lake
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_water_depth import inverse_matrix

W, H = lake.WIDTH, lake.HEIGHT
SHADOW_W, SHADOW_H = 512, 384
FLAGS = dict(lake.OPTIONS, WATER_OPTICS=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True,
             WATER_TRACE_TILES=0, WATER_FOAM=0, WATER_FLOW=0, WATER_CAUSTICS=0,
             WATER_REFRACTION=0, WATER_IMPACT_FOAM=0, WATER_IMPACT_RIPPLES=0, SHADOWS_ENABLED=True)

def attachment(runner, slot, width=W, height=H):
    path = Path(str(runner.last_output) + '.slot' + str(slot))
    with path.open('rb') as source:
        return [list(struct.iter_unpack('<4f', source.read(width*16))) for _ in range(height)]

def replace_once(source, old, new):
    require(source.count(old) == 1, 'Production observation point changed: ' + old)
    return source.replace(old, new)

def water_pair(runner, stage, flags, enabled):
    source = compile_glsl.expand(compile_glsl.SHADERS / (stage + '.fsh'))
    forward = stage == 'gbuffers_water'
    function = 'vec3 applyWaterScreenReflection(vec3 tinted' if forward else 'vec3 waterReflectedAtmosphere('
    source = replace_once(source, function, 'vec4 rayRecord=vec4(-1.0), endpointRecord=vec4(-1.0);\n' + function)
    if forward:
        needle = '    if (!traceWaterScene(origin, reflectedDirection, pixel, hitView, radiance, distance, confidence, steps)) return fallback;'
        writes = 'rayRecord=vec4(dot(reflectedDirection,celestialUnit(upPosition)),distance,confidence,1.0);\nendpointRecord=vec4(vec2(pixel),(mat3(gbufferModelViewInverse)*reflectedDirection).xz);'
        decision = 'if (waterLakeSubmergedHit(surfaceView, origin, reflectedDirection, pixel, hitView, lakeWeight)) {'
        source = replace_once(source, decision, decision+' rayRecord.a=2.0+lakeWeight;')
        last = '    color.rgb = applyLateAtmosphericFog(color.rgb, fogView);'
        slot = 3
    else:
        needle = '                            hitPixel, hitView, hitRGB, hitDistance, hitConfidence, steps, outcome);'
        writes = 'if(hit) {rayRecord=vec4(dot(reflectedDirection,up),hitDistance,hitConfidence,1.0);endpointRecord=vec4(vec2(hitPixel),(mat3(gbufferModelViewInverse)*reflectedDirection).xz);}'
        decision = 'reflectedDirection, hitPixel, hitView, lakeWeight)) {'
        source = replace_once(source, decision, decision+' rayRecord.a=2.0+lakeWeight;')
        last = '    // Full-resolution water optics'
        slot = 1
    source = replace_once(source, needle, needle+'\n    '+writes)
    source = replace_once(source, 'void main() {',
                          f'layout(location={slot}) out vec4 observedRay;\nlayout(location={slot+1}) out vec4 observedEndpoint;\nvoid main() {{')
    source = replace_once(source, last, '    observedRay=rayRecord;observedEndpoint=endpointRecord;\n'+last)
    return runner.pair(stage, dict(flags, WATER_LAKE_GUARD=enabled), source)

def forward(runner, mesh, textures, uniforms, flags, enabled):
    slots = ((1,7,'RGBA32F'), (2,1,'RGBA8'), (3,2,'RGBA32F'), (4,3,'RGBA32F'))
    image = runner.render('water surface', water_pair(runner,'gbuffers_water',flags,enabled), W, H, textures, uniforms,
                          optional=[v[0] for v in textures+uniforms], terrain_mesh=mesh,
                          extra_targets=slots, additive_target=2, capture_all=True)
    return image, *(attachment(runner,i) for i in range(1,5))

def composite(runner, textures, uniforms, flags, enabled):
    image = runner.render('water resolve',water_pair(runner,'composite1',flags,enabled), W, H, textures,uniforms,
                          optional=[v[0] for v in textures+uniforms],
                          extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F')),capture_all=True)
    return image, attachment(runner,1), attachment(runner,2)

def solid_vertices(eye, vertices):
    output = []
    for i in (0,1,2,0,2,3):
        relative = lake.terrain.sub(vertices[i],eye)
        output.append('vertex '+' '.join(map(str,(*relative,0,1,0,.5,.5,.5/16,15.5/16,0,0,0,0,0,0))))
    return output

def shadow_inputs(runner, camera, target, case, mesh, angle, flags):
    """Use the camera's exact water triangles (including cuts) for the separate light view."""
    v = lake.terrain
    sx, _, sz = target
    a = math.radians(angle)
    sun = (math.sin(a), math.cos(a), 0.)
    right = v.unit(v.cross((0.,0.,1.),sun))
    high = v.cross(sun,right)
    center = (sx-8.,0.,sz-3.)
    model = [(*axis,-v.dot(axis,v.sub(center,camera.eye))) for axis in (right,high,sun)]+[(0.,0.,0.,1.)]
    proj = ((1/16.,0.,0.,0.),(0.,1/12.,0.,0.),(0.,0.,-1/32.,0.),(0.,0.,0.,1.))
    matrices = [('shadowModelView','m4',matrix_uniform(model)),('shadowModelViewInverse','m4',matrix_uniform(inverse_matrix(model))),
                ('shadowProjection','m4',matrix_uniform(proj)),('shadowProjectionInverse','m4',matrix_uniform(inverse_matrix(proj)))]
    uniforms = matrices+[u for u in camera.uniforms(8.) if u[0]=='cameraPositionFract']
    header = [name+' '+' '.join(map(str,matrix_uniform(m))) for name,m in [('projection',proj),('modelview',model)]]
    floor = solid_vertices(camera.eye,[(sx+x,-.5,sz+z) for x,z in [(-80,-70),(-80,70),(50,70),(50,-70)]])
    if case == 'low-dry-bank':
        floor += solid_vertices(camera.eye,[(sx-8.,y,sz+z) for y,z in [(-.26,-20),(-.26,20),(-.003,20),(-.003,-20)]])
    water = mesh.read_text(encoding='ascii').splitlines()[2:]
    def save(name,vertices):
        path = runner.scratch / (name+'.mesh')
        path.write_text('\n'.join(header+vertices)+'\n',encoding='ascii')
        return path
    all_mesh, floor_mesh = save('light-water',floor+water), save('light-opaque',floor)
    opts = dict(flags,WATER_LAKE_GUARD=1,FOLIAGE_WIND=0)
    source = compile_glsl.expand(compile_glsl.SHADERS/'shadow.fsh')
    source = replace_once(source,'void main() {','layout(location=1) out vec4 observedFront;\nvoid main() {')
    source = replace_once(source,'    // Rasterization also writes','    observedFront=vec4(gl_FragCoord.z,0.,0.,1.);\n    // Rasterization also writes')
    marked = runner.render('shadow water and opaque solids',runner.pair('shadow',opts,source),SHADOW_W,SHADOW_H,
                           [('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')],uniforms,optional=[k for k,_,_ in uniforms],
                           terrain_mesh=all_mesh,extra_targets=((1,1,'RGBA32F'),),capture_all=True)
    nearest = attachment(runner,1,SHADOW_W,SHADOW_H)
    depth_fs = '#version 330 compatibility\nlayout(location=0) out vec4 depth;void main(){depth=vec4(gl_FragCoord.z,0.,0.,1.);}\n'
    opaque = runner.render('shadow opaque solids',runner.pair('shadow',opts,depth_fs),SHADOW_W,SHADOW_H,
                           uniforms=uniforms,optional=[k for k,_,_ in uniforms],terrain_mesh=floor_mesh)
    def depth24(image):
        return [[(round(max(0.,min(1.,p[0]))*16777215.)/16777215. if p[3]>=0. else 1.,0.,0.,1.) for p in row] for row in image]
    ownership = [[(max(0.,p[0]),0.,0.,1.) for p in row] for row in marked]
    return [('shadowcolor0',ownership,'R32F'),('shadowtex0',depth24(nearest),'R32F'),('shadowtex1',depth24(opaque),'R32F')],matrices

def composite_inputs(raw, water, normal, owner):
    inputs = {n:t for n,t,_ in raw}
    radiance, opaque = inputs['colortex5'], inputs['colortex6']
    scene, front = [], []
    for y in range(H):
        colors, depths = [], []
        for x in range(W):
            p = water[y][x]; ground = radiance[y][x]
            colors.append(tuple(p[k]*p[3]+ground[k]*(1-p[3]) for k in range(3))+(.7,) if p[3]>0 else ground)
            depths.append((normal[y][x][3],0.,0.,1.) if abs(owner[y][x][0]*255.-1.)<.002 else opaque[y][x])
        scene.append(colors);front.append(depths)
    return [('colortex0',scene,'RGBA32F'),('colortex7',normal,'RGBA32F'),('colortex8',owner,'RGBA8'),
            ('colortex9',[[ (.3,0.,0.,1.)]*W]*H,'R16F'),('depthtex0',front,'R32F')]+[
                t for t in raw if t[0] not in ('gtexture','lightmap')]
