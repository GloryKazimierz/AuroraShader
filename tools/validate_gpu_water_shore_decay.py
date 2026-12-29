"""Feed actual half-float foam history back across a receding synthetic bank.

One dry bank at the first instant is removed to isolate surviving coverage.
The water plane itself remains fixed. A freshly generated crest may take over,
so measure the half-life on old patches that survived the full interval.
"""
import argparse
import json
from pathlib import Path
import shutil
from statistics import mean, median
import tempfile

import render_water_fft_gallery as gallery
from render_water_shore_sequence import Sequence
from render_water_shore_breakup import bind, shared_sources
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
import validate_gpu_water_transport as scene
from validate_gpu_water_shore_breakup import add_bank, BANK, H, OPTIONS
from validate_water_depth import inverse_matrix

W, STEPS, DT = 224, 13, .05


def inspect(runner, times, fields, reference=False, reject_interval=None):
    fft = fields is not None
    options = dict(OPTIONS, WATER_FOAM=2, WATER_FFT=int(fft), IRIS_FEATURE_COMPUTE_SHADERS=fft,
                   IRIS_FEATURE_CUSTOM_IMAGES=fft)
    pair = runner.pair("composite1", options)
    slab = scene.slab_scene(W,H,depth=2.,pitch=90.)
    dry = scene.slab_scene(W,H,depth=2.,pitch=90.)
    add_bank(dry)
    projection = next(u[2] for u in slab["uniforms"] if u[0]=="gbufferProjection")
    previous = matrix_uniform(inverse_matrix(slab["model"]))
    uniforms = slab["uniforms"]+[
        ("previousCameraPositionInt","i3",(0,68,0)),
        ("previousCameraPositionFract","f3",(0.,0.,0.)),
        ("gbufferPreviousModelView","m4",previous), ("gbufferPreviousProjection","m4",projection),
        ("frameTime","f1",(reject_interval if reject_interval is not None else DT,))]
    state = metadata = [[(0.,)*4]*W for _ in range(H)]
    edge = []
    for i,t in enumerate(times):
        inputs = (dry if i==0 else slab)["textures"]
        textures = [(name,v,scene.FORMATS[name]) for name,v in inputs.items()]
        textures += [("colortex13",state,"RGBA16F"), ("colortex14",metadata,"RG32F")]
        params = uniforms+[("frameTimeCounter","f1",(t,)),("frameCounter","i1",(100+i,))]
        optional = list(inputs)+[v[0] for v in params]
        if fft:
            field = fields[i]
            textures += [("waterFftMomentSampler",field["moments"],"RGBA32F"),
                         ("waterFftDisplacementSampler",field["displacement"],"RG32F"),
                         ("waterFftPreviousDisplacementSampler",field["previous"],"RG32F")]
        color = runner.render("Receding bank",pair,W,H,textures,params,optional=optional,
                              capture_all=True,extra_targets=((1,1,"RGBA16F"),(2,2,"RG32F")))
        require(all(p[3]==q[3] for row,source in zip(color,inputs["colortex0"])
                    for p,q in zip(row,source)), "Alpha changed")
        state,metadata = [gallery.read_field(Path(str(runner.last_output)+".slot"+str(k)),W,H)
                          for k in (1,2)]
        strip = state[BANK][8:-8]
        require(all(0.<=v[0]<=.6005 and 0.<=v[1]<=2.5 for v in strip), "Invalid foam history")
        require(all(v[1]==101+i for v in metadata[BANK][8:-8]), "Missing history stamp")
        edge.append(strip)
    # With this camera and a 50 ms step the projected movement of the wave
    # map is normally below half a texel. Never discard a failed history by
    # reclassifying it as fresh coverage without checking the surviving count.
    strong = [i for i,v in enumerate(edge[0]) if v[0]>.3]
    kept = [i for i in strong if all(abs(row[i][1]-k*DT)<.005 for k,row in enumerate(edge))]
    tracked = [sum(abs(row[i][1]-k*DT)<.005 for i in strong)
               for k,row in enumerate(edge)]
    require(len(strong)>20, "Too few initial strong patches")
    if reject_interval is not None:
        require(max(v[1] for v in edge[-1])==0., "Mismatched interval admitted stale FFT history")
        return dict(rejected=True, interval_s=reject_interval, time_s=times,
                    strong=len(strong), history_pixels=sum(v[1]>0. for v in edge[-1]))
    if reference:
        require(tracked[1]>len(strong)//2 and not kept, "Old FFT dropout not reproduced: "+str(tracked))
        return dict(strong=len(strong), kept=len(kept), tracked_by_age=tracked,
                    stamps_exact=True, alpha_exact=True)
    require(len(kept)>=.60*len(strong), "Lost old shore foam: "+str(tracked))
    ratios = [median(row[i][0]/edge[0][i][0] for i in kept) for row in edge]
    errors = [abs(v-2**(-k*DT/.65)) for k,v in enumerate(ratios)]
    require(max(errors)<.01, "Unexpected history decay "+str(ratios))
    return dict(strong=len(strong), kept=len(kept), tracked_by_age=tracked,
                median_surviving_fractions=ratios,
                peak_median_error=max(errors), alpha_exact=True, stamps_exact=True,
                first_coverage_mean=mean(v[0] for v in edge[0]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--cxx", default=shutil.which("g++"))
    p.add_argument('--baseline', type=Path, required=True)
    p.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and not any(tree.resolve() in path.parents
            for tree in (args.baseline,args.shaders)), "Use a fresh output outside both shader trees")
    previous = bind(args.baseline)
    shared = shared_sources(gallery.OPTIONS)
    digest = bind(args.shaders)
    require(shared == shared_sources(gallery.OPTIONS) and digest!=previous,
            "Expected distinct resolves with identical ocean compute")
    schedule = [17.+k*DT for k in range(STEPS+1)]
    # The 50 ms step from 3599.98 crosses the hour by 30 ms. Installed
    # Iris sets the counter to 0, not 0.03. Check both sides of the reset.
    schedule.extend([3599.93,3599.98]+[k*DT for k in range(STEPS-1)])
    # 19 ms falls short of the hour by 0.53 ms. This fits within the
    # usual FFT tolerance but cannot justify a reset to zero.
    schedule.extend([3599.98046875,0.])
    with tempfile.TemporaryDirectory(dir=path.parent,prefix="bank-decay-") as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            fields,times,driver = gallery.native_frames(runner,args.cxx,schedule)
            n = STEPS+1
            require(bind(args.baseline)==previous, "Reference changed")
            old = inspect(runner, times[:n], fields[:n], reference=True)
            print("Before",old,flush=True)
            require(bind(args.shaders)==digest, "Candidate changed")
            outputs = dict(before=old, fft=inspect(runner, times[:n], fields[:n]))
            print("After",outputs["fft"],flush=True)
            outputs['wrap'] = inspect(runner,times[n:2*n],fields[n:2*n])
            outputs['stale'] = inspect(runner,times[:2],fields[:2],reject_interval=.06)
            outputs['early_reset'] = inspect(runner,times[-2:],fields[-2:],reject_interval=.019)
            outputs['analytic'] = inspect(runner,times[:n],None)
    require(gpu.shader_digest()==digest, "Shader tree changed during measurement")
    report = dict(ok=True,shader_sha256=digest,scope=__doc__,time_s=times[:n],wrap_time_s=times[n:2*n],
                  baseline_sha256=previous,shared_sources=shared,
                  graphics=runner.gl,compute=driver["gl"],**outputs)
    gpu.write_text(path,json.dumps(report,indent=2,allow_nan=False)+"\n")
    print("Surviving fractions", {k:v["median_surviving_fractions"][-1] for k,v in outputs.items() if "median_surviving_fractions" in v})


if __name__=="__main__":
    main()
