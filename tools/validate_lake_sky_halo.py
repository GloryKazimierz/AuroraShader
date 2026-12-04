"""Check the published water against the same sky rendered from its mirror direction.

Run from the repository root, writing fresh report and plate filenames:
  python -B tools/validate_lake_sky_halo.py --report docs/validation/rerun.json --plate docs/validation/rerun.png
The reference defaults to the last published version before water reflected celestial halos.
"""
import argparse
import json
import math
import shutil
from pathlib import Path
import tempfile

import compile_glsl as compiler
import validate_gpu as gpu
from validate_iris_water_patch import archived_tree
from render_water_bench import display_rows, draw_text, png, unit
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_aurora_reflection import camera, replace_uniforms
from validate_gpu_water_reflection_stability import roof_scene
from validate_gpu_water_transport import render_resolve, slab_scene, smooth

W, H, PITCH = 136, 84, 28.0
SETTINGS = dict(SKY_STYLE=1, SKY_BLEND=1.0, WATER_REFLECTION_STRENGTH=.35,
                WATER_AURORA_REFLECTION=0, WATER_REFRACTION=0, WATER_TRACE_TILES=0,
                WATER_SCREEN_REFLECTIONS=0, WATER_WAVES=0, WATER_FOAM=0,
                WATER_CELESTIAL_GLINT=0, WATER_BIOLUMINESCENCE=0, AURORA_ENABLED=0,
                SCENE_COLOR_MODE=1, FOG_ENABLED=0, BLOOM_ENABLED=0)


def select(shaders):
    compiler.SHADERS = gpu.SHADERS = shaders.resolve()
    compiler.expand.cache_clear()


def uniforms(scene, orientation, kind, phase, weather, blind):
    angle = math.radians(10.)
    disk = (0., math.sin(angle), -math.cos(angle))
    sun = tuple(-value for value in disk) if kind == "moon" else disk
    moon = tuple(-value for value in sun)
    def view(direction):
        return tuple(sum(direction[r] * orientation[r][c] for r in range(3)) for c in range(3))
    replace_uniforms(scene, {
        "upPosition": ("f3", orientation[1][:3]), "sunPosition": ("f3", view(sun)),
        "moonPosition": ("f3", view(moon)), "shadowLightPosition": ("f3", view(disk)),
        "moonPhase": ("i1", (phase,)), "rainStrength": ("f1", (weather,)), "blindness": ("f1", (blind,)),
        "fogColor": ("f3", (.18,.26,.36) if kind == "sun" else (.035,.055,.085)),
        "skyColor": ("f3", (.28,.46,.72) if kind == "sun" else (.055,.09,.15)),
        "gbufferModelView": ("m4", matrix_uniform(tuple(zip(*orientation)))),
        "gbufferModelViewInverse": ("m4", matrix_uniform(orientation)),
        "viewWidth": ("f1", (scene["width"],)), "viewHeight": ("f1", (scene["height"],)), "renderStage": ("i1", (4,)),
    })


def draw_sky(runner, scene, options):
    settings = dict(options, WATER_OPTICS=0)
    bound = scene["uniforms"]
    return runner.render("Independent mirrored sky", runner.pair("gbuffers_skybasic", settings), W, H,
                         uniforms=bound, optional=[name for name,_,_ in bound])


def mirror_weight(scene,x,y):
    if not 1 <= x < W-1 or not 1 <= y < H-1:
        return 0.
    toward = unit(tuple(-value for value in scene["front"][y][x]))
    mu = sum(a*b for a,b in zip(toward,scene["up"]))
    gap = math.dist(scene["front"][y][x],scene["back"][y][x])
    confidence = smooth(0.,2.,min(x+.5,y+.5,W-x-.5,H-y-.5))*smooth(.03,.12,mu)*(1.-smooth(48.,64.,gap))
    for xx,yy in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
        difference = abs(scene["back"][yy][xx][2]-scene["back"][y][x][2])
        confidence *= 1.-smooth(max(.25,.05*gap),max(.5,.15*gap),difference)
    normal = unit(scene["textures"]["colortex7"][y][x][:3])
    incidence = sum(a*b for a,b in zip(toward,normal))
    normal_up = sum(a*b for a,b in zip(normal,scene["up"]))
    mirror_height = 2. * incidence * normal_up - mu
    fresnel = .02 + .98 * (1. - min(1., max(0., incidence)))**5
    return (confidence * .35 * fresnel * scene["textures"]["colortex8"][y][x][2]
            * smooth(.65,.90,normal_up) * smooth(-.10,0.,mirror_height))


def display(runner, image, options):
    h,w=len(image),len(image[0])
    pair=runner.pair("final",dict(options,TONE_MAPPING=1,BLOOM_ENABLED=0,WATER_DIAGNOSTIC=0))
    return display_rows(runner.render("Production final",pair,w,h,[("colortex0",image,"RGBA32F")]))


def display_difference(original, updated):
    deltas = [max(abs(a-b) for a,b in zip(first,second)) for old_row,new_row in zip(original,updated)
              for first,second in zip(old_row,new_row)]
    return {"compared_pixels":len(deltas), "changed_pixels":sum(d>0 for d in deltas),
            "at_least_three_levels":sum(d>=3 for d in deltas), "max_rgb8_level_difference":max(deltas)}


def run(runner,reference,shaders,plate):
    record=[]
    panels=[]
    for label,body,phase,rain,blind,blend,sky_access in (
        ("LOW SUN","sun",0,0.,0.,1.,1.), ("FULL MOON","moon",0,0.,0.,1.,1.),
        ("HALF MOON","moon",2,0.,0.,1.,1.), ("NEW MOON","moon",4,0.,0.,1.,1.),
        ("RAIN","sun",0,1.,0.,1.,1.), ("PARTIAL RAIN","sun",0,.5,0.,1.,1.),
        ("PARTIAL VISION","sun",0,0.,.5,.5,1.), ("DARK CAVE","sun",0,0.,0.,1.,0.)):
        scene=slab_scene(W,H,depth=2.75,pitch=PITCH,sky=sky_access,source_rgb=(.012,.022,.030))
        options=dict(SETTINGS,SKY_BLEND=blend)
        select(reference)
        uniforms(scene,camera(PITCH,0),body,phase,rain,blind)
        base0,base1=[render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=flag)) for flag in (0,1)]
        gpu.require(base0==base1, "reference already responds to the broad halo")
        select(shaders)
        changed=render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=1))
        off=render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=0))
        gpu.require(off==base0, "disabled option must reproduce the published water exactly")
        uniforms(scene,camera(-PITCH,0),body,phase,rain,blind)
        sky_off,sky_on=[draw_sky(runner,scene,dict(options,CELESTIAL_GLOW=flag)) for flag in (0,1)]
        count=0
        peak=sky_peak=worst=0.
        squared=[]
        for y in range(H):
            for x in range(W):
                weight=mirror_weight(scene,x,y)
                sky_delta=[sky_on[H-1-y][x][k]-sky_off[H-1-y][x][k] for k in range(3)]
                observed=[changed[y][x][k]-off[y][x][k] for k in range(3)]
                worst=max(worst,max(abs(o-weight*s) for o,s in zip(observed,sky_delta)))
                sky_peak=max(sky_peak,max(sky_delta));peak=max(peak,max(observed))
                squared.append(sum(v*v for v in observed)/3.)
                count+=max(observed)>0.0001
                gpu.require(changed[y][x][3]==off[y][x][3], "Halo changed the water coverage alpha")
        gpu.require(worst<.000025, (label,"oracle error",worst))
        if label in ("RAIN","NEW MOON","DARK CAVE"): gpu.require(peak==0., (label,peak))
        else: gpu.require(count>100 and peak>.001, (label,count,peak))
        row=dict(scene=label,changed_pixels=count,water_peak=peak,source_sky_peak=sky_peak,
                 max_mirrored_sky_error=worst,water_rgb_rms=math.sqrt(sum(squared)/len(squared)),
                 baseline_on_off_exact=True)
        record.append(row);print(row,flush=True)
        if label in ("LOW SUN","FULL MOON"):
            published_display=display(runner,base1,options)
            candidate_display=display(runner,changed,options)
            row["display_rgb8"]=display_difference(published_display,candidate_display)
            gpu.require(row["display_rgb8"]["changed_pixels"]>100, "No visible difference after final")
            panels.append((label, [display(runner, sky_on, options), published_display, candidate_display]))
    draw_lake_plate(plate, panels)
    return record


def draw_lake_plate(plate, panels):
    """The first three columns reproduce final display RGB. Only the fourth has gain."""
    raster = [[(12,17,24)]*(4*W) for _ in range(2*(H+14)+12)]
    for i,(label,tiles) in enumerate(panels):
        top=12+i*(H+14);draw_text(raster,2,top+1,label)
        sky, old, new = tiles
        difference = [[tuple(min(255, 16*abs(a-b)) for a,b in zip(before,after))
                       for before,after in zip(row_old,row_new)] for row_old,row_new in zip(old,new)]
        for j,tile in enumerate((sky, old, new, difference)):
            for yy,line in enumerate(tile):raster[top+12+yy][j*W:(j+1)*W]=line
    for j,name in enumerate(("MIRROR SKY","PUBLISHED WATER","HALO WATER","DISPLAY DELTA X16")):
        draw_text(raster,j*W+2,2,name)
    # A 2x nearest-neighbour enlargement keeps individual fixture pixels legible.
    png(plate, [[pixel for pixel in row for _ in range(2)] for row in raster for _ in range(2)])


def check_tilted_wave_normals(runner):
    """Tilt the water on either side of center and independently rotate the real sky camera."""
    results = []
    slopes = (-5., 5.)
    for body, yaw in (("sun", 0.), ("moon", 18.)):
        scene = slab_scene(W, H, depth=2.75, pitch=PITCH, source_rgb=(.012, .022, .030))
        water_camera = camera(PITCH, yaw)
        uniforms(scene, water_camera, body, 0, 0., 0.)
        def water_pair():
            return [render_resolve(runner, scene, dict(SETTINGS, CELESTIAL_GLOW=setting))
                    for setting in (0, 1)]
        flat_off, flat_on = water_pair()
        for row in scene["textures"]["colortex7"]:
            for x, sample in enumerate(row):
                angle = math.radians(PITCH + slopes[int(x >= W//2)])
                row[x] = (0., math.cos(angle), math.sin(angle), sample[3])
        tilted_off, tilted_on = water_pair()
        for half, slope in enumerate(slopes):
            uniforms(scene, camera(-PITCH - 2.*slope, yaw), body, 0, 0., 0.)
            sky_off, sky_on = [draw_sky(runner, scene, dict(SETTINGS, CELESTIAL_GLOW=setting))
                               for setting in (0, 1)]
            moved = 0
            worst = 0.
            for y in range(H):
                for x in range(half*W//2, (half+1)*W//2):
                    weight = mirror_weight(scene, x, y)
                    observed = [b-a for a,b in zip(tilted_off[y][x][:3], tilted_on[y][x][:3])]
                    predicted = [(b-a)*weight for a,b in zip(sky_off[H-1-y][x][:3], sky_on[H-1-y][x][:3])]
                    worst = max(worst, max(abs(a-b) for a,b in zip(observed, predicted)))
                    moved += any(abs(v - (b-a)) > 1.e-4 for v,a,b in zip(observed, flat_off[y][x], flat_on[y][x]))
            gpu.require(worst < 2.5e-5 and moved > 100, (body, yaw, slope, worst, moved))
            results.append(dict(light=body, camera_yaw_degrees=yaw, normal_tilt_degrees=slope,
                                changed_from_flat=moved, max_mirrored_sky_error=worst))
    return results


def check_owned_visibility(runner):
    settings = dict(SETTINGS, WATER_SCREEN_REFLECTIONS=1)
    checks = []
    for kind in ("unknown", "contaminated", "open"):
        scene = roof_scene(kind)
        values = dict((name, value) for name, _, value in scene["uniforms"])
        m = values["gbufferModelViewInverse"]
        orientation = tuple(tuple(m[c*4+r] for c in range(4)) for r in range(4))
        uniforms(scene, orientation, "sun", 0, 0., 0.)
        off,on = [render_resolve(runner,scene,dict(settings,CELESTIAL_GLOW=flag)) for flag in (0,1)]
        diagnostic = render_resolve(runner,scene,dict(settings,WATER_DIAGNOSTIC=2))
        paths = render_resolve(runner,scene,dict(settings,WATER_DIAGNOSTIC=1))
        counts = dict(hit=0,low_confidence_hit=0,occluded=0,invalid=0,unresolved=0,
                      changed_unresolved=0,raw_alpha_equal=0)
        for y,row in enumerate(diagnostic):
            for x,rgb in enumerate(row):
                a,b=off[y][x],on[y][x]
                gpu.require(a[3]==b[3]==scene["textures"]["colortex0"][y][x][3], "Sky fallback changed source coverage alpha")
                counts["raw_alpha_equal"]+=1
                if paths[y][x][0]<=0. or paths[y][x][2]!=0.:
                    gpu.require(a==b, "A pixel without an owned water path received a halo")
                    continue
                red,green,blue=rgb[:3]
                if red==green==blue:
                    state="hit"
                    if 0.<red<.5:counts["low_confidence_hit"]+=1
                elif red>.99 and abs(green-.2)<.01 and blue==0.:state="occluded"
                elif red>.99 and green==0. and blue>.99:state="invalid"
                elif red==0. and abs(green-.6)<.01 and abs(blue-.6)<.01:state="unresolved"
                else:raise RuntimeError((kind,"unexpected native diagnostic",rgb))
                counts[state]+=1
                if state!="unresolved":
                    gpu.require(a==b, (kind,state,x,y,a,b))
                elif max(abs(u-v) for u,v in zip(a,b))>1e-6:
                    counts["changed_unresolved"]+=1
        checks.append(dict(roof=kind,viewport=[scene["width"],scene["height"]],**counts))
        print("SSR outcomes",checks[-1],flush=True)
    gpu.require(checks[0]["occluded"]>25 and checks[1]["invalid"]>25, "Missing known blocker/invalid source controls")
    gpu.require(sum(v["hit"] for v in checks)>25 and checks[2]["changed_unresolved"]>10, "Missing known reflection or positive open-sky controls")
    gpu.require(sum(v["low_confidence_hit"] for v in checks)>0, "No low-confidence W1 hits exercised")
    gpu.require(checks[2]["unresolved"]>25 and checks[2]["changed_unresolved"]>25,
                "Open trace did not produce visible sky radiance")
    return checks


def check_fog_and_glint(runner,reference,shaders):
    from validate_fog import transmission
    scene=slab_scene(W,H,depth=2.75,pitch=PITCH,source_rgb=(.012,.022,.030))
    uniforms(scene,camera(PITCH,0),"sun",0,0.,0.)
    options=dict(SETTINGS,SHADOWS_ENABLED=False)
    select(reference)
    original=[render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=1,WATER_CELESTIAL_GLINT=g)) for g in (0,1)]
    select(shaders)
    cand=[render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=1,WATER_CELESTIAL_GLINT=g)) for g in (0,1)]
    fog=[render_resolve(runner,scene,dict(options,CELESTIAL_GLOW=flag,FOG_ENABLED=1,
                                         FOG_START=0.,FOG_DENSITY=.02)) for flag in (0,1)]
    peak=glint_error=fog_error=0.
    bins=[{"samples":0,"peak_observed":0.} for _ in range(4)]
    for y in range(H):
        for x in range(W):
            point=scene["front"][y][x]
            up=scene["up"]
            end_y=68.+sum(a*b for a,b in zip(point,up))
            direct_t=transmission(math.sqrt(sum(v*v for v in point)),origin=68.,end=end_y,density=.02,start=0.)
            weight=mirror_weight(scene,x,y)
            mu=sum(a*b for a,b in zip(unit(tuple(-v for v in point)),up))
            iface=.35*(.02+.98*(1.-mu)**5)
            confidence=max(0.,min(1.,weight/iface))
            idx=0 if confidence==0. else 1 if confidence<.25 else 2 if confidence<.75 else 3
            bins[idx]["samples"]+=1
            for i in range(3):
                du=original[1][y][x][i]-original[0][y][x][i]
                dn=cand[1][y][x][i]-cand[0][y][x][i]
                halo=cand[0][y][x][i]-original[0][y][x][i]
                bins[idx]["peak_observed"]=max(bins[idx]["peak_observed"],abs(halo))
                peak=max(peak,du);glint_error=max(glint_error,abs(du-dn))
                fog_error=max(fog_error,abs((fog[1][y][x][i]-fog[0][y][x][i])-halo*direct_t))
    gpu.require(peak>0.01 and glint_error<2.e-5, (peak,glint_error))
    gpu.require(fog_error<2.e-6 and bins[0]["peak_observed"]==0., (fog_error,bins))
    gpu.require(all(b["samples"]>=35 for b in bins), bins)
    result=dict(max_visible_narrow_glint=peak,max_narrow_glint_change=glint_error,
                max_single_fog_leg_error=fog_error,capture_confidence_bins=bins)
    print("Fog and narrow glint",result,flush=True)
    return result


def check_layer_fallback(runner):
    scene=slab_scene(W,H,depth=2.75,pitch=PITCH)
    uniforms(scene,camera(PITCH,0),"sun",0,0.,0.)
    tex=scene["textures"]
    for y in range(H):
        for x in range(W):
            stripe=x%4
            if stripe<=2:
                owner=tex["colortex8"][y][x]
                tex["colortex8"][y][x]=((0.,2./255,1.)[stripe],*owner[1:])
            else:
                r=tex["depthtex0"][y][x];tex["depthtex0"][y][x]=(r[0]*.9,*r[1:])
    images=[render_resolve(runner,scene,dict(SETTINGS,CELESTIAL_GLOW=flag)) for flag in (0,1)]
    gpu.require(images[0]==images[1] and all(px==tex["colortex0"][y][x] for y,row in enumerate(images[1]) for x,px in enumerate(row)), "Unowned or inconsistent translucent layers changed their native RGBA")
    return dict(missing_owner=W*H//4,multiple_water_layers=W*H//4,glass_or_translucent_blocker=W*H//4,
                depth_disagreement=W*H//4,all_rgba_exact=True)


def main():
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--reference",default="fce9ae6a3c2eac0d7e7c94e465c3fc0e6db5af2d",
                     help="Git revision used to recover the previous production shaders")
    arg.add_argument("--reference-shaders",type=Path,help="Optional independently frozen shaders directory")
    arg.add_argument("--expected-digest",help="Require this normalized candidate SHA256")
    arg.add_argument("--shaders",type=Path,default=compiler.ROOT/"shaders")
    arg.add_argument("--report",type=Path,required=True)
    arg.add_argument("--cxx",default=shutil.which("g++"),help="Native C++ compiler for the WGL harness")
    arg.add_argument("--plate",type=Path)
    arg.add_argument("--controls-only",action="store_true")
    args=arg.parse_args()
    if args.cxx is None:arg.error("Supply --cxx or put g++ on PATH")
    args.report=args.report.resolve()
    if not args.controls_only and args.plate is None:
        arg.error("--plate is required for the mirror comparison")
    if args.plate is not None:
        args.plate = args.plate.resolve()
        if args.plate == args.report:
            arg.error("The report and image need distinct filenames")
    for file in (args.plate,args.report):
        if file is not None and file.exists():raise ValueError("Choose fresh output files")
    with tempfile.TemporaryDirectory(dir=args.report.parent,prefix="halo-draw-") as temp:
        runner=gpu.Runner(Path(temp),args.cxx)
        revision=None
        if args.reference_shaders is None:
            revision,previous=archived_tree(Path(temp),args.reference)
            args.reference_shaders=previous/"shaders"
        select(args.reference_shaders);reference_hash=gpu.shader_digest()
        select(args.shaders);candidate_hash=gpu.shader_digest()
        if args.expected_digest not in (None,candidate_hash):raise ValueError("Candidate differs from requested shader digest")
        rows=[]
        if not args.controls_only:
            rows=run(runner,args.reference_shaders,args.shaders,Path(temp)/'lake.png')
        select(args.shaders)
        slopes=check_tilted_wave_normals(runner)
        outcomes=check_owned_visibility(runner)
        paths=check_fog_and_glint(runner,args.reference_shaders,args.shaders)
        layers=check_layer_fallback(runner)
        select(args.shaders);gpu.require(gpu.shader_digest()==candidate_hash,"Candidate shaders changed during checks")
        select(args.reference_shaders);gpu.require(gpu.shader_digest()==reference_hash,"Reference shaders changed during checks")
        if not args.controls_only:
            with args.plate.open('xb') as out:
                out.write((Path(temp)/'lake.png').read_bytes())
    report=dict(ok=True,reference_commit=revision,reference_shader_sha256=reference_hash,shader_sha256=candidate_hash,driver=runner.gl,
                camera_pitch_degrees=PITCH,body_elevation_degrees=10,rows=rows,sloped_surfaces=slopes,trace_outcomes=outcomes,lighting=paths,layer_fallback=layers,
                scope="Native sky, composite1 and final on synthetic planar lake and roof inputs. Matched up/down camera, sun or moon at 10 degrees, halo controls for air, Fresnel, local light, rough specular and SSR visibility. No Minecraft world, frame timing or inferred off-screen visibility.")
    with args.report.open("x", encoding="utf8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")

if __name__=="__main__":
    main()
