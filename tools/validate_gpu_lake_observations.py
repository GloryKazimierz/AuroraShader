"""Compare a continuous lake and a synthetic hidden cavity using native water passes.

Reference revision 8b5ab3e. A source directly above an unsupported pocket of
air is a visibility counterexample, not a claim about stable Minecraft terrain.
This fixture does not simulate fluid ticks, chunk meshing, or game lighting.
"""
import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl
import lake_guard_capture as capture
import validate_gpu
import validate_gpu_lake_floor as floor_test
import validate_gpu_lake_mirror as lake
from validate_gpu import require

REFERENCE = '8b5ab3e4f2f496ab680a0c50dd3f6e73b3480496'
REFERENCE_SHADERS = '4f9374c771087c66b4c9ce58ab5096da10eb52cedc4345a4041abc74197042e7'
V = lake.terrain
W, H, TOP = floor_test.W, floor_test.H, floor_test.TOP
BOX = (-28, 35, 74, 86)  # x min/max, z min/max. The exchanged medium spans -1 < y < 0.


def observed(image, red_only=False):
    """Compare actual scalar or RGBA float32 bytes. The hashes are report labels only."""
    data = bytearray()
    for row in image:
        values = (p[0] for p in row) if red_only else (c for p in row for c in p)
        block = array('f', values)
        require(block.itemsize == 4 and all(map(math.isfinite, block)), 'Bad observation')
        data.extend(block.tobytes())
    return data


def add_cavity(camera, water):
    """Insert a downward face and four inward-facing side walls behind the upper surface."""
    def quad(corners, normal, center):
        for index in (0,1,2,0,2,3):
            point = corners[index]
            midpoint = tuple(math.trunc(64*(a-b)) for a,b in zip(center,point))
            values = (*V.sub(point,camera.eye), *normal, .07,.5, .5/16,15.5/16, 10001,1, *midpoint,0.)
            water.append('vertex '+' '.join(map(str,values)))

    x0,x1,z0,z1 = BOX
    for x in range(x0,x1):
        for z in range(z0,z1):
            corners = ((x,0,z),(x+1,0,z),(x+1,0,z+1),(x,0,z+1))
            quad(corners, (0,-1,0), (x+.5,.5,z+.5))
    for x,n in [(x0,1),(x1,-1)]:
        for z in range(z0,z1):
            corners = ((x,-1,z),(x,0,z),(x,0,z+1),(x,-1,z+1))
            quad(corners if n>0 else corners[::-1], (n,0,0), (x-.5*n,-.5,z+.5))
    for z,n in [(z0,1),(z1,-1)]:
        for x in range(x0,x1):
            corners = ((x,-1,z),(x+1,-1,z),(x+1,0,z),(x,0,z))
            quad(corners if n>0 else corners[::-1], (0,0,n), (x+.5,-.5,z-.5*n))


def cut_channel(camera, target, water, width):
    """Open a real surface seam by shifting both sides and recomputing at_midBlock."""
    sx,_,sz = target
    for i,line in enumerate(water):
        values = list(map(float,line.split()[1:]))
        x,z = values[0]+camera.eye[0],values[2]+camera.eye[2]
        cx,cz = x+values[12]/64.,z+values[14]/64.
        if cx<sx and abs(z-sz)<1e-6:
            offset = math.copysign(width*.5,cz-sz)
            values[2] += offset
            values[14] = math.trunc(64*(cz-z-offset))
            water[i] = 'vertex '+' '.join(map(str,values))


def inside_box(xz):
    x0,x1,z0,z1 = BOX
    return x0+.02<xz[0]<x1-.02 and z0+.02<xz[1]<z1-.02


def classify(camera, target, bounds, bed, width, depth, rays, ends, enabled, disabled):
    """Distinguish the actual opaque texel from the ideal reflected ray-plane intersection."""
    hits = guarded = off_surface = dry = dry_guard = 0
    inside = confident = visible = 0
    peak,example = 0.,None
    for y,row in enumerate(rays):
        for x,(dy,distance,confidence,tag) in enumerate(row):
            if not (tag==1. or 2.<=tag<=3.) or dy>=-.00001 or confidence<=0.:
                continue
            hx,hy,dx,dz = ends[y][x]
            hx,hy = int(hx),int(hy)
            require(0<=hx<W and 0<=hy<H,'Invalid opaque texel')
            raw = depth[hy][hx][0]
            if not 0.<raw<1.:
                continue
            t = camera.proj[2][3]/(2.*raw-1.+camera.proj[2][2])
            solid = V.add(camera.eye,V.scale(lake.camera_ray(camera,hx,hy),t))
            view = lake.camera_ray(camera,x,y)
            top = V.add(camera.eye,V.scale(view,(TOP-camera.eye[1])/view[1]))
            # Both mirror paths offset the flat surface by 0.01 m along its up vector.
            def ray_xz(height):
                travel = (height-TOP-.01)/dy
                return (top[0]+dx*travel,top[2]+dz*travel)
            crossing = ray_xz(TOP)
            receiver = (solid[0],solid[2])
            if not (0.<-.01/dy<distance-.001 and abs(solid[1]-bed)<.001
                    and lake.footprint(crossing,bounds)=='water'
                    and lake.footprint(receiver,bounds)=='water'):
                continue
            hits += 1
            guarded += tag>=2.
            if width:
                def in_gap(xz):
                    return xz[0]<target[0]-.0002 and abs(xz[1]-target[2])<width*.5-.00015
                if in_gap(crossing) or in_gap(receiver):
                    dry += 1
                    dry_guard += tag>=2.
                continue
            # The terrain at y=-1 is identical in the two fixtures. Its upper side
            # touches water in one and air in the other. Do not call the terrain wet
            # merely because it lies below the visible water surface.
            if not inside_box(receiver):
                continue
            off_surface += 1
            # Both endpoints inside a convex box certify the whole lower segment.
            at_zero,at_floor = ray_xz(0.),ray_xz(-1.)
            if not (inside_box(at_zero) and inside_box(at_floor)):
                continue
            inside += 1
            confident += confidence>.5
            delta = max(abs(enabled[y][x][k]-disabled[y][x][k]) for k in range(3))
            visible += delta>.001
            if delta>peak:
                peak = delta
                example = dict(pixel=[x,y],opaque_pixel=[hx,hy],opaque_world=solid,
                               surface_crossing_xz=crossing,lower_entry_xz=at_zero,
                               exact_floor_xz=at_floor,confidence=confidence)
    if width:
        require(dry>0 and dry_guard==0 and guarded>0,'No dry control, or the seam was suppressed')
        return dict(returns=hits,guarded=guarded,dry_seam_hits=dry,dry_seam_guarded=dry_guard)
    require(inside>0 and visible>0 and guarded==0,'The reference ambiguity has changed')
    return dict(returns=hits,guarded=guarded,opaque_inside_footprint=off_surface,
                receiver_and_lower_segment_inside=inside,confidence_gt_half_inside=confident,
                rgb_delta_gt_0_001_inside=visible,max_rgb_delta_inside=peak,example=example)


def draw(runner, kind):
    width = {'cut1':.001,'cut6':.006}.get(kind,0.)
    bed = 0. if width else -1.
    base,target,_,_ = lake.camera_for('shallow-lake')
    offset = (.02 if width else 0.,TOP,0.)
    camera = V.Camera(V.add(base.eye,offset),V.add(target,offset))
    camera.proj,camera.focal = base.proj,base.focal
    bounds = lake.lake_limits(target,'shallow-lake')
    ground,water = floor_test.planes(camera,bounds,bed)
    if bed==-1.:
        # The shared one-block fixture assumes solid centers at -0.5.
        # Here the stone center is -1.5, one half-block below its upper face.
        for i,line in enumerate(ground):
            fields = line.split()
            fields[14] = '-32'
            ground[i] = ' '.join(fields)
    if kind=='cavity':
        add_cavity(camera,water)
    if width:
        cut_channel(camera,target,water,width)

    textures = floor_test.camera_inputs(runner,camera,ground)
    lighting,matrices = floor_test.light_inputs(runner,camera,ground,water)
    textures += lighting
    uniforms = camera.uniforms(8.)+matrices
    depth = next(image for name,image,_ in textures if name=='colortex6')
    surface = floor_test.mesh(runner,'surface',camera.proj,camera.model,water)
    flags = capture.FLAGS
    off = dict(flags,WATER_SCREEN_REFLECTIONS=0,WATER_LAKE_GUARD=0)
    front,normals,owners,rays,ends = capture.forward(runner,surface,textures,uniforms,flags,1)
    observations = dict(forward=observed(front),forward_ray=observed(rays),forward_hit=observed(ends))
    no_front = None
    if not width:
        no_front = runner.render('Water without scene mirrors',runner.pair('gbuffers_water',off),
                                 W,H,textures,uniforms,optional=[q[0] for q in textures+uniforms],
                                 terrain_mesh=surface,extra_targets=((1,7,'RGBA32F'),(2,1,'RGBA8')),
                                 additive_target=2)
        observations['forward_no_ssr'] = observed(no_front)
    forward = classify(camera,target,bounds,bed,width,depth,rays,ends,front,no_front)

    # Keep the composite input fixed in each SSR on/off comparison.
    shared = capture.composite_inputs(textures,front,normals,owners)
    for name,image,fmt in shared:
        observations[name] = observed(image,fmt in ('R32F','R16F'))
    resolved,rays,ends = capture.composite(runner,shared,uniforms,flags,1)
    observations.update(composite=observed(resolved),composite_ray=observed(rays),
                        composite_hit=observed(ends))
    no_comp = None
    if not width:
        no_comp = runner.render('Resolve without scene mirrors',runner.pair('composite1',off),
                                W,H,shared,uniforms,optional=[q[0] for q in shared+uniforms])
        observations['composite_no_ssr'] = observed(no_comp)
    composite = classify(camera,target,bounds,bed,width,depth,rays,ends,resolved,no_comp)
    row = dict(kind=kind,water_vertices=len(water),water_mesh_sha256=hashlib.sha256(
               '\n'.join(water).encode()).hexdigest(),floor_y=bed,surface_gap=width,
               forward=forward,composite=composite)
    return row,observations


def compare(runner, root, first, second):
    rows,changed = [],[]
    for kind in (first,second):
        with tempfile.TemporaryDirectory(dir=root) as frame:
            runner.scratch = Path(frame)
            row,current = draw(runner,kind)
            rows.append(row)
            print(kind,row['forward'],row['composite'],flush=True)
            if kind==first:
                original = current
            else:
                require(current.keys()==original.keys(),'Unmatched capture list')
                changed = sorted(k for k in original if original[k]!=current[k])
    require(rows[0]['water_mesh_sha256']!=rows[1]['water_mesh_sha256'],'The meshes did not differ')
    if first=='wet':
        require(not changed,'The hidden interface changed an observation: '+str(changed))
        require(rows[0]['forward']==rows[1]['forward'] and rows[0]['composite']==rows[1]['composite'],
                'The ray geometry changed')
    else:
        require('shadowcolor0' in changed,'The seam widths produced no light marker change')
    return dict(cases=rows,changed_observations=changed,
                compared_float32_bytes={k:len(v) for k,v in original.items()},
                first_sha256={k:hashlib.sha256(v).hexdigest() for k,v in original.items()},
                changed_second_sha256={k:hashlib.sha256(current[k]).hexdigest() for k in changed})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--expect-shader-sha256')
    parser.add_argument('--cxx',default=shutil.which('g++') or 'g++')
    args = parser.parse_args()
    output = args.output.resolve()
    require(not output.exists() and output.parent.is_dir(),'Choose an unused output path')
    compile_glsl.SHADERS = validate_gpu.SHADERS = args.shaders.resolve()
    before = validate_gpu.shader_digest()
    if args.expect_shader_sha256:
        require(before==args.expect_shader_sha256,'Unexpected shader digest')
    V.W,V.H = W,H
    with tempfile.TemporaryDirectory(prefix='lake-observations-',dir=output.parent) as td:
        root = Path(td)
        runner = floor_test.depth_runner(root,args.cxx)
        pair = compare(runner,root,'wet','cavity')
        seams = compare(runner,root,'cut1','cut6')
    after = validate_gpu.shader_digest()
    require(after==before,'The shader sources changed during capture')
    report = dict(reference_commit=REFERENCE,reference_shader_sha256=REFERENCE_SHADERS,
                  shader_sha256_before=before,shader_sha256_after=after,
                  matches_reference_shaders=before==REFERENCE_SHADERS,gl=runner.gl,
                  camera_size=[W,H],light_crop=[floor_test.SW,floor_test.SH],top=TOP,
                  cavity_x0_x1_z0_z1=BOX,cavity_y=[-1,0],pair=pair,seams=seams,
                  scope='Native D24 synthetic geometry. Fixed atlas, baked light, and direct fraction. '
                        'Compare complete float32 input arrays and native readbacks byte by byte. '
                        'Only the channels uploaded to each texture count. Hashes label the bytes. '
                        'The same opaque bed touches water in one fixture and air in the cavity. '
                        'The second layer check requires the opaque sample and the ideal ray segment '
                        'from y=0 to y=-1 inside the exchanged volume in XZ. '
                        'A hidden unsupported void and sub-block cuts are adversarial geometry, '
                        'not stable vanilla terrain or proof of matching in-game meshes and lighting.')
    with output.open('x',encoding='utf8') as stream:
        json.dump(report,stream,indent=2)
        stream.write('\n')
    print('Matched hidden pair and preserved both seam controls.')


if __name__=='__main__':
    main()
