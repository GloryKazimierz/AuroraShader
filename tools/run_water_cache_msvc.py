"""Use the repository's OpenGL harness in one Windows process with MSVC.

Run from an x64 Visual Studio Developer shell. Supply a Khronos header root
with GL/glext.h, GL/wglext.h and KHR/khrplatform.h, followed by a suite name
and its usual arguments. The ordinary standalone tools still use MinGW.
"""
import argparse
import ctypes as ct
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import benchmark_water_ray_budget as ray_cost
import benchmark_water_reflection_resolve as resolve_cost
import validate_gpu as gpu
import validate_gpu_water_reflection_matrix as matrix
import validate_gpu_water_trace_cache as cache
import validate_gpu_water_trace_edges as edges
import validate_iris_water_patch as iris


# gpu_fft_dynamics_harness.cpp already includes the graphics harness. Only
# rename the compute entry point, keeping both render implementations intact.
BRIDGE = r"""
extern "C" __declspec(dllexport) const char* invokeTest(int argc, char** argv) {
    static std::string payload;
    std::ostringstream output;
    auto prevOut = std::cout.rdbuf(output.rdbuf());
    auto prevErr = std::cerr.rdbuf(output.rdbuf());
    try {
        if (argc>1 && std::string(argv[1])=="--run") auroraComputeHarnessMain(argc,argv);
        else auroraGraphicsHarnessMain(argc,argv);
    } catch (...) { output << "Unexpected native exception"; }
    std::cout.rdbuf(prevOut);
    std::cerr.rdbuf(prevErr);
    payload = output.str();
    return payload.c_str();
}
"""


def build(root, cl, headers):
    # Copy only the extension declarations. MSVC supplies its own CRT and SDK.
    includes = root/"headers"
    for name in ("GL/glext.h", "GL/wglext.h", "KHR/khrplatform.h"):
        (includes/name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(headers/name, includes/name)
    sources = gpu.ROOT/"tools"
    source = (sources/"gpu_fft_dynamics_harness.cpp").read_text("utf8")
    entry = "int main(int argc,char** argv)"
    gpu.require(source.count(entry)==1, "Compute harness entry changed")
    unit = root/"native_bench.cpp"
    unit.write_text(source.replace(entry,entry.replace("main","auroraComputeHarnessMain"))+BRIDGE,
                    encoding="utf8", newline="\n")
    binary = root/"native_bench.dll"
    flags = ["/nologo","/std:c++17","/EHsc","/O2","/MT","/utf-8","/LD"]
    subprocess.run([cl,*flags,"/I"+str(includes),"/I"+str(sources),str(unit),
                    "/Fo"+str(unit.with_suffix(".obj")),"/Fe"+str(binary),"/link",
                    "opengl32.lib","gdi32.lib","user32.lib"], cwd=root,
                   env=dict(os.environ, TMP=str(root), TEMP=str(root)), check=True, timeout=120)
    return binary


def run(library, suite):
    # One call at a time. The ABI returns a borrowed JSON string copied by ctypes.
    entry = library.invokeTest
    entry.argtypes = [ct.c_int,ct.POINTER(ct.c_char_p)]
    entry.restype = ct.c_char_p

    def invoke(*args):
        argv = [b"aurora"]+[str(arg).encode("utf8") for arg in args]
        data = (ct.c_char_p*(len(argv)+1))(*argv,None)
        result = json.loads(entry(len(argv),data))
        gpu.require(result["ok"],str(result))
        return result

    class Local:
        def __init__(self,scratch,cxx):
            self.scratch = scratch
            self.sequence = 0
            self.gl = self.last_manifest = self.last_output = None
            self.environment = dict(os.environ, TMP=str(scratch), TEMP=str(scratch))
            self.build = dict(compiler="MSVC",mode="in-process",
                              source_sha256=sha256((gpu.ROOT/"tools/gpu_harness.cpp").read_bytes()).hexdigest())

        def call(self,*args):
            result = invoke(*args)
            gpu.require(isinstance(result["gl"],dict), "Invalid GPU identity")
            if self.gl is None:
                self.gl = result["gl"]
            gpu.require(result["gl"]==self.gl,"Driver changed")
            return result

        def __enter__(self):
            return self

        def __exit__(self,*args):
            pass

    class Draw(Local,gpu.Runner):
        pass

    class Timer(Local,ray_cost.CaptureTimer):
        pass

    if suite == "bed-motion":
        import validate_gpu_water_bed_motion
        validate_gpu_water_bed_motion.main(timer=Timer)
    elif suite == "analytic-cost":
        import benchmark_water_analytic
        benchmark_water_analytic.main(timer=Timer)
    elif suite == "wind-cost":
        import benchmark_water_wind
        benchmark_water_wind.main(timer=Timer)
    elif suite == "foreground":
        import validate_gpu_foreground
        validate_gpu_foreground.main(sequence=Draw)
    elif suite == "scene-aa":
        import validate_gpu_scene_aa
        validate_gpu_scene_aa.main(sequence=Draw,timer=Timer)
    elif suite == "scene-gallery":
        import render_scene_aa
        render_scene_aa.main(sequence=Draw)
    elif suite == "weather-light":
        import validate_gpu_weather_light
        validate_gpu_weather_light.main(sequence=Draw)
    elif suite == "shadow-edge":
        import validate_gpu_shadow_edge
        validate_gpu_shadow_edge.main(sequence=Draw)
    elif suite == "shadow-rain":
        import validate_gpu_shadow_rain
        validate_gpu_shadow_rain.main(sequence=Draw)
    elif suite == "dimension-fog":
        import validate_gpu_dimension_fog
        validate_gpu_dimension_fog.main(sequence=Draw)
    elif suite == "dimension-gallery":
        import render_dimension_fog
        render_dimension_fog.main(sequence=Draw)
    elif suite == "balance":
        import validate_gpu_water_balance
        validate_gpu_water_balance.main(sequence=Draw)
    elif suite == "wind-energy":
        import solar_energy
        solar_energy.main(sequence=Draw)
    elif suite == "wind-phases":
        import solar_phases
        solar_phases.main(sequence=Draw)
    elif suite == "wind":
        import validate_gpu_water_wind
        validate_gpu_water_wind.main(sequence=Draw)
    elif suite == "sunset":
        import validate_gpu_water_sunset
        validate_gpu_water_sunset.main(sequence=Draw)
    elif suite == "analytic":
        import validate_gpu_water_analytic
        validate_gpu_water_analytic.main(sequence=Draw)
    elif suite == "creek":
        import validate_gpu_water_creek
        validate_gpu_water_creek.main(sequence=Draw)
    elif suite == "reflection-edge":
        import validate_gpu_reflection_edge
        validate_gpu_reflection_edge.main(timer=Timer)
    elif suite == "bed-rim":
        import validate_gpu_water_bed_rim
        validate_gpu_water_bed_rim.main(timer=Timer)
    elif suite == "bed-fast":
        import validate_gpu_water_bed_fast
        validate_gpu_water_bed_fast.main(timer=Timer)
    elif suite == "bed-cost":
        import benchmark_water_bed_edges
        benchmark_water_bed_edges.main(timer=Timer)
    elif suite == "stepped":
        import validate_gpu_water_stepped
        validate_gpu_water_stepped.main(timer=Timer)
    elif suite == "clear-tiles":
        import validate_gpu_clear_tiles
        validate_gpu_clear_tiles.main(timer=Timer)
    elif suite == "focal":
        import validate_gpu_water_focal
        validate_gpu_water_focal.main(timer=Timer)
    elif suite == "reach":
        import validate_gpu_water_reach
        validate_gpu_water_reach.main(sequence=Draw)
    elif suite == "lake-extent":
        import validate_gpu_water_lake_extent
        validate_gpu_water_lake_extent.main(timer=Timer)
    elif suite == "lake-horizon":
        import validate_gpu_water_lake_horizon
        validate_gpu_water_lake_horizon.main(timer=Timer)
    elif suite == "horizon":
        import validate_gpu_water_horizon
        validate_gpu_water_horizon.main(sequence=Draw)
    elif suite == "internal-edge":
        import validate_gpu_water_internal_edge
        validate_gpu_water_internal_edge.main(sequence=Draw)
    elif suite == "window":
        import validate_gpu_water_window
        validate_gpu_water_window.main(sequence=Draw)
    elif suite == "clip-edge":
        import validate_gpu_water_clip_edge
        validate_gpu_water_clip_edge.main(sequence=Draw)
    elif suite == "pool-crops":
        import render_water_pool
        render_water_pool.main(sequence=Draw)
    elif suite == "pool":
        import validate_gpu_water_pool
        validate_gpu_water_pool.main(sequence=Draw)
    elif suite == "inlay":
        import render_water_inlay
        render_water_inlay.main(sequence=Draw)
    elif suite == "wall":
        import validate_gpu_water_refraction_wall
        validate_gpu_water_refraction_wall.main(sequence=Draw)
    elif suite == "window-cost":
        import benchmark_water_window
        benchmark_water_window.main(timer=Timer)
    elif suite == "filter-cost":
        import benchmark_water_filters
        benchmark_water_filters.main(timer=Timer)
    elif suite == "filters":
        import validate_gpu_water_filters
        validate_gpu_water_filters.main(sequence=Draw)
    elif suite == "subpixel":
        import validate_gpu_water_subpixel
        validate_gpu_water_subpixel.main(sequence=Draw)
    elif suite == "stencil":
        import validate_gpu_water_ssr_stencil
        validate_gpu_water_ssr_stencil.main(sequence=Draw)
    elif suite == "level":
        import validate_gpu_water_level_bed
        validate_gpu_water_level_bed.main(sequence=Draw)
    elif suite == "glow-replay":
        import render_waterfall_glow
        render_waterfall_glow.main(sequence=Draw)
    elif suite == "glow":
        import validate_gpu_waterfall_glow
        validate_gpu_waterfall_glow.main(sequence=Draw)
    elif suite == "foam-cost":
        import benchmark_water_foam_history
        benchmark_water_foam_history.main(sequence=Draw)
    elif suite == "foam-strip":
        import render_water_foam_history
        render_water_foam_history.main(sequence=Draw)
    elif suite == "foam":
        import validate_gpu_impact_foam_temporal
        validate_gpu_impact_foam_temporal.main(sequence=Draw)
    elif suite == "chute":
        import render_water_rapids
        render_water_rapids.main(timer=Timer)
    elif suite == "rapids":
        import validate_gpu_water_rapids
        validate_gpu_water_rapids.main(sequence=Draw)
    elif suite == "currents":
        import validate_gpu_water_harmonics
        validate_gpu_water_harmonics.main(sequence=Draw)
    elif suite == "stream":
        import render_water_harmonics
        render_water_harmonics.main(sequence=Draw)
    elif suite == "capture":
        import benchmark_water_current
        benchmark_water_current.main(timer=Timer)
    elif suite == "iris":
        iris.main(runner_type=Draw,compute_driver=invoke)
    elif suite in ("rays","edges","matrix"):
        {"rays":cache,"edges":edges,"matrix":matrix}[suite].main(sequence=Draw)
    elif suite in ("resolve","cost"):
        {"resolve":resolve_cost,"cost":ray_cost}[suite].main(timer=Timer)
    else:
        print(json.dumps(invoke("--probe"),indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("headers",type=Path)
    parser.add_argument("suite",choices=("probe","rays","edges","matrix","iris","resolve","cost",
                                         "currents","stream","capture","rapids","chute","foam",
                                         "foam-strip","foam-cost","glow","glow-replay","level",
                                         "filters","filter-cost","window-cost","subpixel","stencil","wall","inlay","pool","pool-crops","clip-edge","window","internal-edge","horizon","lake-horizon","lake-extent","reach","focal","clear-tiles","stepped","bed-motion","bed-rim","bed-cost","bed-fast","reflection-edge","creek","analytic","analytic-cost","sunset","wind","wind-cost","wind-phases","wind-energy","balance",
                                         "foreground","dimension-fog","dimension-gallery",
                                         "weather-light","shadow-edge","shadow-rain",
                                         "scene-aa","scene-gallery"))
    parser.add_argument("options",nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cl = shutil.which("cl.exe")
    gpu.require(os.name=="nt" and cl and ct.sizeof(ct.c_void_p)==8, "Need x64 MSVC and Python")
    sys.argv = [args.suite,*args.options,"--cxx",cl]
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix="aurora-msvc-") as tmp:
        library = ct.CDLL(str(build(Path(tmp),cl,args.headers.resolve(strict=True))))
        try:
            run(library,args.suite)
        finally:
            # Unload our own temporary DLL before Windows removes its directory.
            release = ct.WinDLL("kernel32").FreeLibrary
            release.argtypes = [ct.c_void_p]
            release.restype = ct.c_int
            gpu.require(release(library._handle), "Native test library still open")


if __name__ == "__main__":
    main()
