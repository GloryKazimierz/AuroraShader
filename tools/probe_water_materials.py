r"""Check the shader pack's two water selectors against installed MC 1.21.11/Iris/Sodium, offline.

Requires Python 3.10+, a JDK 21, and the Fabric remapped client created by a previous game run.
Example on Windows: python -B tools/probe_water_materials.py --report D:\MinecraftShaders\water-materials.json
No Minecraft client, server, world or mod loader is started.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_java(command, cwd, env):
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                            errors="replace", timeout=120)
    if result.returncode:
        details = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{Path(command[0]).name} exited {result.returncode}\n{details}")
    return result.stdout


def verify_fluid_dispatch(javap, flags, scratch, env, iris, sodium):
    def disassemble(jar, name):
        return run_java([javap, *flags, "-p", "-c", "-classpath", str(jar), name], scratch, env)

    mixin = disassemble(iris, "net.irisshaders.iris.compat.sodium.mixin.MixinChunkMeshBuildTask")
    liquid = mixin.split("private void iris$onRenderLiquid(", 1)[1].split("private void ", 1)[0]
    pattern = r"class_3610\.method_15759:.*?Object2IntMap\.getInt:.*?iconst_1.*?VertexEncoderInterface\.beginBlock:"
    if not re.search(pattern, liquid, re.DOTALL):
        raise ValueError("unknown Iris fluid dispatch, review before using these IDs")

    renderer = disassemble(sodium, "net.caffeinemc.mods.sodium.client.render.chunk.compile.pipeline.DefaultFluidRenderer")
    # Bytecode offsets are scoped to the exact Sodium binary under test. The face starts
    # with the flowing sprite and can substitute a neighbour-selected overlay afterwards.
    if not re.search(r"1606: aload\s+10\s+1608: iconst_1\s+1609: aaload", renderer):
        raise ValueError("unknown Sodium side sprite selection")
    if not re.search(r"1661:.*?shouldShowFluidOverlay:.*?1671: iconst_2\s+1672: aaload", renderer, re.DOTALL):
        raise ValueError("unknown Sodium overlay selection")


def parse_results(output):
    lines = output.splitlines()
    raw = list(csv.DictReader(line for line in lines if line.startswith("input,") or line[:1].isdigit()))
    if len(raw) != 16:
        raise ValueError("incomplete fluid level report")
    levels = [{k: (v == "true" if k == "fluid_falling" else int(v)) for k, v in row.items()} for row in raw]
    controls = [line.split(",") for line in lines if line.startswith("control,")]
    if len(controls) != 9:
        raise ValueError("incomplete nonwater/waterlogged controls")
    return levels, [dict(material=name, block_model_id=int(model), fluid_render_id=int(fluid))
                    for _, name, model, fluid in controls]


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, default=Path(os.environ.get("APPDATA", "."))/".minecraft")
    parser.add_argument("--block-properties", type=Path, default=here.parent/"shaders"/"block.properties")
    parser.add_argument("--report", type=Path, required=True, help="new JSON file for the captured results")
    parser.add_argument("--scratch-dir", type=Path, help="temporary build directory; defaults to the report folder")
    parser.add_argument("--client-jar", type=Path, help="installed Fabric-remapped 1.21.11 client when several are present")
    args = parser.parse_args()
    args.report = args.report.resolve()
    if args.report.exists():
        parser.error(f"report already exists: {args.report}")
    if not args.report.parent.is_dir():
        parser.error(f"create the report parent directory first: {args.report.parent}")
    candidate = args.block_properties.resolve(strict=True)
    game = args.game_dir.resolve(strict=True)
    manifest = game/"versions"/"1.21.11"/"1.21.11.json"
    iris = game/"mods"/"iris-fabric-1.10.5+mc1.21.11.jar"
    sodium = game/"mods"/"sodium-fabric-0.8.4+mc1.21.11.jar"
    clients = sorted((game/".fabric"/"remappedJars").glob("minecraft-1.21.11-*/client-intermediary.jar"))
    if args.client_jar:
        client = args.client_jar.resolve(strict=True)
    elif len(clients) == 1:
        client = clients[0]
    else:
        parser.error("specify --client-jar to select the installed Fabric 1.21.11 remapped client")
    libraries = json.loads(manifest.read_text(encoding="utf8"))["libraries"]
    dependencies = [game/"libraries"/lib["downloads"]["artifact"]["path"] for lib in libraries
                    if "artifact" in lib.get("downloads", {})]
    jdk = shutil.which("javac")
    if not jdk:
        parser.error("JDK 21 javac was not found on PATH")
    bin_dir = Path(jdk).parent
    scratch_root = (args.scratch_dir or args.report.parent).resolve()
    scratch_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="water-materials-", dir=scratch_root) as tmp:
        scratch = Path(tmp)
        # Snapshot the exact bytes the JVM consumes, including Java properties continuations.
        candidate_data = candidate.read_bytes()
        selectors = scratch/"block.properties"
        selectors.write_bytes(candidate_data)
        config = scratch/"log4j2.xml"
        config.write_text('<Configuration status="OFF"><Appenders/><Loggers><Root level="off"/></Loggers></Configuration>\n')
        env = dict(os.environ, TMP=str(scratch), TEMP=str(scratch))
        flags = ["-XX:-UsePerfData", f"-Duser.home={scratch}", f"-Djava.io.tmpdir={scratch}", f"-Dlog4j2.configurationFile={config}"]
        tool_flags = ["-J"+flag for flag in flags]
        verify_fluid_dispatch(bin_dir/"javap", tool_flags, scratch, env, iris, sodium)
        cp = os.pathsep.join(str(p) for p in [scratch, iris, sodium, client, *dependencies] if p.is_file() or p == scratch)
        run_java([jdk, *tool_flags, "-proc:none", "-cp", cp, "-d", str(scratch),
                  str(here/"probes"/"WaterMaterialProbe.java")], scratch, env)
        output = run_java([bin_dir/"java", *flags, "-cp", cp, "WaterMaterialProbe", str(selectors)], scratch, env)
        levels, controls = parse_results(output)
    # Open exclusively only after all measurements and assertions have succeeded.
    report = dict(ok=True, execution="Offline Java registry/material mapping and installed fluid-dispatch bytecode",
                  jars={p.name: sha256(p) for p in (iris, sodium, client)},
                  block_properties_sha256=hashlib.sha256(candidate_data).hexdigest(),
                  block_properties_lf_sha256=hashlib.sha256(candidate_data.replace(b"\r\n", b"\n")).hexdigest(),
                  levels=levels, controls=controls)
    with args.report.open("x", encoding="utf8", newline="\n") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(f"16 water levels, two negative selectors and nine controls passed. Report: {args.report}")


if __name__ == "__main__":
    main()
