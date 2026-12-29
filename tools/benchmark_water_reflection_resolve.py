"""Time the real composite1 fragment on three fixed synthetic window reflections.

Same driver and inputs, with both raw HDR output and the full final frame
compared for each normal. No upload, shader build or readback in GPU timings.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
import render_water_ray_budget as windows
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require


def compare_frame(left, right):
    changed = 0
    peak = 0.
    for row, other in zip(left, right):
        for a, b in zip(row, other):
            require(a[3] == b[3], "Coverage changed")
            delta = max(abs(u-v) for u,v in zip(a,b))
            changed += delta != 0.
            peak = max(peak, delta)
    return dict(changed_pixels=changed, max_abs=peak)


def validate(runner, trees):
    hashes = {label: bind(root) for label,root in trees.items()}
    require(hashes["baseline"] != hashes["candidate"], "Choose two shader revisions")
    observations = []
    for index, angle in enumerate(windows.ANGLES):
        inputs, uniforms = windows.fixture(angle)
        required = {"colortex5","colortex6","depthtex1"}
        require(required <= {key for key,_,_ in inputs}, "Missing reflection inputs")
        optional = [key for key,_,_ in inputs+uniforms if key not in required]
        draws, frames, controls, shaders = {}, {}, {}, {}
        runner.draws = []
        for label, root in trees.items():
            require(bind(root) == hashes[label], "Unexpected shader tree")
            pair = runner.pair("composite1", windows.OPTIONS)
            shaders[label] = hashlib.sha256(pair[1].read_bytes()).hexdigest()
            linear = runner.render(label,pair,windows.N,windows.N,inputs,uniforms,optional=optional)
            draws[label] = (*runner.draws[-1],runner.sources)
            hdr_hash = hashlib.sha256(runner.last_output.read_bytes()).hexdigest()
            final = runner.render("Display",runner.pair("final",windows.OPTIONS),
                                  windows.N,windows.N,[("colortex0",linear,"RGBA32F")])
            require(windows.bench.finite_image(linear) and windows.bench.finite_image(final),
                    "Invalid display or linear output")
            frames[label] = linear,final
            controls[label] = dict(linear_sha256=hdr_hash,
                                   display_sha256=hashlib.sha256(runner.last_output.read_bytes()).hexdigest())
            band = [windows.sample(linear,x,y)[0] for y in windows.BAND_Y for x in windows.BAND_X]
            require(len(band)==900 and sum(band)/len(band)>.08, "Unlit window band")
        require(len(set(shaders.values()))==2, "Resolve shader unchanged")
        before, after = frames.values()
        diffs = {key:compare_frame(before[i],after[i]) for i,key in enumerate(("linear","display"))}
        result = measure(runner,draws,"windows"+str(index))
        result.update(normal_degrees=angle,frames=controls,comparisons=diffs,
                      fragment_sha256=shaders)
        observations.append(result)
        print(angle, result["summary"], diffs, flush=True)
    require(hashes=={key:bind(tree) for key,tree in trees.items()}, "Shader files changed")
    return dict(ok=all(r["frames"]["baseline"]==r["frames"]["candidate"] for r in observations),
                scope=__doc__,graphics=runner.gl,baseline_sha256=hashes["baseline"],
                shader_sha256=hashes["candidate"],settings=windows.OPTIONS,
                size=[windows.N,windows.N],timed_draws_per_revision_per_angle=64,
                cases=observations)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline",type=Path,required=True)
    p.add_argument("--shaders",type=Path,default=gpu.SHADERS)
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--cxx",default=shutil.which("g++"))
    args = p.parse_args()
    trees = dict(baseline=args.baseline,candidate=args.shaders)
    dest = args.report.resolve()
    require(args.cxx and not dest.exists() and all(t.resolve() not in dest.parents for t in trees.values()),
            "Need a new report outside both shader trees and a compiler")
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix="ssr-composite-") as tmp:
        data = validate(timer(Path(tmp),args.cxx),trees)
    with dest.open("x",encoding="utf8",newline="\n") as stream:
        stream.write(json.dumps(data,indent=2,allow_nan=False)+"\n")
    require(data["ok"], "Window comparison differs, inspect the report")


if __name__=="__main__":
    main()
