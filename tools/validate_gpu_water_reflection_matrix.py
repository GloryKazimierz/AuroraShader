"""Replay the adjacent water regression suites in one untimed OpenGL context."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import validate_gpu as gpu
from render_water_shore_sequence import Sequence
from validate_gpu_water_bounds import bounds_tests
from validate_gpu_water_reflection_stability import stability_tests
from validate_gpu_water_screen_reflection import screen_reflection_tests
from validate_gpu_water_transport import reflection_tests, reflected_fog_tests
from validate_gpu_water_underwater import underwater_tests


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--cxx", default=shutil.which("g++"))
    args = parser.parse_args()
    target = (gpu.ROOT / args.report).resolve()
    gpu.require(gpu.ROOT in target.parents and not target.exists(), "Use a fresh project report")
    digest = gpu.shader_digest()
    results = {}
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent, prefix="aurora-reflection-") as tmp:
        with sequence(Path(tmp), args.cxx) as runner:
            for label, suite in (("screen", screen_reflection_tests),
                                 ("stability", stability_tests),
                                 ("bounds", bounds_tests),
                                 ("radiance", reflection_tests),
                                 ("reflected_fog", reflected_fog_tests),
                                 ("underwater", underwater_tests)):
                extra = (gpu.compare,) if suite == screen_reflection_tests else ()
                results[label] = suite(runner, *extra)
                if label == "screen":
                    # The legacy ray suite also exercises the material integration.
                    results["style"] = results[label].pop("water_style")
                print("PASS", label, flush=True)
            data = dict(ok=True, shader_sha256=digest, graphics=runner.gl,
                        draws=sum(1 for _ in Path(tmp).glob("render-*.txt")),
                        scope="Synthetic OpenGL regression draws. No Iris runtime or FPS measurement.",
                        results=results)
    gpu.require(gpu.shader_digest() == digest, "Shader tree changed during the run")
    text = json.dumps(data, indent=2, allow_nan=False)
    with target.open("x", encoding="utf8", newline="\n") as report:
        report.write(text + "\n")
    print("PASS", data["draws"], "draws")


if __name__ == "__main__":
    main()
