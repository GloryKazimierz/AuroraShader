"""Run installed Iris patchers, link their output and check the patched ocean compute graph.

Example on Windows:
  python -B tools/validate_iris_water_patch.py --iris-jar <installed Iris jar> --report docs/validation/NEW.json
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile

from compile_glsl import ROOT, configure
from validate_gpu import Runner, quote, require, shader_digest
from validate_settings_profiles import load_profiles
from validate_water_fft_integration import expanded

HOST = r'''package net.irisshaders.iris;
import net.irisshaders.iris.config.IrisConfig;
// Headless host for the pack patch test. No game lifecycle or configuration I/O.
public final class Iris {
    public static final IrisLogging logger = new IrisLogging("AuroraShader.IrisPatchCheck");
    private static final IrisConfig config = new IrisConfig(null, null);
    public static IrisConfig getIrisConfig() { return config; }
}
'''
JAVA = r'''import java.nio.file.*;
import java.util.*;
import net.irisshaders.iris.pipeline.transform.*;
import net.irisshaders.iris.shaderpack.preprocessor.JcppProcessor;
import net.irisshaders.iris.shaderpack.parsing.CommentDirective;
import net.irisshaders.iris.shaderpack.parsing.CommentDirectiveParser;
import net.irisshaders.iris.shaderpack.texture.TextureStage;
import net.irisshaders.iris.gl.blending.AlphaTest;
import it.unimi.dsi.fastutil.objects.Object2ObjectOpenHashMap;

public class WaterPatcher {
    static String source(Path directory, String stage) throws Exception {
        return JcppProcessor.glslPreprocessSource(Files.readString(directory.resolve(stage+".glsl")),List.of());
    }
    public static void main(String[] args) throws Exception {
        Path list = Path.of(args[0]).toAbsolutePath();
        for (String line : Files.readAllLines(list)) {
            String[] spec = line.split("\\t");
            Path directory = list.resolveSibling(spec[0]);
            String program = spec[1];
            var stage = TextureStage.valueOf(spec[2]);
            if (spec[3].equals("compute")) {
                String output = TransformPatcher.patchCompute(program,source(directory,"COMPUTE"),stage,new Object2ObjectOpenHashMap<>());
                Files.writeString(directory.resolve("out.comp"),output);
            } else {
                String vertex = source(directory,"VERTEX");
                String fragment = source(directory,"FRAGMENT");
                if (spec[0].startsWith("impact-history-route-")) {
                    String routing = CommentDirectiveParser.findDirective(fragment, CommentDirective.Type.RENDERTARGETS)
                        .map(CommentDirective::getDirective).orElseThrow().strip();
                    Files.writeString(directory.resolve("iris-route.txt"), routing);
                }
                var outputs = spec[3].equals("sodium")
                    ? TransformPatcher.patchSodium(program,vertex,null,null,null,fragment,AlphaTest.ALWAYS,new Object2ObjectOpenHashMap<>())
                    : TransformPatcher.patchComposite(program,vertex,null,fragment,stage,new Object2ObjectOpenHashMap<>());
                Files.writeString(directory.resolve("out.vert"),outputs.get(PatchShaderType.VERTEX));
                Files.writeString(directory.resolve("out.frag"),outputs.get(PatchShaderType.FRAGMENT));
            }
            System.out.println("Transformed "+spec[0]);
        }
    }
}
'''

LIBRARIES = {
    "com.google.code.gson:gson", "com.google.guava:guava", "commons-io:commons-io",
    "it.unimi.dsi:fastutil", "org.apache.commons:commons-lang3",
    "org.apache.logging.log4j:log4j-api", "org.apache.logging.log4j:log4j-core",
    "org.joml:joml", "org.lwjgl:lwjgl", "org.lwjgl:lwjgl-opengl", "org.slf4j:slf4j-api",
}
COMPUTE = ("setup", "begin", "begin1", "begin2")


def checked(args, directory, timeout=160):
    result = subprocess.run(list(map(str, args)), cwd=directory, capture_output=True, text=True,
                            encoding="utf8", errors="replace", timeout=timeout,
                            env=dict(os.environ,TMP=str(directory),TEMP=str(directory),TMPDIR=str(directory)))
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


def prepare_java(work, jar, *, water_window=False, scene=False):
    mod = jar.resolve()
    game = mod.parent.parent
    with ZipFile(mod) as package:
        metadata = json.loads(package.read("fabric.mod.json"))
        # Select the same installed game-library versions as this Iris build.
        version_match = re.search(r"mc(\d+(?:\.\d+)+)", mod.name)
        require(version_match is not None, "Name the installed Iris jar with its mc version")
        version = version_match[1]
        manifest = json.loads((game/"versions"/version/(version+".json")).read_text(encoding="utf8"))
        paths, found = [], set()
        for lib in manifest["libraries"]:
            coordinate = ":".join(lib["name"].split(":")[:2])
            if coordinate in LIBRARIES and len(lib["name"].split(":")) == 3:
                paths.append(game/"libraries"/lib["downloads"]["artifact"]["path"])
                found.add(coordinate)
        require(found == LIBRARIES and all(p.is_file() for p in paths), "Missing game-library dependency")
        bundled = []
        for prefix in ("antlr4-runtime-", "glsl-transformer-", "jcpp-"):
            name, = [n for n in package.namelist() if n.startswith("META-INF/jars/"+prefix) and n.endswith(".jar")]
            path = work/Path(name).name
            path.write_bytes(package.read(name))
            bundled.append(path)
    cp = os.pathsep.join(map(str, [work, mod, *bundled, *paths]))
    java = JAVA
    if water_window:
        # Match both Iris SKY_BASIC layouts without changing other patcher clients.
        vanilla = """spec[3].startsWith("sky-basic")
                    ? TransformPatcher.patchVanilla(program,vertex,null,null,null,fragment,
                        spec[3].equals("sky-basic-color") ? net.irisshaders.iris.gl.blending.AlphaTests.NON_ZERO_ALPHA : AlphaTest.ALWAYS,
                        false,false,true,
                        new net.irisshaders.iris.gl.state.ShaderAttributeInputs(
                            spec[3].endsWith("-color"),false,false,false,false),
                        new Object2ObjectOpenHashMap<>())
                    : spec[3].equals("sodium")"""
        if scene:
            vanilla = """spec[3].startsWith("vanilla")
                    ? TransformPatcher.patchVanilla(program,vertex,null,null,null,fragment,
                        AlphaTest.ALWAYS,false,false,true,
                        new net.irisshaders.iris.gl.state.ShaderAttributeInputs(
                            true,!spec[3].endsWith("-color"),spec[3].endsWith("-entity"),
                            !spec[3].endsWith("-color"),!spec[3].endsWith("-color")),
                        new Object2ObjectOpenHashMap<>())
                    : """ + vanilla
        java = JAVA.replace('spec[3].equals("sodium")', vanilla)
    for name, source in (("Iris.java",HOST),("WaterPatcher.java",java)):
        (work/name).write_text(source,encoding="utf8")
    checked(["javac","-J-XX:-UsePerfData","-J-Djava.io.tmpdir="+str(work),"-proc:none","-cp",cp,"-d",work,
             work/"Iris.java",work/"WaterPatcher.java"],work)
    return cp, dict(name=mod.name,version=metadata["version"],sha256=sha256(mod.read_bytes()).hexdigest(),
                    game_version=version,bundled={p.name:sha256(p.read_bytes()).hexdigest() for p in bundled})


def archived_tree(work, revision):
    full_hash = checked(["git","rev-parse","--verify",revision+"^{commit}"],ROOT).strip()
    output=work/"reference"
    output.mkdir()
    data=subprocess.check_output(["git","archive","--format=zip",full_hash,"shaders"],cwd=ROOT)
    with ZipFile(BytesIO(data)) as archive:
        for entry in archive.infolist():
            dest=(output/entry.filename).resolve()
            require(output in dest.parents, "Invalid path in local Git archive")
            if entry.is_dir():
                dest.mkdir(parents=True,exist_ok=True)
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(archive.read(entry))
    return full_hash,output


def core_cases(tree):
    profiles=load_profiles(tree)
    capabilities=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_COMPUTE_SHADERS=True,
                      IRIS_FEATURE_CUSTOM_IMAGES=True)
    coastal=dict(profiles["WATER_MEDIUM"],**capabilities)
    ultra=dict(profiles["WATER_ULTRA"],**capabilities)
    for label,program,stage,kind,settings in (
        ("coastal-water","gbuffers_water","GBUFFERS_AND_SHADOW","sodium",coastal),
        ("coastal-resolve","composite1","COMPOSITE_AND_FINAL","graphics",coastal),
        ("ultra-shadow","shadow","GBUFFERS_AND_SHADOW","sodium",ultra),
        ("ultra-water","gbuffers_water","GBUFFERS_AND_SHADOW","sodium",ultra),
        ("ultra-deferred","deferred","DEFERRED","graphics",ultra),
        ("ultra-bed-tiles","composite","COMPOSITE_AND_FINAL","graphics",ultra),
        ("ultra-resolve","composite1","COMPOSITE_AND_FINAL","graphics",ultra),
        ("ultra-temporal","composite5","COMPOSITE_AND_FINAL","graphics",dict(ultra,WATER_TEMPORAL=1)),
        ("ultra-final","final","COMPOSITE_AND_FINAL","graphics",ultra),
    ):
        yield label,program,stage,kind,settings
    if "WATER_AURORA" in profiles:
        fantasy = dict(profiles["WATER_AURORA"], **capabilities)
        for label, program, stage, kind in (
            ("aurora-water", "gbuffers_water", "GBUFFERS_AND_SHADOW", "sodium"),
            ("aurora-resolve", "composite1", "COMPOSITE_AND_FINAL", "graphics"),
            ("aurora-final", "final", "COMPOSITE_AND_FINAL", "graphics"),
        ):
            yield label, program, stage, kind, fantasy
        if "WATER_AURORA_REFLECTION" in fantasy:
            for label, override in (("aurora-analytic-sky", {"WATER_SCREEN_REFLECTIONS": 0}),
                                    ("aurora-reflection-off", {"WATER_AURORA_REFLECTION": 0}),
                                    ("aurora-ribbons-off", {"AURORA_ENABLED": 0})):
                yield label, "composite1", "COMPOSITE_AND_FINAL", "graphics", dict(fantasy, **override)
        settings=tree/'shaders/lib/water_optics_settings.glsl'
        if re.search(r'^#define WATER_AURORA_FILTER\s', settings.read_text(), re.M):
            for setting in (0,1):
                yield f'aurora-filter-{setting}', 'composite1', 'COMPOSITE_AND_FINAL', 'graphics', dict(fantasy,WATER_AURORA_FILTER=setting)
    if (tree / 'shaders/lib/water_falling_settings.glsl').is_file():
        for level in range(4):
            yield f'falling-water-{level}', 'gbuffers_water', 'GBUFFERS_AND_SHADOW', 'sodium', dict(
                coastal, WATER_FLOW=1, WATER_FALLING_STREAKS=level)
        for label, override in (('no-flow', {'WATER_FLOW':0}), ('diagnostic', {'WATER_DIAGNOSTIC':1})):
            yield 'falling-water-'+label, 'gbuffers_water', 'GBUFFERS_AND_SHADOW', 'sodium', {
                **coastal, 'WATER_FALLING_STREAKS':2, **override}

    foam_options = tree / 'shaders/lib/water_foam_settings.glsl'
    if foam_options.is_file() and re.search(r'^#define WATER_IMPACT_FOAM\s', foam_options.read_text(), re.M):
        impact = dict(ultra, WATER_IMPACT_FOAM=1, WATER_FOAM=1, WATER_OPTICS=1, WATER_STYLE=1)
        # Verify the surface capture against the actual Sodium vertex layout and the visible resolve.
        for label, override in (
            ('local', {}),
            ('diagnostic-3', {'WATER_DIAGNOSTIC': 3}),
            ('no-motion', {'WATER_FALLING_STREAKS': 0, 'WATER_FLOW': 0, 'WATER_WAVES': 0}),
            ('off', {'WATER_IMPACT_FOAM': 0}),
            ('foam-off', {'WATER_FOAM': 0}),
            ('diagnostic-1', {'WATER_DIAGNOSTIC': 1}),
            ('diagnostic-3-no-optics', {'WATER_DIAGNOSTIC': 3, 'WATER_OPTICS': 0}),
            ('diagnostic-3-no-style', {'WATER_DIAGNOSTIC': 3, 'WATER_STYLE': 0}),
            ('no-indexed-blend', {'IRIS_FEATURE_PER_BUFFER_BLENDING': False}),
            ('ldr', {'SCENE_COLOR_MODE': 0}),
        ):
            options = dict(impact, **override)
            yield 'impact-'+label+'-capture', 'gbuffers_water', 'GBUFFERS_AND_SHADOW', 'sodium', options
            yield 'impact-'+label+'-resolve', 'composite1', 'COMPOSITE_AND_FINAL', 'graphics', options
        for label, program, overrides in (
            ('history', 'composite1', {'WATER_FOAM': 2}),
            ('refraction-tiles', 'composite', {'WATER_REFRACTION': 3, 'WATER_TRACE_TILES': 1}),
            ('refraction-resolve', 'composite1', {'WATER_REFRACTION': 3}),
            ('temporal', 'composite5', {'WATER_TEMPORAL': 1}),
            ('ribbon-filter', 'composite1', {'WATER_AURORA_REFLECTION': 1, 'WATER_AURORA_FILTER': 1,
                                              'AURORA_ENABLED': 1}),
            ('diagnostic-3-display', 'final', {'WATER_DIAGNOSTIC': 3}),
        ):
            yield 'impact-'+label, program, 'COMPOSITE_AND_FINAL', 'graphics', dict(impact, **overrides)

    for program in COMPUTE:
        yield program,program,"SETUP" if program=="setup" else "BEGIN","compute",ultra
    option_file=tree/"shaders/lib/water_diagnostic_settings.glsl"
    if option_file.is_file():
        declaration=re.search(r"#define WATER_DIAGNOSTIC \d+\s*//\s*\[([\d\s]+)\]", option_file.read_text())
        require(declaration is not None,"Missing enumerated diagnostic options")
        for mode in map(int,declaration[1].split()):
            if mode:
                for program in ("composite1","final"):
                    yield f"diagnostic-{mode}-{program}",program,"COMPOSITE_AND_FINAL","graphics",dict(ultra,WATER_DIAGNOSTIC=mode)


def cases(tree):
    for label, program, stage, kind, options in core_cases(tree):
        yield label, program, stage, kind, options
        if label.startswith("aurora-") and "WATER_IMPACT_RIPPLES" in options:
            yield "manual-ripple-off-"+label, program, stage, kind, dict(options, WATER_IMPACT_RIPPLES=0)

    profiles = load_profiles(tree)
    if "WATER_IMPACT_RIPPLES" not in profiles["BALANCED"]:
        return
    active = dict(profiles["WATER_MEDIUM"], IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                  IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True,
                  WATER_IMPACT_RIPPLES=1, WATER_FOAM=0, WATER_IMPACT_FOAM=0)
    for label, override in (
        ("isolated", {}), ("history", {"WATER_FOAM": 2, "WATER_IMPACT_FOAM": 1}),
        ("no-flow-waves", {"WATER_FLOW": 0, "WATER_WAVES": 0, "WATER_FALLING_STREAKS": 0}),
        ("off", {"WATER_IMPACT_RIPPLES": 0}), ("no-optics", {"WATER_OPTICS": 0}),
        ("no-style", {"WATER_STYLE": 0}), ("ldr", {"SCENE_COLOR_MODE": 0}),
        ("no-blend", {"IRIS_FEATURE_PER_BUFFER_BLENDING": False}), ("diag3", {"WATER_DIAGNOSTIC": 3}),
    ):
        opts = dict(active, **override)
        yield "ripple-"+label+"-capture", "gbuffers_water", "GBUFFERS_AND_SHADOW", "sodium", opts
        yield "ripple-"+label+"-resolve", "composite1", "COMPOSITE_AND_FINAL", "graphics", opts
    for label, program, override in (
        ("ssr", "composite1", {"WATER_SCREEN_REFLECTIONS": 1, "WATER_REFRACTION": 3}),
        ("analytic", "composite1", {"WATER_SCREEN_REFLECTIONS": 0, "WATER_AURORA_REFLECTION": 1,
                                       "WATER_AURORA_FILTER": 1, "AURORA_ENABLED": 1}),
        ("glint", "composite1", {"WATER_CELESTIAL_GLINT": 1}),
        ("temporal", "composite5", {"WATER_TEMPORAL": 1}),
        ("bed-tiles", "composite", {"WATER_REFRACTION": 3}),
    ):
        yield "ripple-"+label, program, "COMPOSITE_AND_FINAL", "graphics", dict(active, **override)


    foam_settings = tree/'shaders/lib/water_foam_settings.glsl'
    if not re.search(r'^#define AURORA_WATER_IMPACT_TEMPORAL_ACTIVE\b', foam_settings.read_text(), re.M):
        return
    # The existing capture/optical matrix is supplemented by writer/reader pairs
    # for every static/moving and local/persistent foam combination.
    for foam in (0,2):
        for temporal,speed,ripples in ((0,0,1),(0,1,1),(1,0,1),(1,1,1),(1,1,0)):
            settings = dict(active, WATER_FOAM=foam, WATER_TEMPORAL=temporal, WATER_WAVE_SPEED=speed,
                            WATER_IMPACT_RIPPLES=ripples)
            for entry in ("composite1","composite5"):
                name = f"impact-history-route-{foam}-{temporal}-{speed}-{ripples}-{entry}"
                yield name,entry,"COMPOSITE_AND_FINAL","graphics",settings


# (foam mode, impact foam, ripples, temporal filter, wave speed).
# Preserve the historical 20 routing labels above for comparisons with older packs.
FOAM_HISTORY = {
    "local":          (1,1,0,1,1),
    "persistent":     (2,1,0,1,2),
    "local-both":     (1,1,1,1,1),
    "persistent-both":(2,1,1,1,1),
    "ripple-only":    (0,1,1,1,1),
    "ripple-local":   (1,0,1,1,1),
    "impact-off":     (2,0,0,1,1),
    "foam-off":       (0,1,0,1,1),
    "frozen":         (1,1,0,1,0),
    "frozen-both":    (2,1,1,1,0),
    "unfiltered":     (2,1,0,0,1),
    "unfiltered-both":(1,1,1,0,1),
}


def foam_history_cases(tree):
    for label,program,stage,kind,options in core_cases(tree):
        if kind == "compute":
            yield label,program,stage,kind,options
        if label == "coastal-resolve":
            for name,(foam,impact,ripples,temporal,speed) in FOAM_HISTORY.items():
                settings = dict(options, WATER_DIAGNOSTIC=0, WATER_FOAM=foam, WATER_IMPACT_FOAM=impact,
                                WATER_IMPACT_RIPPLES=ripples, WATER_TEMPORAL=temporal,
                                WATER_WAVE_SPEED=speed)
                for entry in ("composite1","composite5"):
                    yield f"impact-history-route-{name}-{entry}",entry,stage,kind,settings


def compare_foam_history(reference, candidate):
    # With ripples the reader already uses the mask. Only the writer now
    # covers the aerated seam. Without ripples both stages gain the mask.
    # In the two ripple controls the same output moved after both resolve
    # branches. The source differs even when mask coverage stays identical.
    prefix = "impact-history-route-"
    changed = {prefix+name+"-composite1" for name in ("local","persistent","local-both","persistent-both",
                                                           "ripple-only","ripple-local")}
    changed.update(prefix+name+"-composite5" for name in ("local","persistent"))
    labels = {prefix+name+"-"+entry for name in FOAM_HISTORY for entry in ("composite1","composite5")}
    old = {r["case"]: r["output_sha256"] for r in reference["linked"]}
    new = {r["case"]: r["output_sha256"] for r in candidate["linked"]}
    require(old.keys() == new.keys() == labels | set(COMPUTE), "Incomplete foam history comparison")
    for name, hashes in old.items():
        require(hashes.keys() == new[name].keys(), "Different program stages: "+name)
        actual = {stage for stage,digest in hashes.items() if new[name][stage] != digest}
        require(actual == ({"frag"} if name in changed else set()), "Unexpected foam history change: "+name)
    fields = candidate["compute"]["readback_sha256"]
    require(fields == reference["compute"]["readback_sha256"] and len(fields) == 10,
            "Foam history affected FFT readback")
    return sorted(changed)


def compute_comparison(location, binary, environment):
    fields={}
    for label,filename in (("original","COMPUTE.glsl"),("patched","out.comp")):
        out=location/("fields-"+label)
        out.mkdir()
        paths=[location/p/filename for p in COMPUTE]
        args=list(map(str,[binary,"--run",*paths,out,"0","17"]))
        if callable(binary):
            driver=binary(*args[1:])
        else:
            run=subprocess.run(args,env=environment,capture_output=True,text=True,encoding="utf8",timeout=100,check=True)
            driver=json.loads(run.stdout)
        require(driver["ok"] and driver["frames"]==2,"Two native ocean frames required")
        fields[label]=out
    maxima={}
    readbacks={}
    for kind in ("seed","field","displacement","previous","moments"):
        worst=0.
        for frame in range(2):
            name=f"{kind}-{frame}.raw"
            raw=[(d/name).read_bytes() for d in fields.values()]
            require(len(raw[0])==len(raw[1]) and len(raw[0])>0,"Missing matching compute output")
            readbacks[name] = {stage: sha256(blob).hexdigest() for stage, blob in zip(fields, raw)}
            values=[struct.iter_unpack("<f",buf) for buf in raw]
            for (a,), (b,) in zip(*values):
                require(math.isfinite(a) and math.isfinite(b) and abs(a-b)<=2e-6+abs(a)*1e-6,
                        f"Patched {kind} field differs at frame {frame}: {a} vs {b}")
                worst=max(worst,abs(a-b))
        maxima[kind]=worst
    field=(fields["patched"]/"field-1.raw").read_bytes()
    pixels=list(struct.iter_unpack("<4f",field))
    require(max(abs(p[0]) for p in pixels)>1e-3 and all(p[3]==1 for p in pixels),"Patched field inactive")
    width = driver["field_width"]
    require(len(pixels) == width*64, "Wrong patched water atlas size")
    if width == 192:
        require(max(abs(p[1]) for i,p in enumerate(pixels) if i % width >= 128) > .001,
                "No long-wave slopes after Iris transformation")
    return dict(gl=driver["gl"],frames=[0,17],component_max_abs_error=maxima,
                readback_sha256=readbacks,peak_height=max(abs(p[0]) for p in pixels),
                field_width=width, moment_width=driver["moment_width"],
                begin2_groups=driver["begin2_groups"], image_bytes=driver["image_bytes"])


def footprint_cases(tree):
    # Exercise the three real profiles and a partially supported FFT profile.
    for item in core_cases(tree):
        label, program, stage, kind, options = item
        if kind == "compute" or label in ("coastal-water", "coastal-resolve",
                                        "ultra-water", "ultra-resolve", "ultra-shadow",
                                        "aurora-water", "aurora-resolve"):
            yield item
        if label in ("aurora-water", "aurora-resolve"):
            yield "no-images-"+label, program, stage, kind, dict(options, IRIS_FEATURE_CUSTOM_IMAGES=False)


SHORE_RESOLVES = {"coastal-resolve", "ultra-resolve", "aurora-resolve",
                  "shore-frozen", "shore-visualize", "shore-history"}


def shore_cases(tree):
    for item in core_cases(tree):
        label, program, stage, kind, options = item
        if kind == "compute" or label in SHORE_RESOLVES or label in (
                "aurora-water", "ultra-temporal", "ultra-shadow", "aurora-final"):
            yield item
        if label == "aurora-resolve":
            for mode, overrides in (
                    ("frozen", dict(WATER_WAVES=0)),
                    ("visualize", dict(WATER_DIAGNOSTIC=3)),
                    ("history", dict(WATER_FOAM=2, WATER_TEMPORAL=1)),
                    ("off", dict(WATER_FOAM=0)),
                    ("no-blend", dict(IRIS_FEATURE_PER_BUFFER_BLENDING=False)),
                    ("no-optics", dict(WATER_OPTICS=0)),
                    ("ldr", dict(SCENE_COLOR_MODE=0))):
                yield "shore-"+mode, program, stage, kind, dict(options, **overrides)


CLOCK_RESOLVES = {"ultra-resolve", "shore-history", "clock-analytic", "clock-flat"}


def clock_cases(tree):
    for item in shore_cases(tree):
        yield item
        label, program, stage, kind, options = item
        if label == "shore-history":
            yield "clock-analytic", program, stage, kind, dict(options, WATER_FFT=0)
            yield "clock-flat", program, stage, kind, dict(options, WATER_WAVES=0)


def compare_shore(reference, candidate, focus):
    expected = SHORE_RESOLVES
    if focus == "breakup":
        expected = SHORE_RESOLVES - {"shore-frozen"}
    if focus == "clock":
        expected = CLOCK_RESOLVES
    old = {item["case"]: item["output_sha256"] for item in reference["linked"]}
    new = {item["case"]: item["output_sha256"] for item in candidate["linked"]}
    require(len(old) == (20 if focus == "clock" else 18) and old.keys() == new.keys()
            and expected <= new.keys() and SHORE_RESOLVES <= new.keys(),
            "Incomplete shoreline matrix")
    for label, hashes in old.items():
        require(hashes.keys() == new[label].keys(), "Iris stages changed: "+label)
        changed = {key for key, value in hashes.items() if value != new[label][key]}
        require(changed == ({"frag"} if label in expected else set()),
                "Unexpected Iris shoreline change: "+label)
    require(reference["compute"]["readback_sha256"] == candidate["compute"]["readback_sha256"],
            "Shoreline change affected spectral compute")
    return sorted(expected)


# The diagnostic turns off artistic streaks but still captures the flow normal.
CURRENT_ACTIVE = {"falling-water-diagnostic", "coastal-water", "ultra-water", "aurora-water", "no-images-aurora-water",
                  *("falling-water-"+str(i) for i in range(4))}
CURRENT_BYPASS = {"falling-water-no-flow", "current-no-waves"}


# The ripples path calculates impactCoverage early, while the foam-only
# path obtains it after crest/shore history. Inspect both at actual profiles.
GLOW_RESOLVES = {'glow-local', 'glow-calm', 'glow-both', 'glow-fft', 'glow-history'}


def glow_cases(tree):
    for item in core_cases(tree):
        label,program,stage,kind,options = item
        if kind == 'compute' or label in ('coastal-water','coastal-resolve','aurora-resolve',
                                          'aurora-water','ultra-resolve','ultra-temporal','aurora-final'):
            yield item
        if label == 'coastal-resolve':
            live = dict(options, WATER_IMPACT_FOAM=1, WATER_BIOLUMINESCENCE=1,
                        WATER_IMPACT_RIPPLES=0, WATER_TEMPORAL=1)
            for name, overrides in (
                    ('local', {}),
                    ('calm', dict(WATER_WAVES=0)),
                    ('both', dict(WATER_IMPACT_RIPPLES=1)),
                    ('history', dict(WATER_FOAM=2)),
                    ('off', dict(WATER_BIOLUMINESCENCE=0)),
                    ('foam-off', dict(WATER_FOAM=0, WATER_IMPACT_RIPPLES=1)),
                    ('still', dict(WATER_WAVE_SPEED=0)),
                    ('no-impact', dict(WATER_IMPACT_FOAM=0)),
                    ('diagnostic', dict(WATER_DIAGNOSTIC=3)),
                    ('ldr', dict(SCENE_COLOR_MODE=0))):
                yield 'glow-'+name,program,stage,kind,dict(live,**overrides)
            yield 'glow-temporal','composite5',stage,kind,live
        if label == 'aurora-resolve':
            yield 'glow-fft',program,stage,kind,dict(options,WATER_IMPACT_FOAM=1)


def compare_glow(reference, candidate):
    old,new = ({r['case']: r['output_sha256'] for r in run['linked']} for run in (reference,candidate))
    require(old.keys() == new.keys() and GLOW_RESOLVES <= old.keys() and len(old) == 23,
            'Incomplete waterfall light comparison')
    for name, h in old.items():
        require(new[name].keys() == h.keys(), 'Changed program stages: '+name)
        diff = {k for k in h if h[k] != new[name][k]}
        require(diff == ({'frag'} if name in GLOW_RESOLVES else set()), 'Unexpected light change: '+name)
    fields = candidate['compute']['readback_sha256']
    require(fields == reference['compute']['readback_sha256'] and len(fields) == 10,
            'Changed wave simulation')
    return sorted(GLOW_RESOLVES)


def current_cases(tree):
    yield from footprint_cases(tree)
    for item in core_cases(tree):
        label, program, stage, kind, options = item
        if label.startswith("falling-water-"):
            yield item
        if label == "aurora-water":
            yield "current-no-waves", program, stage, kind, dict(options, WATER_WAVES=0)


SLOPE_HIGHLIGHTS = {"coastal-resolve", "ultra-resolve", "aurora-resolve",
                    "no-images-aurora-resolve", "slope-no-waves", "slope-roughness"}
SLOPE_BYPASS = {"slope-off", "slope-no-optics", "slope-ldr"}


def slope_cases(tree):
    for item in current_cases(tree):
        yield item
        label, program, stage, kind, options = item
        if label == "aurora-resolve":
            for name, overrides in (
                    ("no-waves", dict(WATER_WAVES=0)),
                    ("roughness", dict(WATER_DIAGNOSTIC=5)),
                    ("off", dict(WATER_CELESTIAL_GLINT=0)),
                    ("no-optics", dict(WATER_OPTICS=0)),
                    ("ldr", dict(SCENE_COLOR_MODE=0))):
                yield "slope-"+name, program, stage, kind, dict(options, **overrides)


def compare_current(reference, candidate, slope=False):
    old = {item["case"]: item["output_sha256"] for item in reference["linked"]}
    new = {item["case"]: item["output_sha256"] for item in candidate["linked"]}
    active = CURRENT_ACTIVE | SLOPE_HIGHLIGHTS if slope else CURRENT_ACTIVE
    bypass = CURRENT_BYPASS | SLOPE_BYPASS if slope else CURRENT_BYPASS
    require(len(new) == (25 if slope else 20) and new.keys() == old.keys()
            and (active | bypass) <= new.keys(), "Current matrix incomplete")
    for label, hashes in old.items():
        require(hashes.keys() == new[label].keys(), "Different program stages: "+label)
        changed = {k for k,v in hashes.items() if new[label][k] != v}
        require(changed == ({"frag"} if label in active else set()),
                "Unexpected current transformation: "+label)
    require(reference["compute"]["readback_sha256"] == candidate["compute"]["readback_sha256"],
            "Current affected FFT readback")
    return sorted(active)


def optical_filter_cases(tree):
    # Three shipping profiles, marching and chromatic transmission, and bypasses.
    for item in core_cases(tree):
        label,program,stage,kind,options = item
        if kind == 'compute' or label in ('coastal-resolve','ultra-water','ultra-resolve',
                                          'ultra-bed-tiles','aurora-resolve','aurora-final'):
            yield item
        if label == 'coastal-resolve':
            for name,overrides in (
                    ('march', dict(WATER_REFRACTION=2)),
                    ('rgb', dict(WATER_REFRACTION=3)),
                    ('legacy', dict(WATER_OPTICS=0)),
                    ('no-blend', dict(IRIS_FEATURE_PER_BUFFER_BLENDING=False))):
                yield 'filter-'+name,program,stage,kind,dict(options,**overrides)


FILTER_TRANSMISSION = {'ultra-resolve','filter-march','filter-rgb'}
FILTER_RESOLVES = FILTER_TRANSMISSION | {'coastal-resolve','aurora-resolve'}


def compare_filters(reference, candidate, changed=FILTER_RESOLVES, count=14):
    old,new = ({r['case']: r['output_sha256'] for r in run['linked']} for run in (reference,candidate))
    require(old.keys()==new.keys() and FILTER_RESOLVES | changed <= old.keys() and len(old)==count,
            'Incomplete optical filter matrix')
    for name, hashes in old.items():
        require(hashes.keys()==new[name].keys(),'Changed program stages: '+name)
        diff = {k for k,v in hashes.items() if new[name][k]!=v}
        require(diff==({'frag'} if name in changed else set()),'Unexpected optical change: '+name)
    fields = candidate['compute']['readback_sha256']
    require(fields==reference['compute']['readback_sha256'] and len(fields)==10,'Changed wave simulation')
    return sorted(changed)


WINDOW_STAGES = {
    "gbuffers_skybasic": ("sky", "GBUFFERS_AND_SHADOW", "sky-basic", "exitSkyTag"),
    "deferred": ("deferred", "DEFERRED", "graphics", "waterClearSkyTag"),
    "composite": ("bed-tiles", "COMPOSITE_AND_FINAL", "graphics", "waterSkyInterval"),
    "composite1": ("resolve", "COMPOSITE_AND_FINAL", "graphics", "waterSkyTransmission"),
}
WINDOW_CHANGED = {f"{prefix}-{suffix}" for prefix in ("high", "aurora", "ultra", "untiled")
                  for suffix, *_ in WINDOW_STAGES.values()} | {"high-sky-color"}
TIR_RESOLVES = {"high-resolve", "aurora-resolve", "ultra-resolve", "untiled-resolve"}


HORIZON_CAPTURES = {"high-water", "aurora-water", "ultra-water", "untiled-water"}
HORIZON_MARKERS = {"WATER_GRAZING_EXIT", "waterFootprintSample"}
# High and its untiled variant leave WATER_LAKE_GUARD off. Ultra and
# Aurora enable both the shadow-backed lake test and underwater optics.
LAKE_HORIZON_RESOLVES = {"ultra-resolve", "aurora-resolve"}
LAKE_EXTENT_MARKERS = {"waterLakeScreenExtent", "waterLakeHorizonCell"}
HORIZON_CHECKS = {"horizon", "lake_horizon", "lake_extent", "focal_reach", "clear_tiles"}
WINDOW_CHECKS = {
    "window": (WINDOW_CHANGED, 35),
    "tir": (TIR_RESOLVES, 35),
    "horizon": (HORIZON_CAPTURES | TIR_RESOLVES, 40),
    "lake_horizon": (LAKE_HORIZON_RESOLVES, 40),
    "lake_extent": (LAKE_HORIZON_RESOLVES, 40),
    "focal_reach": (LAKE_HORIZON_RESOLVES, 40),
    "clear_tiles": (LAKE_HORIZON_RESOLVES, 40),
}


def window_cases(tree, *, include_water=False):
    # Retain all clip cases, including the unchanged FFT, water and final programs.
    seen = set()
    for item in optical_filter_cases(tree):
        seen.add(item[0])
        yield item
    profiles = load_profiles(tree)
    capabilities = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, IRIS_FEATURE_COMPUTE_SHADERS=True,
                        IRIS_FEATURE_CUSTOM_IMAGES=True)
    high = dict(profiles["WATER_HIGH"], **capabilities)
    for prefix, settings in (
            ("high", high),
            ("aurora", dict(profiles["WATER_AURORA"], **capabilities)),
            ("ultra", dict(profiles["WATER_ULTRA"], **capabilities)),
            ("coastal", dict(profiles["WATER_MEDIUM"], **capabilities)),
            ("untiled", dict(high, WATER_TRACE_TILES=0)),
            ("disabled", dict(high, WATER_UNDERWATER=0))):
        # Ultra already has a Sodium capture in the clip matrix.
        if include_water and prefix+"-water" not in seen:
            yield prefix+"-water", "gbuffers_water", "GBUFFERS_AND_SHADOW", "sodium", settings
        for program, (suffix, stage, kind, _) in WINDOW_STAGES.items():
            label = f"{prefix}-{suffix}"
            if label not in seen:
                yield label, program, stage, kind, settings
    yield "high-sky-color", "gbuffers_skybasic", "GBUFFERS_AND_SHADOW", "sky-basic-color", high


# Both trees use the stepped Inlet preset for these comparisons.
CREEK_CAPTURES = {
    "high-water", "ultra-water", "coastal-water", "aurora-water", "untiled-water",
    "disabled-water", "inlet-gbuffers_water", "inlet-no-images-gbuffers_water",
}
ANALYTIC_FRAGMENTS = (
    {f"{name}-{stage}" for name in ("coastal", "high", "untiled", "disabled")
                       for stage in ("water", "resolve")}
    | {"filter-march", "filter-rgb", "inlet-no-images-gbuffers_water", "inlet-no-images-composite1"}
    | {f"span-{name}-{stage}" for name in ("zero", "flow-off", "diagnostic")
                              for stage in ("water", "resolve")}
    | {"span-glint-off-water"}
)
SUNSET_RESOLVES = (
    FILTER_RESOLVES | {"high-resolve", "untiled-resolve", "disabled-resolve",
                       "inlet-composite1", "inlet-no-images-composite1"}
    | {f"inlet-legacy-{i}-composite1" for i in range(4)}
    | {f"span-{name}-resolve" for name in ("waves-off", "detail-off", "zero", "flow-off", "diagnostic")}
)
WIND_RESOLVES = SUNSET_RESOLVES - {"span-waves-off-resolve", "span-detail-off-resolve"}
SPAN_CASES = {"analytic", "sunset", "wind", "balance"}
STEPPED_PAIRS = {"bed_motion", "reflection_edge", "creek"} | SPAN_CASES
STEPPED_CASES = STEPPED_PAIRS | {"stepped"}
INLET_CASES = STEPPED_CASES | {"inlet"}
# Include the three filter-only variants that compile the shared definition
# without tracing scene rays. All other stages must match byte for byte.
REFLECTION_EDGE_FRAGMENTS = (
    FILTER_RESOLVES | {"high-resolve", "untiled-resolve", "disabled-resolve",
                       "inlet-composite1", "inlet-no-images-composite1"}
    | {f"inlet-legacy-{mode}-composite1" for mode in range(4)}
)
STEPPED_FRAGMENTS = {"inlet-composite", "inlet-composite1", "inlet-no-images-composite1"}


def inlet_cases(tree, *, candidate, stepped=False, bed_motion=False):
    # Keep the historical planar comparison usable after Inlet adopts
    # stepped refraction. The stepped comparison uses real presets on both sides.
    yield from window_cases(tree,include_water=True)
    profiles = load_profiles(tree)
    expected = dict(profiles["WATER_AURORA"], WATER_REFLECTION_STEPS="128", WATER_REFRACTION="1",
                    WATER_REFLECTION_STRENGTH="0.75", WATER_WAVE_STRENGTH="1.0",
                    WATER_CLARITY="0.5", WATER_AURORA_FILTER="1")
    if stepped:
        # A motion comparison starts from the first stepped release.
        if candidate or bed_motion:
            expected["WATER_REFRACTION"] = "4"
        require(profiles.get("WATER_INLET") == expected, "Incorrect stepped comparison preset")
    elif candidate:
        require(profiles.get("WATER_INLET") in (expected, dict(expected, WATER_REFRACTION="4")),
                "Incorrect Moonlit Inlet controls")
    settings = dict(profiles["WATER_INLET"] if stepped else expected,
                    IRIS_FEATURE_PER_BUFFER_BLENDING=True, IRIS_FEATURE_COMPUTE_SHADERS=True,
                    IRIS_FEATURE_CUSTOM_IMAGES=True)
    if stepped:
        for mode in range(4):
            for entry in ("composite", "composite1"):
                yield (f"inlet-legacy-{mode}-{entry}", entry, "COMPOSITE_AND_FINAL", "graphics",
                       dict(settings, WATER_REFRACTION=mode))
    for entry,stage,kind in (("shadow","GBUFFERS_AND_SHADOW","sodium"),
                              ("gbuffers_water","GBUFFERS_AND_SHADOW","sodium"),
                              ("gbuffers_skybasic","GBUFFERS_AND_SHADOW","sky-basic"),
                              ("deferred","DEFERRED","graphics"), ("deferred1","DEFERRED","graphics")):
        yield "inlet-"+entry,entry,stage,kind,settings
    for entry in ("composite","composite1","composite2","composite3","composite4","composite5","final"):
        yield "inlet-"+entry,entry,"COMPOSITE_AND_FINAL","graphics",settings
    for label,flags in (("no-images",dict(IRIS_FEATURE_CUSTOM_IMAGES=False,IRIS_FEATURE_COMPUTE_SHADERS=False)),
                        ("no-blend",dict(IRIS_FEATURE_PER_BUFFER_BLENDING=False))):
        for entry,stage,kind in (("gbuffers_water","GBUFFERS_AND_SHADOW","sodium"),
                                 ("composite1","COMPOSITE_AND_FINAL","graphics")):
            yield "inlet-"+label+"-"+entry,entry,stage,kind,dict(settings,**flags)


def ssr_cases(tree):
    yield from footprint_cases(tree)
    for item in core_cases(tree):
        label, program, stage, kind, options = item
        if label in ("ultra-temporal", "ultra-bed-tiles", "aurora-final"):
            yield item
        if label == "aurora-water":
            yield "ssr-legacy-water", program, stage, kind, dict(options, WATER_OPTICS=0)
        if label == "aurora-resolve":
            for name, overrides in (
                    ("untiled", dict(WATER_TRACE_TILES=0)),
                    ("tiled-long", dict(WATER_TRACE_TILES=1, WATER_REFLECTION_STEPS=128)),
                    ("off", dict(WATER_SCREEN_REFLECTIONS=0)),
                    ("surface", dict(WATER_UNDERWATER=0)),
                    ("diagnostic", dict(WATER_DIAGNOSTIC=3)),
                    ("unguarded", dict(WATER_LAKE_GUARD=0)),
                    ("legacy", dict(WATER_OPTICS=0)),
                    ("no-blend", dict(IRIS_FEATURE_PER_BUFFER_BLENDING=False)),
                    ("ldr", dict(SCENE_COLOR_MODE=0)),
                    ("history", dict(WATER_TEMPORAL=1))):
                yield "ssr-"+name, program, stage, kind, dict(options, **overrides)


SSR_CAPTURE = {"ultra-water", "aurora-water", "no-images-aurora-water"}
SSR_RESOLVE = {"ultra-resolve", "aurora-resolve", "no-images-aurora-resolve",
               "ssr-untiled", "ssr-tiled-long", "ssr-surface", "ssr-diagnostic",
               "ssr-unguarded", "ssr-history"}
# These two variants still include the filter definition without a live SSR ray.
SSR_FILTER_ONLY = {"coastal-resolve", "ssr-off"}


def compare_ssr(reference, candidate, cache=False, level=False):
    old = {item["case"]: item["output_sha256"] for item in reference["linked"]}
    new = {item["case"]: item["output_sha256"] for item in candidate["linked"]}
    active = SSR_CAPTURE | SSR_RESOLVE
    if level:
        active = SSR_RESOLVE | SSR_FILTER_ONLY
    elif not cache:
        active = active | SSR_FILTER_ONLY
    require(len(new) == 27 and new.keys() == old.keys() and active <= new.keys(),
            "SSR matrix incomplete")
    for label, hashes in old.items():
        require(hashes.keys() == new[label].keys(), "Different SSR stages: "+label)
        changed = {k for k,v in hashes.items() if new[label][k] != v}
        require(changed == ({"frag"} if label in active else set()),
                "Unexpected SSR transformation: "+label)
    require(reference["compute"]["readback_sha256"] == candidate["compute"]["readback_sha256"],
            "SSR affected FFT readback")
    return sorted(active)


def compare_footprint(reference, candidate):
    expected = {"ultra-water", "ultra-resolve", "aurora-water", "aurora-resolve"}
    swell = reference["compute"]["field_width"] == 128 and candidate["compute"]["field_width"] == 192
    if swell:
        expected.add("ultra-shadow")
    old = {entry["case"]: entry["output_sha256"] for entry in reference["linked"]}
    new = {entry["case"]: entry["output_sha256"] for entry in candidate["linked"]}
    require(old.keys() == new.keys() and len(old) == 13, "Incomplete FFT profile checks")
    for label, hashes in old.items():
        require(hashes.keys() == new[label].keys(), "Transformed stage set changed: "+label)
        changed = {stage for stage in hashes if hashes[stage] != new[label][stage]}
        allowed = {"frag"} if label in expected else set()
        if swell and label in COMPUTE:
            allowed = {"comp"}
        require(changed == allowed,
                "Unexpected transformed footprint changes: "+label)
    return sorted(expected)


def analytic_cases(tree, *, candidate):
    yield from inlet_cases(tree,candidate=candidate,stepped=True,bed_motion=True)
    base = dict(load_profiles(tree)["WATER_MEDIUM"], IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True)
    for label,settings in (("waves-off",dict(WATER_WAVES=0)), ("detail-off",dict(WATER_SURFACE_DETAIL=0)),
                           ("zero",dict(WATER_WAVE_STRENGTH=0.0)), ("flow-off",dict(WATER_FLOW=0)),
                           ("glint-off",dict(WATER_CELESTIAL_GLINT=0)), ("diagnostic",dict(WATER_DIAGNOSTIC=5))):
        options = dict(base,**settings)
        yield f"span-{label}-water","gbuffers_water","GBUFFERS_AND_SHADOW","sodium",options
        yield f"span-{label}-resolve","composite1","COMPOSITE_AND_FINAL","graphics",options


def scene_cases(tree, world_light=False):
    """Link every graphics entry at least once plus a few common alternatives."""
    profiles = load_profiles(tree)
    features = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True, IRIS_FEATURE_COMPUTE_SHADERS=True,
                    IRIS_FEATURE_CUSTOM_IMAGES=True)
    standard = dict(profiles["BALANCED"],**features)
    high = dict(profiles["WATER_HIGH"],**features)
    ultra = dict(profiles["WATER_ULTRA"],**features)
    for path in sorted((tree/"shaders").glob("*.fsh")):
        program = path.stem
        stage = "COMPOSITE_AND_FINAL"
        kind = "graphics"
        if program.startswith("gbuffers_") or program=="shadow":
            stage = "GBUFFERS_AND_SHADOW"
            kind = "vanilla"
            if program in ("shadow","gbuffers_terrain","gbuffers_water"):
                kind = "sodium"
            elif program=="gbuffers_skybasic":
                kind = "sky-basic"
            elif program=="gbuffers_basic":
                kind = "vanilla-color"
            elif program in ("gbuffers_hand","gbuffers_block","gbuffers_entities"):
                kind = "vanilla-entity"
        elif program.startswith("deferred"):
            stage = "DEFERRED"
        elif program.startswith("prepare"):
            stage = "PREPARE"
        yield "scene-"+program,program,stage,kind,standard
    yield "color-sky","gbuffers_skybasic","GBUFFERS_AND_SHADOW","sky-basic-color",standard
    for name,settings in (("light",profiles["LIGHT"]),("high",high),("ultra",ultra)):
        yield name+"-deferred","deferred","DEFERRED","graphics",settings
        yield name+"-water","gbuffers_water","GBUFFERS_AND_SHADOW","sodium",settings
        yield name+"-resolve","composite1","COMPOSITE_AND_FINAL","graphics",settings
    if world_light:
        for label,options in (("debug",dict(DEBUG_VIEW=5)),("legacy",dict(SCENE_COLOR_MODE=0)),
                              ("no-map",dict(SHADOWS_ENABLED=False))):
            settings = dict(standard,**options)
            yield label+"-deferred","deferred","DEFERRED","graphics",settings
            yield label+"-final","final","COMPOSITE_AND_FINAL","graphics",settings
    for program in COMPUTE:
        yield program,program,"SETUP" if program=="setup" else "BEGIN","compute",ultra


def scene_aa_cases(tree):
    yield from scene_cases(tree, world_light=True)
    for label,settings in (("off",dict(SCENE_AA=0)),("balanced",dict(SCENE_AA=1)),
                           ("fine",dict(SCENE_AA=2)),("exposed",dict(EXPOSURE=1.5,SCENE_AA=2)),
                           ("clip",dict(TONE_MAPPING=0,SCENE_AA=1)),
                           ("legacy",dict(SCENE_COLOR_MODE=0,SCENE_AA=2))):
        yield "aa-"+label,"final","COMPOSITE_AND_FINAL","graphics",settings
    for i in range(1,10):
        yield "aa-debug-"+str(i),"final","COMPOSITE_AND_FINAL","graphics",dict(DEBUG_VIEW=i,SCENE_AA=2)
    for i in range(1,9):
        options = dict(WATER_DIAGNOSTIC=i, SCENE_AA=2, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
        yield "aa-water-"+str(i),"final","COMPOSITE_AND_FINAL","graphics",options


def compare_scene_aa(before,after):
    old,new = ({row["case"]:row for row in r["linked"]} for r in (before,after))
    require(len(old)==71 and old.keys()==new.keys(),"Incomplete scene AA comparison")
    enabled = {"scene-final","no-map-final","aa-balanced","aa-fine","aa-exposed","aa-clip"}
    for name in sorted(old):
        a,b = [item[name]["output_sha256"] for item in (old,new)]
        diff = {k for k in a if a[k]!=b[k]}
        require(a.keys()==b.keys() and diff==({"frag"} if name in enabled else set()),
                "Unexpected AA difference in "+name)
        require(not old[name].get("scene_aa") and new[name].get("scene_aa",False)==(name in enabled),
                "Wrong AA guard in "+name)
    def frag(label):
        return new[label]["output_sha256"]["frag"]
    require(frag("scene-final")==frag("aa-balanced") and len({frag("aa-"+k) for k in
            ("off","balanced","fine")})==3, "Scene AA mode or default mismatch")
    require(before["compute"]==after["compute"] and len(after["compute"]["readback_sha256"])==10,
            "Changed compute graph")
    return sorted(enabled)


def compare_world_light(before,after):
    old,new = ({r["case"]:r for r in run["linked"]} for run in (before,after))
    require(len(old)==48 and old.keys()==new.keys(),"Incomplete light coverage")
    changed = []
    for name in sorted(old):
        a,b = [item[name]["output_sha256"] for item in (old,new)]
        diff = {k for k in a if a[k]!=b[k]}
        affected = new[name]["entry"] in ("deferred","final")
        require(a.keys()==b.keys() and diff<=({"frag"} if affected else set()),
                "Unexpected weather or shadow difference in "+name)
        if affected:
            require(not old[name]["overcast"] and not old[name]["fade"],"Unexpected reference "+name)
            expect_rain = new[name]["entry"]=="deferred" and name not in ("legacy-deferred","debug-deferred")
            expect_fade = not name.startswith(("legacy-","no-map-"))
            require(new[name]["overcast"]==expect_rain and new[name]["fade"]==expect_fade,
                    f"Incorrect rain or edge guard in {name} {new[name]}")
            require(diff or not (expect_rain or expect_fade),"Missing lighting change in "+name)
        if diff:
            changed.append(name)
    require(before["compute"]==after["compute"] and len(after["compute"]["readback_sha256"])==10,
            "Changed compute graph")
    return changed


def compare_scene(before,after):
    old,new = ({r['case']:r for r in run['linked']} for run in (before,after))
    require(len(old)==42 and old.keys()==new.keys(),"Incomplete scene coverage")
    changed = []
    for name in sorted(old):
        a,b = [item[name]['output_sha256'] for item in (old,new)]
        diff = {k for k in a if a[k]!=b[k]}
        expected = new[name].get("end_biome",False) or (
            name=="scene-final" and new[name].get("fade",False))
        require(a.keys()==b.keys() and diff==({"frag"} if expected else set()),
                "Unexpected patch difference in "+name)
        if diff:
            changed.append(name)
    require({"scene-deferred","scene-gbuffers_skybasic","scene-gbuffers_weather",
             "scene-gbuffers_water","scene-gbuffers_clouds","high-resolve","ultra-resolve"}
            <=set(changed),"Missing world-specific fragment")
    require(before['compute']==after['compute'] and len(after['compute']['readback_sha256'])==10,
            "Changed compute graph")
    return changed


def link_batches(location, runner, pairs, workers):
    # A single large matrix can exceed the harness deadline on integrated
    # graphics. Give every batch a fresh GL context and the same timeout.
    def link(start):
        chunk = pairs[start:start+12]
        manifest = location/f"native-links-{start:03d}.txt"
        manifest.write_text("\n".join(chunk)+"\n", encoding="utf8")
        result = copy(runner).call("--compile-batch", manifest)
        require(result["compiled"] == result["case_count"] == len(chunk),
                f"Incomplete native Iris links from pair {start}")
        return result

    total = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(link, range(0, len(pairs), 12)):
            if runner.gl is None:
                runner.gl = result["gl"]
            require(result["gl"] == runner.gl, "Driver changed between batches")
            total += result["compiled"]
    require(total == len(pairs), "Incomplete native Iris matrix")
    return total


def validate_tree(location,tree,runner,cp,compiler,binary,footprint=False,workers=1,shore=False,current=False,foam_history=False):
    location.mkdir()
    items=[]
    matrix = shore_cases if shore else footprint_cases if footprint else cases
    if shore == "clock":
        matrix = clock_cases
    if current=="scene-aa":
        matrix = scene_aa_cases
    elif current in ("scene","world-light"):
        matrix = partial(scene_cases,world_light=current=="world-light")
    elif current in SPAN_CASES:
        matrix = partial(analytic_cases, candidate=location.name == "candidate")
    elif current in INLET_CASES:
        matrix = partial(inlet_cases, candidate=location.name == "candidate",
                         stepped=current != "inlet", bed_motion=current in STEPPED_PAIRS)
    elif current in WINDOW_CHECKS:
        matrix = partial(window_cases, include_water=current in HORIZON_CHECKS)
    elif current in ("filters", "pool", "clip"):
        matrix = optical_filter_cases
    elif current == "glow":
        matrix = glow_cases
    elif foam_history:
        matrix = foam_history_cases
    elif current in ("ssr", "cache", "level"):
        matrix = ssr_cases
    elif current:
        matrix = slope_cases if current == "slope" else current_cases
    for label,program,stage,kind,options in matrix(tree):
        folder=location/label
        folder.mkdir()
        for key,ext in ([("COMPUTE","csh")] if kind=="compute" else [("VERTEX","vsh"),("FRAGMENT","fsh")]):
            text=expanded(tree/"shaders"/(program+"."+ext),tree/"shaders")
            (folder/(key+".glsl")).write_text(configure(text,options),encoding="utf8")
        items.append((label,program,stage,kind))
    listing=location/"programs.tsv"
    listing.write_text("\n".join("\t".join(t) for t in items),encoding="utf8")
    checked(["java","-XX:-UsePerfData","-Djava.io.tmpdir="+str(location),"-Xmx2G","-cp",cp,"WaterPatcher",listing],location)
    linked=[]
    native_pairs=[]
    for label,program,stage,kind in items:
        folder=location/label
        # Classify this item, independent of the order in which it was expanded.
        compute = kind == "compute"
        extensions=["comp"] if compute else ["vert","frag"]
        outputs=[folder/("out."+ext) for ext in extensions]
        for out in outputs:
            header=out.read_text(encoding="utf8").splitlines()[:2]
            require("core" in header[0] and "glsl-transformer" in header[1],"Missing Iris transformation")
        checked([compiler,"-l",*outputs],folder)
        if not compute:
            native_pairs.append(" ".join(map(quote, (label,*outputs))))
        record = dict(case=label, entry=program, patch=kind,
                      output_sha256={out.suffix[1:]: sha256(out.read_bytes()).hexdigest() for out in outputs})
        if current == "scene-aa" and not compute:
            code = outputs[-1].read_text(encoding="utf8")
            record["scene_aa"] = "smoothSceneEdges(" in "".join(code.split())
        elif current in ("scene","world-light") and not compute:
            code = outputs[-1].read_text(encoding="utf8")
            record["end_biome"] = "auroraEndBiome" in code
            if program in ("deferred","final"):
                # Sky color also has a vec3 overcast. Check the scalar light
                # and shadow terms specifically after Iris preprocessing.
                flat = "".join(code.split())
                record["overcast"] = "floatovercast=" in flat
                record["fade"] = "floatedgeDistance=" in flat
            if program=="deferred":
                # The old snapshot helper also has a preHandDepth argument.
                # Only the foreground guard compares it with surfaceDepth.
                compact = "".join(code.split())
                require(("surfaceDepth<preHandDepth" in compact and "textureSize(depthtex2" in compact) ==
                        (current=="world-light" or location.name=="candidate"),"Missing foreground check in "+label)
        elif current in INLET_CASES and not compute:
            code = outputs[-1].read_text(encoding="utf8")
            if current in SPAN_CASES and (label in ANALYTIC_FRAGMENTS or label.startswith("span-")):
                centered = label in ANALYTIC_FRAGMENTS and (current != "analytic" or location.name == "candidate")
                require(code.count("waterFftCenteredFootprint") == (2 if centered else 0),
                        "Unexpected analytic pixel footprint: "+label)
                record["centered_analytic"] = centered
            if current in ("wind", "balance"):
                wind = label in WIND_RESOLVES and (current == "balance" or location.name == "candidate")
                require(code.count("waterSunRipples") == (2 if wind else 0),
                        "Unexpected directional ripples: "+label)
                record["sun_ripples"] = wind
                if current == "balance":
                    compensation = wind and location.name == "candidate"
                    require(("shoulderWeight" in code) == compensation,
                            "Unexpected solar glint compensation: "+label)
                    record["sun_compensation"] = compensation
            if label == "inlet-composite1":
                for symbol in ("waterFilteredRibbon","traceWaterRefractionPlanar","clearRow"):
                    require(symbol in code,"Missing inlet optical path: "+symbol)
            if current in STEPPED_CASES and program in ("composite", "composite1"):
                symbol = "minimumBedDepth" if program == "composite" else "traceWaterSteppedBed"
                expected = (current in STEPPED_PAIRS or location.name == "candidate") and label in STEPPED_FRAGMENTS
                require((symbol in code) == expected, "Unexpected stepped path: "+label)
                record["stepped_bed"] = symbol in code
        elif current in WINDOW_CHECKS and not compute:
            body = outputs[-1].read_text(encoding="utf8")
            candidate = location.name == "candidate"
            active = (current != "window" or candidate) and label in WINDOW_CHANGED
            expected = {WINDOW_STAGES[program][3]} if active else set()
            markers = {tag for *_, tag in WINDOW_STAGES.values() if tag in body}
            require(markers == expected, f"Unexpected sky window markers in {label}: {markers} vs {expected}")
            record["window_symbols"] = sorted(markers)
            if current != "window":
                origin = "waterReflectionOrigin" in body
                require(origin == ((current != "tir" or candidate) and label in TIR_RESOLVES),
                        "Unexpected underwater reflection origin: "+label)
                record["reflection_origin"] = origin
            if current in HORIZON_CHECKS:
                grazing = current != "horizon" or candidate
                expected = set()
                if grazing and label in HORIZON_CAPTURES:
                    expected = {"WATER_GRAZING_EXIT"}
                if grazing and label in TIR_RESOLVES:
                    expected = HORIZON_MARKERS
                markers = {tag for tag in HORIZON_MARKERS if tag in body}
                require(markers == expected, f"Unexpected grazing exit markers in {label}: {markers} vs {expected}")
                record["horizon_symbols"] = sorted(markers)
            if current in ("lake_horizon", "lake_extent", "focal_reach", "clear_tiles"):
                lake = "waterLakeExitHorizon" in body
                active = label in LAKE_HORIZON_RESOLVES
                require(lake == (active and (candidate or current != "lake_horizon")),
                        "Unexpected shadow-backed exit horizon: "+label)
                record["lake_exit_horizon"] = lake
                if current in ("lake_extent", "focal_reach", "clear_tiles"):
                    expected = LAKE_EXTENT_MARKERS if active and (candidate or current != "lake_extent") else set()
                    markers = {tag for tag in LAKE_EXTENT_MARKERS if tag in body}
                    require(markers == expected, f"Unexpected lake extent markers in {label}: {markers} vs {expected}")
                    record["lake_extent_symbols"] = sorted(markers)
                if current in ("focal_reach", "clear_tiles"):
                    symbols = {"waterInternalReach", "traceWaterSceneBudget"}
                    markers = {tag for tag in symbols if tag in body}
                    require(markers == (symbols if active and (candidate or current == "clear_tiles") else set()),
                            "Unexpected near-surface budget in "+label)
                    record["focal_reach_symbols"] = sorted(markers)
                if current == "clear_tiles":
                    resume = "clearRow" in body
                    require(resume == (active and candidate), "Unexpected empty-tile resume in "+label)
                    record["clear_tile_resume"] = resume
        elif current == "clip" and not compute:
            body = outputs[-1].read_text(encoding="utf8")
            underwater = label in ("ultra-resolve", "aurora-resolve")
            fade = location.name == "candidate" and underwater
            require(("waterSameCellExit" in body) == underwater
                    and ("exitWeight" in body) == fade
                    and ("waterTerraceWitness" in body) == (label in FILTER_RESOLVES),
                    "Unexpected near-plane weight: "+label)
            record.update(exit_weight=fade)
        elif current == "pool" and not compute:
            body = outputs[-1].read_text(encoding="utf8")
            new = location.name == "candidate"
            terrace = new and label in FILTER_RESOLVES
            receivers = new and label in ("aurora-resolve", "ultra-resolve")
            require(("waterTerraceWitness" in body) == terrace
                    and ("waterReceiverVisible" in body) == receivers
                    and ("waterSameCellExit" in body) == receivers,
                    "Unexpected pool interface path: "+label)
            record.update(terrace=terrace, receiver_guard=receivers)
        elif current == "filters" and not compute:
            body = outputs[-1].read_text(encoding="utf8")
            new = location.name == "candidate"
            filtered = new and label in FILTER_RESOLVES
            transmitted = new and label in FILTER_TRANSMISSION
            require(("zDiagonal" in body)==filtered and ("waterFilterRefraction" in body)==transmitted
                    and ("levelBed" in body)==(label in FILTER_RESOLVES),
                    "Unexpected reflected or refracted footprint: "+label)
            record.update(depth_stencil=filtered, subpixel_transmission=transmitted)
        elif current == "glow" and not compute:
            body = outputs[-1].read_text(encoding="utf8")
            active = location.name == "candidate" and label in GLOW_RESOLVES
            require(bool(re.search(r"\bfloat\s+stirred\s*=", body)) == active,
                    "Wrong transformed waterfall emission path: "+label)
            record["waterfall_glow"] = active
        elif current in ("ssr", "cache", "level") and not compute:
            code = outputs[-1].read_text(encoding="utf8")
            candidate = location.name == "candidate"
            improved = candidate or current in ("cache", "level")
            reach = improved and label in SSR_CAPTURE | SSR_RESOLVE
            fade = improved and label in SSR_RESOLVE
            if current == "level":
                level = candidate and label in SSR_RESOLVE | SSR_FILTER_ONLY
                require(("levelBed" in code) == level and ("haveSegmentEnd" in code) == reach,
                        "Unexpected shallow-bed correction or endpoint cache: "+label)
                record["level_bed"] = level
            if current == "cache":
                reuse = candidate and reach
                require(("haveSegmentEnd" in code) == reuse, "Wrong endpoint reuse: "+label)
                record["endpoint_reuse"] = reuse
            require(("travelCells" in code) == reach and ("sceneFacing" in code) == fade
                    and ("waterReflectionSample" in code) == (label in SSR_RESOLVE | SSR_FILTER_ONLY),
                    "Wrong SSR path after Iris patch: "+label)
            record.update(pixel_reach=reach, scene_edge_fade=fade)
        elif current and not compute and program == "gbuffers_water":
            code = outputs[-1].read_text(encoding="utf8")
            active = label in CURRENT_ACTIVE
            require((code.count("waterFlowGradient") >= 2) == active,
                    "Unexpected current selection: "+label)
            record["current_active"] = active
        if current == "slope" and not compute and program == "composite1":
            code = outputs[-1].read_text(encoding="utf8")
            active = label in SLOPE_HIGHLIGHTS
            candidate = location.name == "candidate"
            require((code.count("waterGlintBRDF") >= 2) == active
                    and ("edgeWidth" in code) == (candidate and active),
                    "Wrong highlight edge after Iris patch: "+label)
            record["view_edge_fade"] = candidate and active
        if footprint and location.name == "candidate" and not compute:
            fragment = outputs[-1].read_text(encoding="utf8")
            active = label in ("ultra-water", "ultra-resolve", "aurora-water", "aurora-resolve")
            calls = fragment.count("waterFftCenteredFootprint")
            require(calls >= 2 if active else calls == 0, "Wrong footprint path after Iris patch: "+label)
            record["centered_footprint"] = active
            if (tree/"shaders/lib/water_fft_filter.glsl").exists():
                use_swell = active or label == "ultra-shadow"
                hits = fragment.count("waterFftBandWeights")
                require(hits >= 2 if use_swell else hits == 0, "Wrong swell path after Iris patch: "+label)
                record["swell_filter"] = use_swell
        if shore and location.name == "candidate" and not compute:
            calls = outputs[-1].read_text(encoding="utf8").count("waterFoamBankDistance")
            bank_active = label in SHORE_RESOLVES or label in CLOCK_RESOLVES
            require(calls >= 2 if bank_active else calls == 0,
                    "Wrong bank search path after Iris patch: "+label)
            record["bank_search"] = calls >= 2
            hits = outputs[-1].read_text(encoding="utf8").count("waterBankFoamFraction")
            record["shore_breakup"] = hits >= 2
            if shore == "clock":
                spectral_history = label in ("ultra-resolve","shore-history")
                stored_time = "clockState" in outputs[-1].read_text(encoding="utf8")
                require(stored_time == spectral_history, "Wrong FFT reset path: "+label)
                record["fft_clock_recovery"] = stored_time
            if shore in ("breakup", "clock"):
                active = bank_active and label not in ("shore-frozen","clock-flat")
                require(hits >= 2 if active else hits == 0,
                        "Wrong bank breakup path after Iris patch: "+label)
        if label.startswith("impact-history-route-"):
            if foam_history:
                name = label.removeprefix("impact-history-route-").removesuffix("-"+program)
                foam,impact,ripples,temporal,speed = FOAM_HISTORY[name]
                seam = bool(location.name == "candidate" and foam and impact)
                moving = bool(temporal and speed and (ripples or seam))
            else:
                foam,temporal,speed,ripples = map(int,label.split("-")[3:7])
                moving = bool(temporal and speed and ripples)
            route = [int(value) for value in (folder/"iris-route.txt").read_text().split(",")]
            fragment = outputs[-1].read_text(encoding="utf8")
            if program == "composite1":
                target = ([0,13,14] if foam == 2 else [0]) + ([9] if moving else [])
                slot = re.search(r"layout\s*\(\s*location\s*=\s*(\d+)\s*\)\s*out\s+float\s+impactHistoryMask\b", fragment)
                require((int(slot[1]) if slot else None) == (len(target)-1 if moving else None),
                        "Incorrect transformed mask output slot: "+label)
                if foam_history:
                    # In combined mode the output slot does not change.
                    # Verify that both sources of motion survive transformation.
                    marks = len(re.findall(r"\bwaterHasMovingImpact\s*=\s*true\b", fragment))
                    require(marks == (ripples + int(seam) if moving else 0),
                            "Unexpected transformed impact mask assignments: "+label)
                    record["impact_mask_assignments"] = marks
            else:
                target = [0,12] if temporal else [0]
                samples_mask = bool(re.search(r"texelFetch\s*\(\s*(?:\w*_)?colortex9\b", fragment))
                require(samples_mask == moving, "Incorrect transformed temporal mask read: "+label)
            require(route==target,"Unexpected installed Iris attachment mapping: "+label)
            record["ripple_temporal_route"] = {"targets":route,"uses_mask":moving}
        elif label.startswith("impact-") and program != "final":
            # A successful linker alone does not prove the chosen guard includes
            # the waterfall path. Verify the transformed fragment entry too.
            source = outputs[-1].read_text(encoding="utf8")
            rejected = label.startswith(("impact-off-", "impact-foam-off-", "impact-diagnostic-1-",
                                         "impact-diagnostic-3-no-", "impact-no-indexed-blend-", "impact-ldr-"))
            marker = {"gbuffers_water": "heightInBlock", "composite1": "waterImpactCoverage",
                      "composite": "waterImpactOpticalOwner", "composite5": "waterImpactOpticalOwner"}[program]
            active = len(re.findall(r'\b'+marker+r'\b', source)) >= 2
            require(active != rejected, "Unexpected transformed impact path in "+label)
            record["impact_path"] = {"symbol": marker, "active": active}
        if label.startswith("ripple-") and program in ("composite1", "gbuffers_water"):
            source = outputs[-1].read_text(encoding="utf8")
            symbol = "heightInBlock" if program == "gbuffers_water" else "impactNormal"
            active = len(re.findall(r"\b"+symbol+r"\b", source)) >= 2
            rejected = label.startswith(("ripple-off-", "ripple-no-optics-", "ripple-no-style-",
                                         "ripple-ldr-", "ripple-no-blend-", "ripple-diag3-"))
            require(active != rejected, "Unexpected optical ripple path in "+label)
            record["ripple_path"] = {"symbol": symbol, "active": active}
        linked.append(record)
    count = link_batches(location, runner, native_pairs, workers)
    return dict(linked=linked, native_graphics_links=count, graphics_driver=runner.gl,
                compute=compute_comparison(location,binary,runner.environment))


def compare_impact_fronts(reference, candidate):
    """Check each transformed stage against the first published optical ripple release."""
    changed_fragments = {
        "aurora-resolve", "aurora-analytic-sky", "aurora-reflection-off", "aurora-ribbons-off",
        "aurora-filter-0", "aurora-filter-1", "ripple-isolated-resolve", "ripple-history-resolve",
        "ripple-no-flow-waves-resolve", "ripple-ssr", "ripple-analytic", "ripple-glint", "ripple-temporal",
    }
    old = {item["case"]: item["output_sha256"] for item in reference["linked"]}
    new = {item["case"]: item["output_sha256"] for item in candidate["linked"]}
    require(len(old) == len(reference["linked"]) == 100, "Expected 100 distinct published Iris programs")
    require(len(new) == len(candidate["linked"]) and old.keys() <= new.keys(),
            "Missing or duplicated candidate Iris programs")
    require(changed_fragments <= old.keys(), "Missing expected optical/temporal changes in the reference")
    for name, stages in old.items():
        require(stages.keys() == new[name].keys(), "Transformed shader stage set changed: " + name)
        changed = {stage for stage, digest in stages.items() if new[name][stage] != digest}
        expected = {"frag"} if name in changed_fragments else set()
        require(changed == expected, f"Unexpected Iris stage difference for {name}: {changed}, expected {expected}")
    routes = {item["case"] for item in candidate["linked"] if "ripple_temporal_route" in item}
    require(len(routes) == 20 and routes <= new.keys() - old.keys(), "Missing supplementary history routes")
    old_fields = reference["compute"]["readback_sha256"]
    new_fields = candidate["compute"]["readback_sha256"]
    require(old_fields == new_fields and len(new_fields) == 10, "Ocean FFT readbacks changed across releases")
    require(all(values["original"] == values["patched"] for values in new_fields.values()),
            "Installed Iris changed an ocean compute readback")
    return {
        "unchanged_shared_cases": sorted(old.keys() - changed_fragments),
        "changed_shared_cases": sorted(changed_fragments),
        "route_cases": sorted(routes),
    }


def main(runner_type=Runner, compute_driver=None):
    """Allow the same native graphics and compute tests to run in-process."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iris-jar",required=True,type=Path)
    parser.add_argument("--report",required=True,type=Path)
    parser.add_argument("--reference")
    parser.add_argument("--compiler",default=shutil.which("glslangValidator"))
    parser.add_argument("--cxx",default=shutil.which("g++"))
    parser.add_argument("--link-workers", type=int, choices=(1, 2, 3), default=1,
                        help="Maximum parallel native link batches (each uses a separate context)")
    focus = parser.add_mutually_exclusive_group()
    focus.add_argument("--waterfall-glow", dest="water_current", action="store_const", const="glow",
                       help="Inspect local and persistent impact lights and the bypass paths")
    focus.add_argument("--foam-history", action="store_true",
                       help="Compare animated foam and ripple history routes with the pre-foam-mask revision")
    focus.add_argument("--water-inlet", dest="water_current", action="store_const", const="inlet",
                       help="Compare the original planar Inlet controls to the same settings applied by hand")
    focus.add_argument("--scene-aa", dest="water_current", action="store_const", const="scene-aa",
                       help="Check final smoothing, every legacy debug mode and every water diagnostic")
    focus.add_argument("--world-light", dest="water_current", action="store_const", const="world-light",
                       help="Check rain light and shadow edges against the previous scene")
    focus.add_argument("--scene-coverage", dest="water_current", action="store_const", const="scene",
                       help="Patch every pack entry plus alternate foreground and atmosphere paths")
    focus.add_argument("--water-balance", dest="water_current", action="store_const", const="balance",
                       help="Compare solar glint compensation on detailed analytic and FFT water")
    focus.add_argument("--water-wind", dest="water_current", action="store_const", const="wind",
                       help="Check filtered solar ripples on both analytic and FFT water")
    focus.add_argument("--water-sunset", dest="water_current", action="store_const", const="sunset",
                       help="Check directional water glints across analytic and FFT paths")
    focus.add_argument("--water-analytic", dest="water_current", action="store_const", const="analytic",
                       help="Verify six-wave capture and glint sampling plus disabled controls")
    focus.add_argument("--water-creek", dest="water_current", action="store_const", const="creek",
                       help="Verify near-axis current captures and unchanged bypass paths")
    focus.add_argument("--water-reflection-edge", dest="water_current", action="store_const", const="reflection_edge",
                       help="Compare the reflected footprint with 3dbc280 using identical stepped Inlet presets")
    focus.add_argument("--water-bed-motion", dest="water_current", action="store_const", const="bed_motion",
                       help="Check stepped-bed resolve changes against 97eb49b with identical mode 4 presets")
    focus.add_argument("--water-stepped", dest="water_current", action="store_const", const="stepped",
                       help="Compare stepped and planar Inlet presets and preserve refraction modes 0 through 3")
    focus.add_argument("--water-clear-tiles", dest="water_current", action="store_const", const="clear_tiles",
                       help="Check reuse of the empty reflection prefix under the lake guard")
    focus.add_argument("--water-focal-reach", dest="water_current", action="store_const", const="focal_reach",
                       help="Check near-surface reflection reach with the lake guard enabled")
    focus.add_argument("--water-lake-extent", dest="water_current", action="store_const", const="lake_extent",
                       help="Check consecutive lake horizon cells while preserving the shadow-backed exit")
    focus.add_argument("--water-lake-horizon", dest="water_current", action="store_const", const="lake_horizon",
                       help="Check shadow-backed exit horizons while preserving grazing coverage")
    focus.add_argument("--water-horizon", dest="water_current", action="store_const", const="horizon",
                       help="Compare grazing exit capture and underwater reflection footprints")
    focus.add_argument("--water-tir", dest="water_current", action="store_const", const="tir",
                       help="Compare underwater reflection origins while preserving the sky window")
    focus.add_argument("--water-window", dest="water_current", action="store_const", const="window",
                       help="Check the submerged sky path from SKY_BASIC to resolve, with and without tiles")
    focus.add_argument("--water-clip", dest="water_current", action="store_const", const="clip",
                       help="Only enabled finite exits should change near the camera")
    focus.add_argument("--water-pool", dest="water_current", action="store_const", const="pool",
                       help="Check submerged terraces and finite exit receivers with the filter matrix")
    focus.add_argument("--water-filters", dest="water_current", action="store_const", const="filters",
                       help="Check the depth stencil and subpixel refraction with and without SSR")
    focus.add_argument("--level-bed", dest="water_current", action="store_const", const="level",
                       help="Check grazing-angle bed continuity across the reflection matrix")
    focus.add_argument("--water-cache", dest="water_current", action="store_const", const="cache",
                       help="Check shared traversal endpoints against the pixel-reach revision")
    focus.add_argument("--water-ssr", dest="water_current", action="store_const", const="ssr",
                       help="Check pixel reach, reconstruction and grazing coverage against the slope revision")
    focus.add_argument("--water-slope", dest="water_current", action="store_const", const="slope",
                       help="Check directional ripples and the glint edge against the diagonal revision")
    focus.add_argument("--water-current", action="store_true",
                       help="Check slope advection against the pre-diagonal revision")
    focus.add_argument("--shore-clock", dest="shore", action="store_const", const="clock",
                       help="Compare the foam time fix against the pre-clock revision")
    focus.add_argument("--shore-breakup", dest="shore", action="store_const", const="breakup",
                       help="Check foam breakup against the bank-distance commit")
    focus.add_argument("--shore", action="store_true",
                       help="Check bank search against the pre-shore commit")
    focus.add_argument("--fft-footprint", action="store_true",
                        help="Check FFT profiles against the pre-centering or pre-swell commit")
    parser.add_argument("--candidate", type=Path, default=ROOT,
                        help="Candidate pack root with shaders/ (defaults to this working tree)")
    parser.add_argument("--expected-digest", help="Require this normalized shader SHA-256 before running")
    args=parser.parse_args()
    if args.reference is None:
        args.reference = {
            "bed_motion": "97eb49ba2d7e06a5d28f178165c101df80ff13b7",
            "reflection_edge": "3dbc280f64181789884db92c2a9e4b7f03641fdd",
            "creek": "10bc486a965ea1b30073b0e31d03105e1d6e059a",
            "analytic": "2f9371cdcca96c2e3b9513bf77885f5a06d8eff3",
            "sunset": "1b500b16ed67b4d94fb1d6e9d809d4e30c226ef0",
            "wind": "d5bf78ee1653f9e04addf5d6d65f54f89b8fe6e8",
            "scene-aa": "390ac16246ed9569a96b555ba6e064a8fe93f8bf",
            "world-light": "89d87d1941701e0880a0b5be126cbf1b99837962",
            "scene": "2a261677b516ceffe97ad598e075ecbe7fe7dcd8",
            "balance": "158be0350304081fb9dc2882f276f080fc311d8f",
        }.get(args.water_current, "cab4f4b15637dbc6cbaab2c482c3098025f03e59")
    target=(ROOT/args.report).resolve()
    require(ROOT.resolve() in target.parents and not target.exists(),"Use a fresh project report")
    candidate = args.candidate.resolve(strict=True)
    if candidate != ROOT.resolve():
        # Keep the reference archive, build tools and report in the checkout.
        # The digest and the candidate program expansion must use the same pack.
        import validate_gpu
        validate_gpu.SHADERS = (candidate / "shaders").resolve(strict=True)
        require((validate_gpu.SHADERS / "composite1.fsh").is_file(), "Invalid candidate pack")
    before=shader_digest()
    require(args.expected_digest in (None, before), "Candidate shader digest differs from requested revision")
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix="aurora-iris-transform-") as tmp:
        work=Path(tmp)
        vanilla_sky = args.water_current in WINDOW_CHECKS or args.water_current in STEPPED_CASES
        scene_matrix = args.water_current in ("scene","world-light","scene-aa")
        cp,iris=prepare_java(work,args.iris_jar,water_window=vanilla_sky or scene_matrix,
                             scene=scene_matrix)
        baseline,tree=archived_tree(work,args.reference)
        runner=runner_type(work,args.cxx)
        binary=compute_driver
        if binary is None:
            binary=work/"ocean.exe"
            checked([args.cxx,"-std=c++17","-O2","-static",ROOT/"tools/gpu_fft_dynamics_harness.cpp",
                     "-lopengl32","-lgdi32","-luser32","-o",binary],work)
        else:
            require(callable(binary) and args.link_workers == 1, "In-process drivers use a single worker")
        info=dict(ok=True,shader_sha256=before,reference_commit=baseline,iris=iris,
                  reference=validate_tree(work/"previous",tree,runner,cp,args.compiler,binary,args.fft_footprint,args.link_workers,args.shore,args.water_current,args.foam_history),
                  candidate=validate_tree(work/"candidate",candidate,runner,cp,args.compiler,binary,args.fft_footprint,args.link_workers,args.shore,args.water_current,args.foam_history),
                  scope="Public Iris patchSodium, patchComposite and patchCompute on real pack sources after "
                        "option selection and Iris Jcpp preprocessing. Empty texture-rename overrides, Sodium "
                        "AlphaTest.ALWAYS. Only the Iris application host is replaced with real IrisLogging "
                        "and a default uninitialized IrisConfig (no config disk I/O). glslang link and native "
                        "driver link for each pair; two persistent compute frames compared before/after patching. "
                        "Game scheduling, buffer binding and world visuals require an actual Iris runtime.")
        info["harness"] = runner.build
    old = {row["case"]: row for row in info["reference"]["linked"]}
    new = {row["case"]: row for row in info["candidate"]["linked"]}
    require(len(old) == len(info["reference"]["linked"]) and len(new) == len(info["candidate"]["linked"]),
            "Duplicate Iris case labels")
    require(old.keys() <= new.keys(), "Missing candidate checks for previously supported programs")
    info["shared_cases"] = {name: {"patched_sources_identical": old[name]["output_sha256"] == new[name]["output_sha256"]}
                            for name in sorted(old)}
    info["candidate_only_cases"] = sorted(new.keys() - old.keys())
    if args.shore:
        info["changed_shore_fragments"] = compare_shore(info["reference"], info["candidate"], args.shore)
    if args.foam_history:
        info["changed_foam_history_fragments"] = compare_foam_history(info["reference"], info["candidate"])
    if args.water_current == "inlet":
        info["changed_inlet_fragments"] = compare_filters(info["reference"], info["candidate"], set(), count=56)
        info["scope"] += " Includes 16 planar Inlet cases compared to the same settings applied by hand."
    elif args.water_current == "scene-aa":
        info["changed_aa_fragments"] = compare_scene_aa(info["reference"],info["candidate"])
        info["scope"] += " Includes representative vanilla attributes, three AA modes and diagnostic bypasses."
    elif args.water_current == "world-light":
        info["changed_world_fragments"] = compare_world_light(info["reference"],info["candidate"])
        info["scope"] += (" Includes legacy, shadows off and debug 5. Vertex formats are representative."
                          " Actual in-game draw scheduling and VAO bindings are unobserved.")
    elif args.water_current == "scene":
        info["changed_scene_fragments"] = compare_scene(info["reference"],info["candidate"])
        info["scope"] += (" Includes patchVanilla with representative color, lit, entity and sky attribute"
                          " layouts. Tests linked stages, not actual Minecraft draw scheduling or VAO bindings.")
    elif args.water_current == "balance":
        info["changed_balance_resolves"] = compare_filters(
            info["reference"], info["candidate"], WIND_RESOLVES, count=76)
        info["scope"] += (" Both revisions contain filtered solar ripples. Only detailed glint"
                          " fragment shaders may change, including guarded zero strength."
                          " Capture, disabled paths and compute readbacks stay identical.")
    elif args.water_current == "wind":
        info["changed_wind_resolves"] = compare_filters(
            info["reference"], info["candidate"], WIND_RESOLVES, count=76)
        info["scope"] += (" Wind only changes detailed directional glints. Zero amplitude retains"
                          " its guard. Wave, detail and glint switches off preserve prior sources.")
    elif args.water_current == "sunset":
        info["changed_sunset_resolves"] = compare_filters(
            info["reference"], info["candidate"], SUNSET_RESOLVES, count=76)
        info["scope"] += (" Only solar glint resolves may change, including native FFT and its"
                          " fallback. Capture, disabled glints and compute fields stay identical.")
    elif args.water_current == "analytic":
        info["changed_analytic_fragments"] = compare_filters(
            info["reference"], info["candidate"], ANALYTIC_FRAGMENTS, count=76)
        info["scope"] += (" Includes analytic controls for waves, detail, zero strength, flow,"
                          " glint and diagnostic 5. Zero strength retains the guard in source."
                          " FFT programs and native wave readbacks must stay identical.")
    elif args.water_current == "creek":
        info["changed_creek_captures"] = compare_filters(
            info["reference"], info["candidate"], CREEK_CAPTURES, count=64)
        info["scope"] += (" Only eight captures with active flow can change. All resolves,"
                          " disabled flow paths and ten compute readbacks must match.")
    elif args.water_current == "reflection_edge":
        info["changed_reflection_edge_fragments"] = compare_filters(
            info["reference"], info["candidate"], REFLECTION_EDGE_FRAGMENTS, count=64)
        info["scope"] += (" Both trees use stepped Inlet. Only the 14 fragments containing the shared"
                          " reflection filter may change. The capture, tile pass, blend bypass,"
                          " other graphics programs and all ten FFT readbacks must match.")
    elif args.water_current == "bed_motion":
        info["changed_bed_motion_fragments"] = compare_filters(
            info["reference"], info["candidate"], {"inlet-composite1", "inlet-no-images-composite1"}, count=64)
        info["scope"] += (" Both trees use stepped Inlet. Only its two active resolves may change."
                          " The shared tile pass, modes 0 through 3 and blend bypass must match."
                          " SKY_BASIC uses patchVanilla on both layouts.")
    elif args.water_current == "stepped":
        info["changed_stepped_fragments"] = compare_filters(
            info["reference"], info["candidate"], STEPPED_FRAGMENTS, count=64)
        info["scope"] += (" Inlet uses planar mode in the reference and stepped mode in the candidate."
                          " Eight additional tile and resolve pairs retain modes 0 through 3."
                          " SKY_BASIC uses patchVanilla on both layouts.")
    elif args.water_current in WINDOW_CHECKS:
        info["scope"] += " Sky checks use patchVanilla on both SKY_BASIC vertex layouts."
        changed, count = WINDOW_CHECKS[args.water_current]
        info[f"changed_{args.water_current}_fragments"] = compare_filters(
            info["reference"], info["candidate"], changed, count=count)
        old_sky = set() if args.water_current == "window" else WINDOW_CHANGED
        for key, labels in (("reference", old_sky), ("candidate", WINDOW_CHANGED)):
            rows = info[key]["linked"]
            hits = {r["case"] for r in rows if r["patch"] != "compute" and r["window_symbols"]}
            require(hits == labels, "Sky evidence path changed")
            if args.water_current in HORIZON_CHECKS:
                captures = {r["case"] for r in rows if r["entry"] == "gbuffers_water" and r["patch"] == "sodium"}
                require(captures == HORIZON_CAPTURES | {"disabled-water", "coastal-water"},
                        "Missing grazing exit capture or bypass")
            layouts = {r["patch"] for r in rows if r["entry"] == "gbuffers_skybasic"}
            require(layouts == {"sky-basic", "sky-basic-color"}, "Missing SKY_BASIC layout")
    elif args.water_current == "clip":
        active = {"aurora-resolve", "ultra-resolve"}
        info["changed_exit_fragments"] = compare_filters(info["reference"],info["candidate"],active)
        for key,labels in (("reference",set()),("candidate",active)):
            hits = {r["case"] for r in info[key]["linked"] if r["patch"]!="compute" and r["exit_weight"]}
            require(hits == labels, "Near-plane selection changed")
    elif args.water_current in ("filters", "pool"):
        info["changed_filter_fragments"] = compare_filters(info["reference"], info["candidate"])
        if args.water_current == "pool":
            for version, labels in (("reference", set()), ("candidate", FILTER_RESOLVES)):
                rows = [row for row in info[version]["linked"] if row["patch"] != "compute"]
                active = {row["case"] for row in rows if row["terrace"]}
                underwater = {row["case"] for row in rows if row["receiver_guard"]}
                require(active == labels and underwater == labels & {"aurora-resolve", "ultra-resolve"},
                        "Pool evidence missing from transformed programs")
                info[version]["pool_paths"] = dict(terrace=sorted(active), underwater=sorted(underwater))
    elif args.water_current == "glow":
        info["changed_glow_fragments"] = compare_glow(info["reference"], info["candidate"])
    elif args.water_current in ("ssr", "cache", "level"):
        info["changed_ssr_fragments"] = compare_ssr(info["reference"], info["candidate"],
                                                    args.water_current == "cache", args.water_current == "level")
    elif args.water_current:
        info["changed_current_fragments"] = compare_current(info["reference"], info["candidate"], args.water_current=="slope")
    if args.fft_footprint:
        info["changed_fft_fragments"] = compare_footprint(info["reference"], info["candidate"])
    if "manual-ripple-off-aurora-water" in new and baseline.startswith("4274e4a"):
        for name in old:
            equivalent = "manual-ripple-off-"+name if name.startswith("aurora-") else name
            require(new[equivalent]["output_sha256"] == old[name]["output_sha256"],
                    "Changed legacy Iris transformation: "+name)
        info["legacy_equivalence"] = {name: ("manual-ripple-off-"+name if name.startswith("aurora-") else name)
                                      for name in sorted(old)}
    if baseline == "ebdd1e0f7811a5130e2ffb4404eddb11860bc5bf":
        info.update(compare_impact_fronts(info["reference"], info["candidate"]))
    require(shader_digest()==before,"Candidate shaders changed during checks")
    with target.open("x",encoding="utf8") as out:json.dump(info,out,indent=2,allow_nan=False)
    print(f"PASS {len(info['reference']['linked'])} reference / {len(info['candidate']['linked'])} candidate Iris programs")


if __name__ == "__main__":
    main()
