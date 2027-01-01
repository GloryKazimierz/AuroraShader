"""Verify installed Iris preprocessing and draw-buffer parsing without starting a game."""
import argparse
import json
import re
from itertools import product
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from compile_glsl import ROOT, SHADERS, configure, expand
from validate import FEATURE, WRITERS

JAVA = r'''import java.io.*;
import java.nio.file.*;
import java.util.*;
import net.irisshaders.iris.helpers.StringPair;
import net.irisshaders.iris.shaderpack.preprocessor.*;
import net.irisshaders.iris.shaderpack.parsing.*;
class WaterDirectives {
    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        String properties = Files.readString(Path.of(args[1]));
        // The same parser exercises the original graph and the same-frame swell extension.
        String begin2 = JcppProcessor.glslPreprocessSource(Files.readString(root.resolve("begin2.csh")),List.of());
        boolean swell = java.util.regex.Pattern.compile("\\bimage2D\\s+waterFftOutput\\b").matcher(begin2).find();
        var dispatch = Map.of("setup.csh","ivec3(16,8,1)", "begin.csh","ivec3(2,64,1)",
                              "begin1.csh","ivec3(2,64,1)", "begin2.csh",swell?"ivec3(67,1,1)":"ivec3(2,1,1)");
        int programs = 0, settings = 0;
        for (String line : Files.readAllLines(root.resolve("cases.tsv"))) {
            String[] c = line.split("\t");
            if (c[0].equals("biome_weights")) {
                var props=new Properties();
                props.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties,List.of(
                    new StringPair("WATER_BODY",c[1]),new StringPair("WATER_OPTICS",c[2])))));
                String end=props.getProperty("uniform.bool.auroraEndBiome");
                if(!"in(biome_category, CAT_THE_END)".equals(end))
                    throw new AssertionError("End biome uniform must be independent of water profiles");
                kroppeb.stareval.parser.Parser.parse(end,net.irisshaders.iris.parsing.IrisOptions.options);
                var names=List.of("variable.bool.auroraIcyWater","variable.bool.auroraTanninWater",
                    "variable.bool.auroraOpenSea","variable.float.auroraGlacialWeight","variable.float.auroraTanninWeight",
                    "variable.float.auroraSeaWeight","uniform.vec3.auroraWaterBiomeWeights");
                for(var name:names) {
                    var value=props.getProperty(name);
                    if((value!=null)!=(c[1].equals("4") && c[2].equals("1")))
                        throw new AssertionError("Biome property gate "+name);
                    if(value!=null)kroppeb.stareval.parser.Parser.parse(value,net.irisshaders.iris.parsing.IrisOptions.options);
                }
                settings++;
                continue;
            }
            if (c[0].equals("fft_settings")) {
                var env=new ArrayList<StringPair>();
                for (int i=2;i<c.length;i++) {
                    var pair=c[i].split("=",2);
                    env.add(new StringPair(pair[0],pair[1]));
                }
                var props=new Properties();
                props.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties,env)));
                boolean active=c[1].equals("1");
                for (String name:List.of("setup","begin","begin1","begin2")) {
                    if (!Boolean.toString(active).equals(props.getProperty("program."+name+".enabled","true")))
                        throw new AssertionError("Compute dispatch "+name+" "+line);
                }
                for (var image:Map.of("waterSpectrumSeed","rg rg32f","waterFftRows","rgba rgba32f","waterFftOutput","rgba rgba32f",
                                      "waterFftDisplacementRows","rg rg32f","waterFftDisplacement","rg rg32f",
                                      "waterFftPreviousDisplacement","rg rg32f","waterFftMomentAtlas","rgba rgba32f").entrySet()) {
                    boolean moments=image.getKey().equals("waterFftMomentAtlas");
                    var sampler=moments?"waterFftMomentSampler":image.getKey()+"Sampler";
                    String extent = moments ? (swell?"3 66":"2 66")
                                            : (swell && image.getKey().equals("waterFftOutput")?"192 64":"128 64");
                    var required=sampler+" "+image.getValue()+" float false false "+extent;
                    if (!Objects.equals(props.getProperty("image."+image.getKey()),active?required:null))
                        throw new AssertionError("Compute image declaration "+line+" "+image.getKey());
                }
                settings++;
                continue;
            }
            if (c[0].equals("fft_compute")) {
                var source=JcppProcessor.glslPreprocessSource(Files.readString(root.resolve(c[1])),List.of());
                var groups=ConstDirectiveParser.findDirectives(source).stream()
                    .filter(d->d.getKey().equals("workGroups")).map(d->d.getValue().replaceAll("\\s+","")).toList();
                if (!groups.equals(List.of(dispatch.get(c[1]))) || !source.contains("imageStore("))
                    throw new AssertionError("Iris FFT workGroups or output missing: "+c[1]+" "+groups);
                programs++;
                continue;
            }
            if (c[0].equals("caustic_dispatch")) {
                var env = new ArrayList<StringPair>();
                for (int i=2;i<c.length;i++) {
                    var p=c[i].split("=",2);
                    env.add(new StringPair(p[0],p[1]));
                }
                var cfg=new Properties();
                cfg.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties,env)));
                boolean on=c[1].equals("1");
                if (!Boolean.toString(on).equals(cfg.getProperty("shadowTranslucent"))
                    || !Objects.equals(cfg.getProperty("blend.shadow"), on?"off":null))
                    throw new AssertionError("Translucent shadow caster routing: "+line);
                settings++;
                continue;
            }
            if (c[0].equals("planar")) {
                var env=new ArrayList<StringPair>();
                for(int i=2;i<c.length;i++){String[] p=c[i].split("=",2);env.add(new StringPair(p[0],p[1]));}
                var loaded=new Properties();
                loaded.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties,env)));
                boolean active=c[1].equals("1");
                if(!loaded.getProperty("program.composite.enabled","true").equals(Boolean.toString(active))
                   || !Objects.equals(loaded.getProperty("size.buffer.colortex11"),active?"0.125 0.125":null))
                    throw new AssertionError("Planar proof dispatch: "+line);
                settings++;continue;
            }
            if (c[0].equals("contact")) {
                var env=new ArrayList<StringPair>();
                for (int i=2;i<c.length;i++) {
                    String[] pair=c[i].split("=",2);
                    env.add(new StringPair(pair[0],pair[1]));
                }
                var loaded=new Properties();
                loaded.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties,env)));
                boolean active=c[1].equals("1");
                if (!loaded.getProperty("program.prepare1.enabled","true").equals(Boolean.toString(active))
                    || !Objects.equals(loaded.getProperty("size.buffer.colortex15"),active ? "16 2" : null))
                    throw new AssertionError("Contact history dispatch: "+line);
                settings++;
                continue;
            }
            if (c[0].equals("shader")) {
                String source = JcppProcessor.glslPreprocessSource(Files.readString(root.resolve(c[1])), List.of());
                String route = CommentDirectiveParser.findDirective(source, CommentDirective.Type.RENDERTARGETS)
                    .map(CommentDirective::getDirective).orElse("-").strip();
                if (!route.equals(c[2])) throw new AssertionError(c[1] + " routes to " + route);
                var formats = new TreeMap<String,String>();
                for (var v : ConstDirectiveParser.findDirectives(source)) {
                    if (v.getKey().matches("(colortex(7|8|9|10|11|12|13|14|15)|shadowcolor0)Format")) formats.put(v.getKey(),v.getValue());
                }
                if (!String.join(",", formats.values()).equals(c[3].replace("-","")))
                    throw new AssertionError(c[1] + " formats " + formats);
                if (c.length>4 && source.contains(c.length>5 ? c[5] : "applyWaterRefractionTransport(") != c[4].equals("1"))
                    throw new AssertionError("Refraction mode expansion: "+c[1]);
                if (c[1].startsWith("temporal-")) {
                    var clear=ConstDirectiveParser.findDirectives(source).stream()
                        .filter(d->d.getKey().equals("colortex12Clear")).map(d->d.getValue()).toList();
                    if(!clear.equals(c[2].equals("0,12")?List.of("false"):List.of()))
                        throw new AssertionError("Temporal persistence "+c[1]);
                }
                if (c[1].startsWith("foam-")) {
                    var clear=new TreeMap<String,String>();
                    for(var v:ConstDirectiveParser.findDirectives(source)) {
                        if(v.getKey().matches("colortex1[34]Clear"))clear.put(v.getKey(),v.getValue());
                    }
                    if(!String.join(",",clear.values()).equals(c[2].contains("13")?"false,false":""))
                        throw new AssertionError("Foam persistence: "+c[1]+clear);
                }
                programs++;
                continue;
            }
            var env = new ArrayList<StringPair>();
            for (int i=4; i<c.length; i++) {
                String[] pair = c[i].split("=",2);
                env.add(new StringPair(pair[0],pair[1]));
            }
            var loaded = new Properties();
            loaded.load(new StringReader(PropertiesPreprocessor.preprocessSource(properties, env)));
            boolean active = c[1].equals("1");
            if (!loaded.getProperty("program.composite1.enabled","true").equals(Boolean.toString(active)))
                throw new AssertionError("Water pass enable: "+line);
            boolean bounds=c[3].equals("1");
            if (!loaded.getProperty("program.deferred1.enabled","true").equals(Boolean.toString(bounds))
                || !Objects.equals(loaded.getProperty("size.buffer.colortex10"),bounds ? "0.125 0.125" : null))
                throw new AssertionError("Reflection bound dispatch: "+line);
            int count=0;
            for (String key : loaded.stringPropertyNames()) {
                if (!key.endsWith(".colortex8")) continue;
                boolean opaque = Set.of("gbuffers_terrain","gbuffers_entities","gbuffers_block")
                                    .contains(key.split("\\.")[1]);
                if (!loaded.getProperty(key).equals(opaque ? "off" : "ONE ONE ONE ONE"))
                    throw new AssertionError(key);
                count++;
            }
            if (count != (active ? 16 : 0)
                || loaded.containsKey("blend.gbuffers_water.colortex7") != c[2].equals("1"))
                throw new AssertionError("Water ownership settings: "+line);
            settings++;
        }
        System.out.printf("PASS: installed Iris parsed %d fragment configurations and %d setting selections%n",
                          programs,settings);
    }
}
'''


def expression_dependency(iris_jar, explicit):
    if explicit is not None:
        if explicit.is_file():return explicit.resolve()
        raise ValueError('Missing --fastutil-jar file')
    version=re.search(r'mc(\d+(?:\.\d+)+)',iris_jar.name)
    game_dir=iris_jar.resolve().parent.parent
    if version:
        name=version.group(1)
        metadata=game_dir/'versions'/name/(name+'.json')
        if metadata.is_file():
            for lib in json.loads(metadata.read_text('utf-8')).get('libraries',[]):
                if lib.get('name','').startswith('it.unimi.dsi:fastutil:'):
                    libraries=(game_dir/'libraries').resolve()
                    jar=(libraries/lib['downloads']['artifact']['path']).resolve()
                    if libraries in jar.parents and jar.is_file():return jar
    raise ValueError('Pass --fastutil-jar using the fastutil library from your Minecraft version manifest')


def verify(work, iris_jar, slf4j_jar, fastutil_jar):
    java=work/'WaterDirectives.java'
    java.write_text(JAVA,encoding='utf-8')
    with ZipFile(iris_jar) as iris:
        jcpp, = [n for n in iris.namelist() if n.startswith('META-INF/jars/jcpp-') and n.endswith('.jar')]
        (work/'jcpp.jar').write_bytes(iris.read(jcpp))
    cp=os.pathsep.join(map(str,(work,iris_jar.resolve(),work/'jcpp.jar',slf4j_jar.resolve(),fastutil_jar)))
    lines=[]
    # Iris should keep both the definition and call out of every diagnostic.
    for mode in range(3):
        variants = [dict(DEBUG_VIEW=d) for d in range(10)]
        variants += [dict(SCENE_COLOR_MODE=0)]
        variants += [dict(WATER_DIAGNOSTIC=d,IRIS_FEATURE_PER_BUFFER_BLENDING=True) for d in range(1,9)]
        for index,opts in enumerate(variants):
            name = f'scene-aa-{mode}-{index}.fsh'
            (work/name).write_text(configure(expand(SHADERS/'final.fsh'),dict(opts,SCENE_AA=mode)),encoding='utf8')
            lines.append(['shader',name,'-','-',str(int(index==0 and mode>0)),'smoothSceneEdges('])
    for support,enabled,hdr,style,debug in product((0,1),(0,1),(0,1),(0,1),(0,7,8,9)):
        active=bool(support and enabled and hdr and style and not debug)
        macro=dict(WATER_OPTICS=enabled,SCENE_COLOR_MODE=hdr,WATER_STYLE=style,DEBUG_VIEW=debug)
        if support:
            macro[FEATURE]=1
        for tiles,ssr in product((0,1),repeat=2):
            options=dict(macro,WATER_TRACE_TILES=tiles,WATER_SCREEN_REFLECTIONS=ssr)
            lines.append(['settings',str(int(active)),str(int(bool(support and (active or debug)))),
                          str(int(bool(active and tiles and ssr))),*(f'{k}={v}' for k,v in options.items())])
    variants=({'WATER_OPTICS':1,FEATURE:True},{'WATER_OPTICS':0,FEATURE:True},
              {'WATER_OPTICS':1},{'WATER_OPTICS':1,FEATURE:True,'DEBUG_VIEW':8})
    for index,opts in enumerate(variants):
        for path in sorted(SHADERS.glob('*.fsh')):
            name=path.stem
            if not name.startswith('gbuffers_') and name not in ('deferred','deferred1','composite','composite1'):
                continue
            active=index==0
            target='0'
            formats='-'
            if name=='deferred':
                target='0,5,6,7,8,9' if active else '0,5,6'
                if active:
                    formats='RGBA32F,RGBA8,R16F'
            elif name=='deferred1' and active:
                target='10'
                formats='R32F'
            elif name in WRITERS:
                target='0,1,2,8' if active else '0,1,2'
            elif name=='gbuffers_water' and (active or index==3):
                target='0,7,8' if active else '0,7'
                if index==3:
                    formats='RGBA32F'
            elif name.startswith('gbuffers_') and active:
                target='0,8'
            filename=f'{index}-{path.name}'
            (work/filename).write_text(configure(expand(path),opts),encoding='utf-8')
            lines.append(['shader',filename,target,formats])
    for mode, support, optics, hdr, debug in product(range(5),(0,1),(0,1),(0,1),(0,8)):
        options={'WATER_REFRACTION':mode,FEATURE:bool(support),'WATER_OPTICS':optics,
                 'SCENE_COLOR_MODE':hdr,'DEBUG_VIEW':debug}
        filename=f'refract-{mode}-{support}-{optics}-{hdr}-{debug}.fsh'
        (work/filename).write_text(configure(expand(SHADERS/'composite1.fsh'),options),encoding='utf-8')
        active=support and optics and hdr and not debug and mode>0
        lines.append(['shader',filename,'0','-',str(int(bool(active)))])
    # Check the real Iris properties preprocessor AND the GLSL output.
    # The opaque trace accelerator is independent of the post-water tiles.
    for idx,(support,bed,eye,sky,rays,tiles,diagnostic) in enumerate(product((0,1),repeat=7)):
        options=dict(WATER_REFRACTION=bed,WATER_OPTICS=1,WATER_STYLE=1,SCENE_COLOR_MODE=1,
                     DEBUG_VIEW=0,WATER_UNDERWATER=eye,SKY_STYLE=sky,WATER_SCREEN_REFLECTIONS=rays,
                     WATER_TRACE_TILES=tiles,WATER_DIAGNOSTIC=diagnostic)
        if support:
            options[FEATURE]=1
        window=bool(support and eye and sky and rays and not diagnostic)
        active=bool(support and (bed or window))
        filename=f'window-{idx}.fsh'
        (work/filename).write_text(configure(expand(SHADERS/'composite.fsh'),options),encoding='utf-8')
        lines.append(['shader',filename,'11' if active else '0','RGBA32F' if active else '-',
                      str(int(window)),'waterSkyInterval'])
        lines.append(['planar',str(int(active)),*(f'{k}={v}' for k,v in options.items())])
    for mode,support,optics,hdr,style,debug in product(range(5),(0,1),(0,1),(0,1),(0,1),(0,8)):
        options={'WATER_REFRACTION':mode,'WATER_OPTICS':optics,'SCENE_COLOR_MODE':hdr,'WATER_STYLE':style,'DEBUG_VIEW':debug}
        if support:options[FEATURE]=1
        active=bool(mode and support and optics and hdr and style and not debug)
        filename=f'planar-{mode}-{support}-{optics}-{hdr}-{style}-{debug}.fsh'
        (work/filename).write_text(configure(expand(SHADERS/'composite.fsh'),options),encoding='utf-8')
        lines.append(['shader',filename,'11' if active else '0','RGBA32F' if active else '-'])
        lines.append(['planar',str(int(active)),*(f'{k}={v}' for k,v in options.items())])
    for enabled,support,optics,detail,hdr,style,debug in product((0,1),repeat=7):
        options={'WATER_INTERACTIONS':enabled,'WATER_OPTICS':optics,'WATER_SURFACE_DETAIL':detail,
                 'SCENE_COLOR_MODE':hdr,'WATER_STYLE':style,'DEBUG_VIEW':8*debug}
        if support:
            options[FEATURE]=1
        active=bool(enabled and support and optics and detail and hdr and style and not debug)
        lines.append(['contact',str(int(active)),*(f'{k}={v}' for k,v in options.items())])
    for mode,support,detail in product((0,1),repeat=3):
        opts={'WATER_INTERACTIONS':mode,'WATER_OPTICS':1,FEATURE:bool(support),'WATER_SURFACE_DETAIL':detail}
        filename=f'contacts-{mode}-{support}-{detail}.fsh'
        (work/filename).write_text(configure(expand(SHADERS/'prepare1.fsh'),opts),encoding='utf-8')
        active=bool(mode and support and detail)
        lines.append(['shader',filename,'15' if active else '0','RGBA32F' if active else '-'])
    for foam,glint,support,optics in product((0,1,2),(0,1),(0,1),(0,1)):
        opts={'WATER_OPTICS':optics,FEATURE:bool(support),'WATER_FOAM':foam,'WATER_CELESTIAL_GLINT':glint}
        filename=f'foam-{foam}-{glint}-{support}-{optics}.fsh'
        (work/filename).write_text(configure(expand(SHADERS/'composite1.fsh'),opts),encoding='utf-8')
        history=bool(foam==2 and support and optics)
        highlight=bool(glint and support and optics)
        lines.append(['shader',filename,'0,13,14' if history else '0','RGBA16F,RG32F' if history else '-',
                      str(int(highlight)),'applyWaterGlint('])
    for caustic,support,shadows,optics,hdr,style,debug in product((0,1),repeat=7):
        opts=dict(WATER_CAUSTICS=caustic,WATER_OPTICS=optics,SCENE_COLOR_MODE=hdr,WATER_STYLE=style,
                  DEBUG_VIEW=7*debug)
        if shadows:
            opts['SHADOWS_ENABLED']=1
        if support:
            opts[FEATURE]=1
        active=bool(caustic and support and shadows and optics and hdr and style and not debug)
        lines.append(['caustic_dispatch',str(int(active)),*(f'{k}={v}' for k,v in opts.items())])
    for caustic,support,shadows in product((0,1),repeat=3):
        opts=dict(WATER_CAUSTICS=caustic,WATER_OPTICS=1,SHADOWS_ENABLED=bool(shadows))
        opts[FEATURE]=bool(support)
        name=f'caustic-{caustic}-{support}-{shadows}.fsh'
        (work/name).write_text(configure(expand(SHADERS/'shadow.fsh'),opts),encoding='utf-8')
        on=bool(shadows and caustic and support)
        lines.append(['shader',name,'0' if on else '-','RGBA16' if on else '-',str(int(on)),'causticRecord ='])
    for enabled,support,optics in product((0,1),repeat=3):
        opts=dict(WATER_UNDERWATER=enabled,WATER_OPTICS=optics)
        opts[FEATURE]=bool(support)
        optical=bool(optics and support)
        on=optical and bool(enabled)
        for program,target,marker in [('composite1','0','resolveWaterUnderwater('),
                                      ('gbuffers_water','0,7,8' if optical else '0','captureWaterExitSurface(')]:
            name=f'exit-{program}-{enabled}-{support}-{optics}.fsh'
            (work/name).write_text(configure(expand(SHADERS/(program+'.fsh')),opts),encoding='utf-8')
            lines.append(['shader',name,target,'-',str(int(on)),marker])
    for compute,images,fft,detail,waves in product((0,1),repeat=5):
        opts=dict(WATER_FFT=fft,WATER_SURFACE_DETAIL=detail,WATER_WAVES=waves)
        if compute:
            opts['IRIS_FEATURE_COMPUTE_SHADERS']=1
        if images:
            opts['IRIS_FEATURE_CUSTOM_IMAGES']=1
        active=bool(compute and images and fft and detail and waves)
        lines.append(['fft_settings',str(int(active)),*(f'{k}={v}' for k,v in opts.items())])
        if active:
            for program in ('setup','begin','begin1','begin2'):
                name=program+'.csh'
                (work/name).write_text(configure(expand(SHADERS/name),opts),encoding='utf-8')
                lines.append(['fft_compute',name])
    for mode,support,optics,style,hdr,debug in product((0,1),repeat=6):
        opts=dict(WATER_TEMPORAL=mode,WATER_OPTICS=optics,WATER_STYLE=style,SCENE_COLOR_MODE=hdr,DEBUG_VIEW=debug*8)
        opts[FEATURE]=bool(support)
        active=bool(mode and support and optics and style and hdr and not debug)
        name='temporal-'+''.join(map(str,(mode,support,optics,style,hdr,debug)))+'.fsh'
        (work/name).write_text(configure(expand(SHADERS/'composite5.fsh'),opts),encoding='utf-8')
        lines.append(['shader',name,'0,12' if active else '0','RGBA32F' if active else '-',str(int(active)),'resolveWaterTemporal('])
    for body,optics in product(range(5),range(2)):
        lines.append(['biome_weights',str(body),str(optics)])
    # Diagnostic selection explicitly acquires auxiliary water data, independent
    # of normal optics/style controls; legacy views still win.
    for mode,support,hdr,debug in product((1,2,3,5),(0,1),(0,1),(0,1)):
        opts=dict(WATER_DIAGNOSTIC=mode,WATER_OPTICS=0,WATER_STYLE=0,SCENE_COLOR_MODE=hdr,
                  DEBUG_VIEW=7*debug,WATER_TRACE_TILES=0,WATER_SCREEN_REFLECTIONS=0,
                  WATER_REFRACTION=0,WATER_FOAM=0,WATER_TEMPORAL=1)
        if support:opts[FEATURE]=1
        active=bool(support and hdr and not debug)
        lines.append(['settings',str(int(active)),str(int(bool(support and (active or debug)))),
                      '0',*(f'{k}={v}' for k,v in opts.items())])
        entries=[('gbuffers_water','0,7,8' if active else ('0,7' if debug else '0'),
                  'RGBA32F' if debug else '-',active,'captureWaterOpticsSurface('),
                 ('deferred','0,5,6,7,8,9' if active else '0,5,6','RGBA32F,RGBA8,R16F' if active else '-',active,'waterOpticsDirectionalFraction('),
                 ('composite1','0','-',active,'waterDiagnosticColor('),
                 ('final','-','-',active,'ivec2 diagnosticSize'),
                 ('composite5','0','-',False,'resolveWaterTemporal(')]
        for program,target,formats,present,marker in entries:
            name='diagnostic-'+program+'-'+''.join(map(str,(mode,support,hdr,debug)))+'.fsh'
            (work/name).write_text(configure(expand(SHADERS/(program+'.fsh')),opts),encoding='utf-8')
            lines.append(['shader',name,target,formats,str(int(present)),marker])
    # Mode4 consumes existing resources only; legacy debug keeps precedence.
    for support,optics,style,caustics,debug in product((0,1),repeat=5):
        opts=dict(WATER_DIAGNOSTIC=4,WATER_OPTICS=optics,WATER_STYLE=style,WATER_CAUSTICS=caustics,
                  WATER_NEARCLIP=0,SCENE_COLOR_MODE=1,DEBUG_VIEW=7*debug,WATER_TRACE_TILES=0,
                  WATER_SCREEN_REFLECTIONS=0,WATER_REFRACTION=0,WATER_FOAM=0,WATER_TEMPORAL=1)
        if support:opts[FEATURE]=1
        active=bool(support and optics and style and not debug)
        evidence=bool(active and caustics)
        lines.append(['settings',str(int(active)),str(int(bool(support and (active or debug)))),
                      '0',*(f'{k}={v}' for k,v in opts.items())])
        name='diagnostic4-final-'+''.join(map(str,(support,optics,style,caustics,debug)))+'.fsh'
        (work/name).write_text(configure(expand(SHADERS/'final.fsh'),opts),encoding='utf-8')
        lines.append(['shader',name,'-','-',str(int(evidence)),'classifyWaterNearClip(eye,nearPoint'])
    for blending, hdr, caustics, legacy in product((0,1),repeat=4):
        options = dict(WATER_DIAGNOSTIC=6,WATER_OPTICS=1,WATER_STYLE=1,
                       SCENE_COLOR_MODE=hdr,WATER_CAUSTICS=caustics,DEBUG_VIEW=7*legacy)
        if blending:
            options[FEATURE] = 1
        name = f'caustic-atlas-{blending}{hdr}{caustics}{legacy}.fsh'
        present = blending and hdr and caustics and not legacy
        (work/name).write_text(configure(expand(SHADERS/'final.fsh'),options),encoding='utf-8')
        lines.append(['shader',name,'-','-',str(int(bool(present))),'decodeWaterCaustic(texelFetch'])
    for mode,fft,compute,images,legacy in product((7,8),(0,1),(0,1),(0,1),(0,1)):
        options = dict(WATER_DIAGNOSTIC=mode,WATER_FFT=fft,DEBUG_VIEW=7*legacy,
                       IRIS_FEATURE_CUSTOM_IMAGES=images,IRIS_FEATURE_COMPUTE_SHADERS=compute)
        name = f'spectral-atlas-{mode}{fft}{compute}{images}{legacy}.fsh'
        present = fft and compute and images and not legacy
        (work/name).write_text(configure(expand(SHADERS/'final.fsh'),options),encoding='utf-8')
        lines.append(['shader',name,'-','-',str(int(bool(present))),'vec4 field = texelFetch'])
    (work/'cases.tsv').write_text('\n'.join('\t'.join(row) for row in lines),encoding='utf-8')
    env=dict(os.environ,TEMP=str(work),TMP=str(work),TMPDIR=str(work))
    subprocess.run(['javac','-J-XX:-UsePerfData',f'-J-Djava.io.tmpdir={work}','-cp',cp,str(java)],
                   cwd=work,env=env,check=True)
    subprocess.run(['java','-XX:-UsePerfData',f'-Djava.io.tmpdir={work}','-cp',cp,'WaterDirectives',
                    str(work),str(SHADERS/'shaders.properties')],cwd=work,env=env,check=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iris-jar', type=Path, required=True)
    parser.add_argument('--slf4j-jar', type=Path, required=True)
    parser.add_argument('--fastutil-jar',type=Path,help='Optional explicit Minecraft fastutil library for the Iris expression parser')
    args=parser.parse_args()
    parent=ROOT.parent.resolve()
    with TemporaryDirectory(prefix='aurora-iris-',dir=parent) as directory:
        work=Path(directory).resolve()
        if work.parent!=parent or not work.name.startswith('aurora-iris-'):
            raise ValueError('Unexpected scratch directory')
        verify(work,args.iris_jar,args.slf4j_jar,expression_dependency(args.iris_jar,args.fastutil_jar))
