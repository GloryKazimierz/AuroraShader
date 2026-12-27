"""Exercise the installed Iris native cloud transformer, deferred carry, and optical composite."""
import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--shaders', type=Path, default=Path(__file__).resolve().parents[1] / 'shaders')
parser.add_argument('--iris-jar', type=Path, required=True)
parser.add_argument('--report', type=Path, required=True)
args = parser.parse_args()
import compile_glsl
import validate_iris_water_patch as iris
from validate_gpu import Runner, quote, require

out = args.report.resolve()
if out.exists():
    raise FileExistsError(out)
shaders = args.shaders.resolve()
compile_glsl.SHADERS = shaders
# Mirror the installed 1.10.5 CLOUDS and four SKY_* input layouts.
# ShaderAttributeInputs order: color, UV0, UV1, UV2, normal.
cloud_call = """(spec[3].equals("cloud") || spec[3].startsWith("sky-"))
                    ? TransformPatcher.patchVanilla(program,vertex,null,null,null,fragment,
                        spec[3].equals("cloud") ? net.irisshaders.iris.gl.blending.AlphaTests.ONE_TENTH_ALPHA :
                        spec[3].equals("sky-basic-color") ? net.irisshaders.iris.gl.blending.AlphaTests.NON_ZERO_ALPHA : AlphaTest.ALWAYS,
                        false,spec[3].equals("cloud"),true,
                        new net.irisshaders.iris.gl.state.ShaderAttributeInputs(
                            spec[3].equals("cloud") || spec[3].endsWith("-color"),
                            spec[3].startsWith("sky-textured"),false,false,false),
                        new Object2ObjectOpenHashMap<>())
                    : spec[3].equals("sodium")"""
iris.JAVA = iris.JAVA.replace('spec[3].equals("sodium")', cloud_call)
variants = [('off', 0, 12111, 11005), ('observed', 1, 12111, 11005),
            ('native', 2, 12111, 11005), ('unknown', 2, 12110, 11005),
            ('mismatch', 2, 12111, 11004), ('native-glint', 2, 12111, 11005),
            ('observed-glint', 1, 12111, 11005), ('disabled-glint', 0, 12111, 11005)]
base = dict(WATER_OPTICS=1, WATER_SCREEN_REFLECTIONS=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
with tempfile.TemporaryDirectory(dir=out.parent, prefix='iris-cloud-patch-') as temp:
    root = Path(temp)
    cp, installed = iris.prepare_java(root, args.iris_jar)
    jobs = []
    pairs = []
    for variant, level, mc, iris_version in variants:
        options = {**base, 'WATER_REFLECTED_CLOUDS': level,
                   'WATER_CELESTIAL_GLINT': int(variant.endswith('-glint'))}
        routes = [('gbuffers_clouds','GBUFFERS_AND_SHADOW','cloud'),
                  ('deferred','DEFERRED','graphics'),
                  ('composite1','COMPOSITE_AND_FINAL','graphics')]
        if not variant.endswith('-glint'):
            for layout in ('basic','textured'):
                for color in ('','-color'):
                    routes.append(('gbuffers_sky'+layout,'GBUFFERS_AND_SHADOW','sky-'+layout+color))
        for program, texture_stage, kind in routes:
            label = variant + '-' + (kind if kind.startswith('sky-') else program)
            folder = root / label
            folder.mkdir()
            for stage, ext in [('VERTEX','vsh'),('FRAGMENT','fsh')]:
                src = compile_glsl.configure(compile_glsl.expand(shaders / (program + '.' + ext)), options)
                version, rest = src.split('\n',1)
                src = f'{version}\n#define MC_VERSION {mc}\n#define IRIS_VERSION {iris_version}\n{rest}'
                (folder / (stage + '.glsl')).write_text(src, encoding='utf8')
            jobs.append((label,program,texture_stage,kind))
    listing = root/'jobs.tsv'
    listing.write_text('\n'.join('\t'.join(j) for j in jobs), encoding='utf8')
    iris.checked(['java','-XX:-UsePerfData','-Djava.io.tmpdir='+str(root),'-Xmx1G','-cp',cp,'WaterPatcher',listing],root)
    for label,program,stage,kind in jobs:
        folder = root/label
        vert, frag = folder/'out.vert', folder/'out.frag'
        source = vert.read_text(encoding='utf8')
        if kind == 'cloud':
            require(all(s in source for s in ('iris_cloudsMain','CloudFaces','iris_cloudPos')), 'Native cloud fetch missing')
            require(('cloudQuadUV' in source) == label.startswith('native-'), 'Unexpected vertex coverage path')
            require(('cloudActualView' in source) == label.startswith('native-'), 'Unexpected measured-plane capture')
        if program == 'deferred':
            require(('skyCode' in frag.read_text(encoding='utf8')) == label.startswith('native-'),
                    'Unexpected clear-sky marker path')
        if program == 'composite1':
            water = frag.read_text(encoding='utf8')
            require(('cloudNearbyPlane' in water) == label.startswith('native-'), 'Unexpected cloud height recovery')
            require(('cloudObservedCell' in water) == label.startswith('native-'), 'Unexpected cell intersection path')
            require(('applyWaterGlint' in water) == ('-glint-' in label), 'Unexpected glint path')
            if '-glint-' in label:
                require(('unusedRGB' in water) == (not label.startswith('disabled-')), 'Glint cloud visibility')
        iris.checked([shutil.which('glslangValidator'),'-l',vert,frag],folder)
        pairs.append(' '.join(map(quote, (label,vert,frag))))
    manifest = root/'driver.txt'
    manifest.write_text('\n'.join(pairs), encoding='utf8')
    runner = Runner(root,shutil.which('g++'))
    driver = runner.call('--compile-batch', manifest)
    require(driver['compiled'] == len(jobs), 'Missing driver link')
    digest = hashlib.sha256()
    for p in sorted(path for path in shaders.rglob('*') if path.is_file()):
        digest.update(p.relative_to(shaders).as_posix().encode()+b'\0')
        digest.update(p.read_bytes().replace(b'\r\n',b'\n')+b'\0')
    out.write_text(json.dumps(dict(ok=True, iris=installed, gl=runner.gl, shader_sha256=digest.hexdigest(),
                                  programs=[x[0] for x in jobs], driver=driver),indent=2)+'\n')
    print('PASS',driver['compiled'],'Iris transformed programs, native GL links')
