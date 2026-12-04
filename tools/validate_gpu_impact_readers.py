"""Render tagged and untagged interfaces through prior and candidate water consumers."""
import argparse
from pathlib import Path
import json
import shutil
import tempfile

import compile_glsl
import validate_gpu
from validate_gpu import Runner, require
from validate_gpu_ribbon_filter import AngularPatch, draw as render_ribbons, scene_for
from validate_gpu_water_planar import prepare_tiles, valid
from validate_gpu_water_temporal import draw_temporal, temporal_scene
from validate_gpu_water_transport import render_resolve, slab_scene
from validate_iris_water_patch import archived_tree


def select_tree(path):
    compile_glsl.SHADERS = validate_gpu.SHADERS = path
    compile_glsl.expand.cache_clear()


def tag_tops(scene, subtype):
    for y, row in enumerate(scene["textures"]["colortex8"]):
        for x, owner in enumerate(row):
            if 0.99 < owner[0] * 255.0 < 1.01:
                alpha = (0,2,3)[(x+y) % 3] if subtype == "mixed" else {"fall": 2, "clipped": 3}[subtype]
                row[x] = (*owner[:3], alpha / 255.0)
    return scene


def optics_inputs(byte, alpha, kind):
    scene = slab_scene()
    for y, row in enumerate(scene["textures"]["colortex8"]):
        for x, owner in enumerate(row):
            a = (0,2,3)[(x+y) % 3] if kind == "mixed" else alpha
            row[x] = (byte / 255.0, *owner[1:3], a / 255.0)
            if kind == "sheet":
                depth = scene["textures"]["colortex7"][y][x][3]
                scene["textures"]["colortex7"][y][x] = (2.0, 0.15, 0.0, depth)
    return scene


def different_pixels(a, b):
    return sum(left != right for row1, row2 in zip(a,b) for left,right in zip(row1,row2))


def lip_witness_cases(runner):
    # Each centre ray sees a distinct depth record at precisely the same screen
    # position as its expected lip. The candidate must resolve the 3-D offset.
    cases = (
        ("local-pool",1,0,0.,True), ("local-sheet",254,0,0.,True),
        ("pool-3.5cm-near",1,0,-.035,True), ("sheet-7.5cm-near",254,0,-.075,False),
        ("unrelated-pool-2m-near",1,0,-2.,False), ("unrelated-sheet-2m-near",254,0,-2.,False),
        ("unrelated-pool-2m-behind",1,0,2.,False), ("unrelated-sheet-2m-behind",254,0,2.,False),
        ("foreground-glass",255,0,-.3,False), ("foreground-rock",0,0,-.3,False),
        ("background-through-inset",0,0,.3,True), ("falling-top",1,2,0.,False),
        ("clipped-receiver",1,3,0.,False),
    )
    w,h = len(cases),3
    scene = slab_scene(w,h)
    bindings = {name:(kind,value) for name,kind,value in scene["uniforms"]}
    proj = bindings["gbufferProjection"][1]
    def raw(z):
        return 0.5 * (-proj[10] + proj[14]/z) + 0.5
    surface, owners, depths = [],[],[]
    for y in range(h):
        srow,orow,drow = [],[],[]
        for x,(_,byte,subtype,metres,_) in enumerate(cases):
            u = ((x+.5)*2./w-1.)/proj[0]
            v = ((y+.5)*2./h-1.)/proj[5]
            z = 4.0 + metres/(1.+u*u+v*v)**.5
            depth = raw(z)
            geometry = (2.,.1,0.) if byte == 254 else (0.,1.,0.)
            srow.append((*geometry,depth))
            orow.append((byte/255.,0.,1.,subtype/255.))
            drow.append((depth,0.,0.,1.))
        surface.append(srow);owners.append(orow);depths.append(drow)
    source = compile_glsl.expand(compile_glsl.SHADERS/"composite1.fsh")
    require(source.count("void main()") == 1, "Locate production composite1 entry")
    wrapper = source[:source.index("void main()")] + """
uniform float expectedDepth;
void main() {
    ivec2 size = textureSize(colortex8,0);
    vec2 ndc = 2.0 * gl_FragCoord.xy / vec2(size) - 1.0;
    vec4 h = gbufferProjectionInverse * vec4(ndc, 2.0 * expectedDepth - 1.0, 1.0);
    color = vec4(waterImpactLipVisible(h.xyz/h.w,size) ? 1.0 : 0.0, 0.0, 0.0, 1.0);
}
"""
    pair = runner.pair("composite1",dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                                         WATER_OPTICS=1,WATER_STYLE=1,WATER_FOAM=1,WATER_IMPACT_FOAM=1),wrapper)
    uniforms = [(n,*bindings[n]) for n in ("gbufferProjection","gbufferProjectionInverse","gbufferModelViewInverse")]
    uniforms.append(("expectedDepth","f1",(raw(4.),)))
    img = runner.render("projectively coincident lip/surface pairs",pair,w,h,
                        (("colortex8",owners,"RGBA8"),("colortex7",surface,"RGBA32F"),("depthtex0",depths,"R32F")),
                        uniforms,optional=["gbufferModelViewInverse"])
    results = {}
    for x,(label,byte,subtype,distance,expected) in enumerate(cases):
        observed = [img[y][x][0] for y in range(h)]
        require(observed == [float(expected)]*h, f"Projected lip {label}: {observed}")
        results[label] = dict(owner_bytes=[byte,subtype],world_offset_m=distance,accepted=expected)
    return results





def compare_consumers(runner, previous, candidate):
    options = dict(WATER_IMPACT_FOAM=0, WATER_FOAM=1, WATER_STYLE=1, WATER_WAVES=0,
                   WATER_FLOW=0, WATER_FALLING_STREAKS=0, SHADOWS_ENABLED=0)
    select_tree(previous)
    ordinary = render_resolve(runner, optics_inputs(1,0,"pool"), options)
    native = render_resolve(runner, optics_inputs(255,0,"sheet"), options)
    changed = different_pixels(ordinary,native)
    require(changed >= 70, "Positive optical reference is inactive")
    select_tree(candidate)
    checks = {}
    for label, active, byte, alpha, shape, expected in (
        ("unadapted-tag",0,1,2,"fall",native), ("falling-top",1,1,2,"fall",ordinary),
        ("raw-clipped-without-adapter",0,1,3,"clipped",native), ("clipped-top",1,1,3,"clipped",ordinary),
        ("ordinary-top",1,1,0,"pool",ordinary), ("ordinary-falling-and-clipped-tops",1,1,0,"mixed",ordinary),
        ("covered-clipped-top",1,255,3,"clipped",native),
        ("falling-side",1,254,0,"sheet",native), ("glass-and-side",1,255,0,"sheet",native),
        ("side-and-falling-top",1,255,2,"fall",native), ("exit",1,1,1,"fall",native),
    ):
        output = render_resolve(runner, optics_inputs(byte,alpha,shape), dict(options,WATER_IMPACT_FOAM=active))
        require(output == expected, "Optics output differs for "+label)
        checks[label] = "parent transmission" if expected is ordinary else "parent fallback"

    active = dict(options, WATER_IMPACT_FOAM=1)
    scene = slab_scene(48,32,2.,55.)
    select_tree(previous)
    bounds = prepare_tiles(runner,scene,dict(options,WATER_REFRACTION=1))["colortex11"]
    valid_count = sum(valid(pixel) for row in bounds for pixel in row)
    require(valid_count == 8, "Parent planar-tile control is inactive")
    prior_refracted = render_resolve(runner,scene,dict(options,WATER_REFRACTION=1))
    prior_transport = render_resolve(runner,scene,dict(options,WATER_REFRACTION=0))
    refracted_pixels = different_pixels(prior_refracted,prior_transport)
    require(refracted_pixels > 0, "Parent refracted positive control is inactive")
    select_tree(candidate)
    tagged = tag_tops(scene,"mixed")
    refracted = render_resolve(runner,tagged,dict(active,WATER_REFRACTION=1))
    require(refracted == prior_refracted, "Three mixed top classes changed refracted radiance")
    mixed = prepare_tiles(runner,tagged,dict(active,WATER_REFRACTION=1))["colortex11"]
    require(mixed == bounds, "Alternating tops contaminated planar bounds")
    tagged["textures"]["colortex8"][12][20] = (254/255.,0.,0.,0.)
    blocked = prepare_tiles(runner,tagged,dict(active,WATER_REFRACTION=1))["colortex11"]
    require(not valid(blocked[1][2]) and valid(blocked[2][4]), "Side classification did not invalidate only its tile region")

    select_tree(previous)
    temporal = temporal_scene()
    history = draw_temporal(runner,temporal,options,history=True)
    displayed = draw_temporal(runner,temporal,options)
    active_history = sum(0. < pixel[3] < 1. for row in history for pixel in row)
    require(active_history > 100, "Water history control is inactive")
    select_tree(candidate)
    tag_tops(temporal,"mixed")
    require(draw_temporal(runner,temporal,active,history=True) == history, "Mixed top types changed filtered history")
    require(draw_temporal(runner,temporal,active) == displayed, "Mixed top types changed displayed temporal water")

    temporal["textures"]["colortex8"][5][5] = (1.,0.,0.,3/255.)
    covered_history = draw_temporal(runner,temporal,active,history=True)
    require(covered_history[5][5] == (0.,0.,0.,2.), "Foreground-covered clipped top retained water history")

    select_tree(previous)
    sky = scene_for(55.,AngularPatch(55.,12.,3.,.23))
    point = render_ribbons(runner,sky,0,extra=options)
    filtered = render_ribbons(runner,sky,1,extra=options)
    responsive = different_pixels(point,filtered)
    require(responsive > 0,"Reflected ribbon control is inactive")
    select_tree(candidate)
    tag_tops(sky,"mixed")
    require(render_ribbons(runner,sky,1,extra=active) == filtered, "Mixed owners changed the filtered aurora")
    return dict(lip_depth_cases=lip_witness_cases(runner), optical_cases=checks, distinct_optical_control_pixels=changed, prior_valid_planar_tiles=valid_count,
                mixed_tile_bounds_exact=True, local_sheet_rejects_tile=True, prior_refraction_changed_pixels=refracted_pixels,
                mixed_refraction_exact=True, temporal_active_pixels=active_history, covered_top_rejects_history=True,
                temporal_color_and_storage_exact=True, ribbon_filter_changed_pixels=responsive, mixed_ribbon_filter_exact=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shaders",type=Path,default=compile_glsl.SHADERS)
    parser.add_argument("--reference",default="7bc1625")
    parser.add_argument("--report",required=True,type=Path)
    parser.add_argument("--cxx",default=shutil.which("g++"))
    args=parser.parse_args()
    shader_dir=args.shaders.resolve()
    output=args.report.resolve()
    require(output.parent.is_dir() and not output.exists(),"Select a fresh JSON report")
    select_tree(shader_dir)
    digest=validate_gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=output.parent,prefix="impact-readers-") as tmp:
        scratch=Path(tmp)
        commit,prior=archived_tree(scratch,args.reference)
        runner=Runner(scratch,args.cxx)
        results=compare_consumers(runner,prior/"shaders",shader_dir)
        data=dict(ok=True,shader_sha256=digest,reference_commit=commit,gl=runner.gl,results=results,
                  scope="Native production composite, composite1 and composite5. Authored geometry and histories. No Minecraft frame.")
    require(validate_gpu.shader_digest()==digest,"Shaders changed during the comparison")
    with output.open("x",encoding="utf8") as stream:json.dump(data,stream,indent=2)
    print("PASS native transport, refraction tiles, temporal color/history and reflected ribbon filter", flush=True)


if __name__=="__main__":
    main()
