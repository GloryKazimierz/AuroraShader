"""Compare the rendered water, its transmission reference and the physical SSR hit.

Run from the repository root on Windows:
  python -B tools/render_lake_grazing_views.py --report docs/validation/rays.json --plate docs/validation/rays.png
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

import compile_glsl as compiler
import validate_gpu as gpu
import validate_gpu_lake_mirror as fixture
from render_water_bench import display_rows, png
from validate_iris_water_patch import archived_tree

W,H=fixture.WIDTH,fixture.HEIGHT
FLAGS=dict(fixture.OPTIONS,WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_FOAM=0,
           WATER_IMPACT_FOAM=0,WATER_IMPACT_RIPPLES=0,WATER_CELESTIAL_GLINT=0,WATER_FLOW=0,
           WATER_TRACE_TILES=0,WATER_REFRACTION=0,WATER_UNDERWATER=0,WATER_BIOLUMINESCENCE=0,
           CELESTIAL_GLOW=0,AURORA_ENABLED=0,BLOOM_ENABLED=0)


def replace_once(source,old,new):
    gpu.require(source.count(old)==1,"Missing a unique diagnostic insertion: "+old)
    return source.replace(old,new)


def read_attachment(runner,slot):
    blob=Path(str(runner.last_output)+".slot"+str(slot)).read_bytes()
    gpu.require(len(blob)==W*H*16,"Incomplete diagnostic readback")
    pixels=list(struct.iter_unpack("<4f",blob))
    return [pixels[i:i+W] for i in range(0,len(pixels),W)]


# Record the actual opaque depth sample and the biased ray intersection with
# the authored geometric water plane. Optical wave normals are not mesh normals.
GEOMETRY_PROBE = """uniform vec3 fixturePlaneNormal;
vec4 solidPoint=vec4(-1.0);
vec4 interfacePoint=vec4(-1.0);
void samplePath(ivec2 hitPixel,vec3 ray,vec3 origin,vec3 surface,float extent) {
    vec3 point;
    if (!waterTraceUnproject(hitPixel,texelFetch(colortex6,hitPixel,0).r,textureSize(colortex6,0),point)) return;
    vec3 n=normalize(fixturePlaneNormal);
    float slope=dot(ray,n);
    solidPoint=vec4(viewToPlayerPosition(point),slope);
    if (slope>=-.00001) return;
    float t=dot(surface-origin,n)/slope;
    if (t<=0. || t>=extent-.001) return;
    interfacePoint=vec4(viewToPlayerPosition(origin+t*ray).xz,t,1.);
}
"""


def capture(runner,mesh,options,textures,uniforms,observe):
    src=compiler.expand(compiler.SHADERS/"gbuffers_water.fsh")
    extra=((1,7,"RGBA32F"),(2,1,"RGBA8"))
    if observe:
        src=replace_once(src,"vec3 applyWaterScreenReflection(vec3 tinted",
                         GEOMETRY_PROBE+"vec4 tag=vec4(-1.0); \nvec3 applyWaterScreenReflection(vec3 tinted")
        src=replace_once(src,"    // Replace the fallback contribution;",
                         "    samplePath(pixel,reflectedDirection,origin,surfaceView,distance);\n    tag=vec4(radiance.r,dot(reflectedDirection,celestialUnit(upPosition)),distance,confidence);\n    // Replace the fallback contribution;")
        src=replace_once(src,"void main() {","layout(location=3) out vec4 observedRay; layout(location=4) out vec4 solidEnd; layout(location=5) out vec4 pathCross;\nvoid main() {")
        src=replace_once(src,"    color.rgb = applyLateAtmosphericFog(color.rgb, fogView);",
                         "    observedRay=tag; solidEnd=solidPoint; pathCross=interfacePoint;\n    color.rgb = applyLateAtmosphericFog(color.rgb, fogView);")
        extra+=((3,2,"RGBA32F"),(4,3,"RGBA32F"),(5,4,"RGBA32F"))
    rgba=runner.render("Water geometry",runner.pair("gbuffers_water",options,src),W,H,textures,uniforms,
                       terrain_mesh=mesh,optional=[n for n,_,_ in textures+uniforms],additive_target=2,
                       extra_targets=extra,capture_all=True)
    return rgba,read_attachment(runner,1),read_attachment(runner,2),tuple(read_attachment(runner,i) for i in (3,4,5)) if observe else None


def resolve(runner,options,textures,uniforms,observe):
    src=compiler.expand(compiler.SHADERS/"composite1.fsh")
    extra=()
    if observe:
        src=replace_once(src,"vec3 waterReflectedAtmosphere(",GEOMETRY_PROBE+"vec4 tag=vec4(-1.0);\nfloat ownershipWeight=0.0;\nvec3 waterReflectedAtmosphere(")
        src=replace_once(src,"                vec3 filteredRadiance = waterFilteredReflectionRadiance(",
                         "                samplePath(hitPixel,reflectedDirection,surfaceView+up*.01,surfaceView,hitDistance);\n                tag=vec4(hitRGB.r,dot(reflectedDirection,up),hitDistance,hitConfidence);\n                vec3 filteredRadiance = waterFilteredReflectionRadiance(")
        src=replace_once(src,"    return mix(nativeScene, resolved, clamp(confidence, 0.0, 1.0));",
                         "    ownershipWeight=clamp(confidence,0.0,1.0);\n    return mix(nativeScene, resolved, clamp(confidence, 0.0, 1.0));")
        src=replace_once(src,"void main() {","layout(location=1) out vec4 observedRay;\nlayout(location=2) out vec4 observedWeight; layout(location=3) out vec4 solidEnd; layout(location=4) out vec4 pathCross;\nvoid main() {")
        src=replace_once(src,"    // Full-resolution water optics","    observedRay=tag; observedWeight=vec4(ownershipWeight); solidEnd=solidPoint; pathCross=interfacePoint;\n    // Full-resolution water optics")
        extra=((1,1,"RGBA32F"),(2,2,"RGBA32F"),(3,3,"RGBA32F"),(4,4,"RGBA32F"))
    rgba=runner.render("Water composite",runner.pair("composite1",options,src),W,H,textures,uniforms,
                       optional=[n for n,_,_ in textures+uniforms],extra_targets=extra,capture_all=observe)
    return rgba,tuple(read_attachment(runner,i) for i in (1,3,4)) if observe else None,read_attachment(runner,2) if observe else None


def draw(runner,case,enabled,observe=False):
    camera,target,_,_=fixture.camera_for(case)
    mesh=runner.scratch/(case+".mesh")
    fixture.water_mesh(mesh,camera,target,case)
    tex=fixture.opaque_snapshot(camera,target,case)
    n=fixture.terrain.unit((-.035 if case=="low-dry-bank" else 0.,1.,0.))
    uniforms=camera.uniforms(8.)+[("fixturePlaneNormal","f3",tuple(fixture.terrain.dot(r[:3],n) for r in camera.model[:3]))]
    options=dict(FLAGS,WATER_SCREEN_REFLECTIONS=enabled,WATER_WAVES=int(case!="low-dry-bank"))
    fore,normal,owner,front_ray=capture(runner,mesh,options,tex,uniforms,observe)
    opaque={name:values for name,values,_ in tex}
    scene=[];depth=[];valid=[]
    for y in range(H):
        colors=[];depths=[];seen=[]
        for x in range(W):
            top=fore[y][x]
            bed=opaque["colortex5"][y][x]
            bed_depth=opaque["depthtex1"][y][x][0]
            visible=abs(owner[y][x][0]*255.-1.)<.002 and normal[y][x][3]<bed_depth
            if not visible:
                normal[y][x]=owner[y][x]=(0.,0.,0.,0.)
            rgba=tuple(top[k]*top[3]+bed[k]*(1.-top[3]) for k in range(3))+(1.,) if visible else bed
            colors.append(rgba)
            depths.append((normal[y][x][3] if visible else bed_depth,0.,0.,1.))
            seen.append(visible)
        scene.append(colors);depth.append(depths);valid.append(seen)
    bindings=[("colortex0",scene,"RGBA32F"),("colortex7",normal,"RGBA32F"),("colortex8",owner,"RGBA8"),
              ("colortex9",[[ (.3,0.,0.,1.)]*W for _ in range(H)],"R16F"),("depthtex0",depth,"R32F")]
    bindings.extend(v for v in tex if v[0] not in ("gtexture","lightmap"))
    rgba,comp_ray,weight=resolve(runner,options,bindings,uniforms,observe)
    final=runner.render("Normal final display",runner.pair("final",options),W,H,[("colortex0",rgba,"RGBA32F")])
    return dict(rgba=rgba,final=display_rows(final),valid=valid,front=front_ray,composite=comp_ray,weight=weight)


def path_tag(ray,solid,entry,eye,bounds):
    if ray[3]<=0. or ray[1]>=0.:
        return None,None
    endpoint=tuple(a+b for a,b in zip(solid[:3],eye))
    end=fixture.footprint((endpoint[0],endpoint[2]),bounds)
    crossing=(entry[0]+eye[0],entry[1]+eye[2]) if entry[3]>0. else None
    crossed=fixture.footprint(crossing,bounds) if crossing is not None else None
    record=dict(ray=ray,endpoint_world=endpoint,endpoint_footprint=end,
                cross_world_xz=crossing,crossing_footprint=crossed,geometric_normal_dot=solid[3])
    if ray[0]>2.9 and solid[3]>0. and end=="dry" and -.261<endpoint[1]<0.:
        return "dry_wall",record
    if ray[0]<2.9 and end==crossed=="water" and abs(endpoint[1]+.5)<.003:
        return "lake_bed",record
    return None,record


def compare(runner,case,directory):
    observed=draw(runner,case,1,True)
    ordinary=draw(runner,case,1)
    reference=draw(runner,case,0)
    gpu.require(ordinary["rgba"]==observed["rgba"] and ordinary["final"]==observed["final"],
                "Diagnostic attachments changed normal display")
    camera,target,pitch,azimuth=fixture.camera_for(case)
    bounds=fixture.lake_limits(target,case)
    mask=[];counts={"lake_bed":0,"dry_wall":0,"mixed":0}
    hdr_counts=dict(counts)
    signs={"lake_bed":0.,"dry_wall":0.,"mixed":0.}
    center=None
    for y in range(H):
        row=[]
        for x in range(W):
            a,b=ordinary["rgba"][y][x],reference["rgba"][y][x]
            gpu.require(a[3]==b[3],"Water coverage changed")
            delta=max(abs(i-j) for i,j in zip(a[:3],b[:3]))
            q=observed["weight"][y][x][0]
            traces=set();forward_point=None;composite_point=None
            for stage,weight,samples in (("composite",q,observed["composite"]),("forward",1.-q,observed["front"])):
                rays,solids,entries=samples
                value,evidence=path_tag(rays[y][x],solids[y][x],entries[y][x],camera.eye,bounds)
                if stage=="forward":forward_point=evidence
                else:composite_point=evidence
                if observed["valid"][y][x] and weight>1e-4 and value is not None:
                    traces.add(value)
            state="mixed" if len(traces)==2 else next(iter(traces),None)
            peak=max(ordinary["final"][H-1-y][x])
            gray=round(12+.23*peak)
            color=(gray,gray+2,gray+5)
            if state and delta>1e-6:
                hdr_counts[state]+=1
                signs[state]=max(signs[state],delta)
                if ordinary["final"][H-1-y][x]!=reference["final"][H-1-y][x]:
                    counts[state]+=1
                    color={"lake_bed":(249,159,60),"dry_wall":(46,195,209),"mixed":(214,159,233)}[state]
            row.append(color)
            if x==W//2 and y==H//2:
                center=dict(source=state,composite_weight=q,forward=forward_point,
                            composite=composite_point,on_rgb=a[:3],transmission_rgb=b[:3],delta=delta)
        mask.append(row)
    expected="dry_wall" if case=="low-dry-bank" else "lake_bed"
    gpu.require(counts[expected]>75 and center["source"]==expected,"Weak or ambiguous target at "+case)
    if case=="shallow-lake":gpu.require(counts["dry_wall"]==0,"Unexpected wall in lake")
    for suffix,tiles in (("full",ordinary["final"]),("transmission",reference["final"]),("rays",list(reversed(mask)))):
        png(directory/(case+"-"+suffix+".png"),tiles)
    camera,target,pitch,azimuth=fixture.camera_for(case)
    return dict(case=case,eye_xyz=camera.eye,source_xyz=target,downward_pitch_degrees=pitch,
                azimuth_from_positive_z_degrees=azimuth,water_depth_at_target_m=.5,
                camera_height_above_reference_water_m=camera.eye[1],
                camera_height_above_local_surface_m=camera.eye[1]-(.035*(camera.eye[0]-target[0]) if case=="low-dry-bank" else 0.),
                slope=0.035 if case=="low-dry-bank" else 0,actual_water_xz_limits=bounds,hit_pixels_in_final_comparison=counts,hit_pixels_in_linear_hdr=hdr_counts,
                peak_linear_difference=signs,center=center,alpha_equal=True,uninstrumented_display_exact=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision",default="fce9ae6a3c2eac0d7e7c94e465c3fc0e6db5af2d")
    parser.add_argument("--shaders",type=Path,help="Optional frozen tree in place of the Git archive")
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--plate",type=Path,required=True)
    parser.add_argument("--cxx",default=shutil.which("g++"))
    args=parser.parse_args()
    out,plate=args.report.resolve(),args.plate.resolve()
    gpu.require(not out.exists() and not plate.exists(),"Choose fresh output filenames")
    fixture.terrain.W,fixture.terrain.H=W,H
    with tempfile.TemporaryDirectory(dir=out.parent,prefix="lake-views-") as temp:
        folder=Path(temp)
        revision=None
        if args.shaders:
            shaders=args.shaders.resolve()
        else:
            revision,archive=archived_tree(folder,args.revision);shaders=archive/"shaders"
        compiler.SHADERS=gpu.SHADERS=shaders
        compiler.expand.cache_clear()
        digest=gpu.shader_digest()
        runner=gpu.Runner(folder,args.cxx)
        cases=[]
        for case in ("shallow-lake","low-dry-bank"):
            row=compare(runner,case,folder)
            cases.append(row);print(case,row["hit_pixels_in_final_comparison"],row["center"],flush=True)
        gpu.require(gpu.shader_digest()==digest,"Shaders changed during readback")
        ps=Path(__file__).with_name("compose_lake_grazing_plate.ps1")
        subprocess.run(["powershell","-NoProfile","-File",str(ps),str(folder),str(plate),digest[:12]],check=True)
        info=dict(ok=True,reference_commit=revision,shader_sha256=digest,gl=runner.gl,
                  full_frame=[1280,720],source_pixel_crop=[W,H],vertical_fov_degrees=70,frame_seconds=8,
                  cases=cases,scope="Actual gbuffers_water, composite1 and final. Authored opaque radiance, projected lakebed and wall depth, CPU-equivalent source-alpha blending. The no-SSR control keeps water optics, sky and direct glints are disabled in both. Panel three requires wet endpoints AND an earlier ray crossing within the finite mesh, or an air-side ray to the dry wall outside it. Marked paths must affect the HDR blend and change an 8-bit display code after final. No Minecraft world.")
    with out.open("x",encoding="utf8") as f:json.dump(info,f,indent=2,allow_nan=False)

if __name__=="__main__":
    main()
