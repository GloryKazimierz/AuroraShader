"""Check installed Iris/Sodium transforms, MRT mappings and shadow formats for the lake guard."""
import argparse,hashlib,json,shutil,sys,tempfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--tools',type=Path,default=Path(__file__).resolve().parent)
p.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders');p.add_argument('--iris-jar',type=Path,required=True)
p.add_argument('--report',type=Path,required=True);a=p.parse_args();out=a.report.resolve()
if out.exists():raise FileExistsError(out)
sys.path.insert(0,str(a.tools.resolve()))
import validate_iris_water_patch as ir,compile_glsl as cg,validate_gpu as gpu
from validate_gpu import Runner,quote,require
cg.SHADERS=gpu.SHADERS=a.shaders.resolve()
insert="""var listing = new java.util.ArrayList<String>();
                for (var d : net.irisshaders.iris.shaderpack.parsing.ConstDirectiveParser.findDirectives(fragment)) {
                    if (d.getKey().startsWith("shadowcolor"))
                        listing.add(d.getKey()+"="+d.getValue());
                }
                CommentDirectiveParser.findDirective(fragment, CommentDirective.Type.RENDERTARGETS)
                    .ifPresent(d -> listing.add("RENDERTARGETS="+d.getDirective().strip()));
                if (program.equals("shadow")) {
                    var settings = new net.irisshaders.iris.shaderpack.properties.PackShadowDirectives(
                        net.irisshaders.iris.shaderpack.properties.ShaderProperties.empty());
                    var holder = new net.irisshaders.iris.shaderpack.parsing.DispatchingDirectiveHolder();
                    settings.acceptDirectives(holder);
                    for (String shader : List.of(vertex, fragment)) {
                        for (var d : net.irisshaders.iris.shaderpack.parsing.ConstDirectiveParser.findDirectives(shader))
                            try { holder.processDirective(d); } catch (RuntimeException exc) {
                                throw new IllegalArgumentException(d.getKey()+"="+d.getValue(),exc);
                            }
                    }
                    for (var entry : settings.getColorSamplingSettings().int2ObjectEntrySet()) {
                        var sampling = entry.getValue();
                        listing.add("effective[" + entry.getIntKey() + "]=" + sampling.getFormat().name()
                           + ",mipmap=" + sampling.getMipmap() + ",nearest=" + sampling.getNearest()
                           + ",clear=" + sampling.getClear() + ",clearRGBA="
                           + sampling.getClearColor().x + "," + sampling.getClearColor().y + ","
                           + sampling.getClearColor().z + "," + sampling.getClearColor().w);
                    }
                    listing.add("depthCompare=" + settings.getDepthSamplingSettings().get(0).getHardwareFiltering()
                                + "," + settings.getDepthSamplingSettings().get(1).getHardwareFiltering());
                }
                Files.write(directory.resolve("directives.txt"), listing);
                """
ir.JAVA=ir.JAVA.replace('var outputs = spec[3]',insert+'var outputs = spec[3]')
base=dict(WATER_LAKE_GUARD=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_SCREEN_REFLECTIONS=1,WATER_OPTICS=1)
with tempfile.TemporaryDirectory(dir=out.parent,prefix='lake-iris-') as t:
 t=Path(t);cp,iris=ir.prepare_java(t,a.iris_jar)
 cases=[('lake',{}),('both',dict(WATER_CAUSTICS=1)),('off',dict(WATER_LAKE_GUARD=0)),('no-shadow',dict(SHADOWS_ENABLED=False)),('no-SSR',dict(WATER_SCREEN_REFLECTIONS=0))]
 from validate_settings_profiles import load_profiles
 profiles=load_profiles(a.shaders.resolve().parent)
 for name in ('BALANCED','WATER_HIGH','WATER_ULTRA','WATER_AURORA'):
  cases.append((name,dict(profiles[name],IRIS_FEATURE_COMPUTE_SHADERS=True,IRIS_FEATURE_CUSTOM_IMAGES=True)))
 rows=[];links=[]
 for label,over in cases:
  for name in ('shadow','gbuffers_water','composite1'):
   l=label+'-'+name;folder=t/l;folder.mkdir();opt=dict(base,**over)
   for stage,ext in [('VERTEX','vsh'),('FRAGMENT','fsh')]:
    text=cg.configure(cg.expand(cg.SHADERS/(name+'.'+ext)),opt)
    (folder/(stage+'.glsl')).write_text(text,encoding='utf8')
   rows.append((l,name,'COMPOSITE_AND_FINAL' if name=='composite1' else 'GBUFFERS_AND_SHADOW','composite' if name=='composite1' else 'sodium'))
 listing=t/'jobs.tsv';listing.write_text('\n'.join('\t'.join(v) for v in rows),encoding='utf8')
 ir.checked(['java','-XX:-UsePerfData','-Djava.io.tmpdir='+str(t),'-Xmx1G','-cp',cp,'WaterPatcher',listing],t)
 results=[]
 for l,name,stage,kind in rows:
  directory=t/l;fs=directory/'out.frag';vs=directory/'out.vert'
  require('core' in fs.read_text(encoding='utf8').splitlines()[0],'Iris did not transform to core')
  ir.checked([shutil.which('glslangValidator'),'-l',vs,fs],directory)
  directives=(directory/'directives.txt').read_text().splitlines()
  if name=='shadow' and l in ('lake-shadow','both-shadow','WATER_AURORA-shadow','WATER_ULTRA-shadow'):
   expected=['shadowcolor0Format=R32F','RENDERTARGETS=0'] if l in ('lake-shadow','WATER_AURORA-shadow') else ['shadowcolor0Format=RGBA16','shadowcolor1Format=R32F','RENDERTARGETS=0,1']
   require(all(v in directives for v in expected),'Wrong installed Iris shadow route '+str(directives))
   formats=['R32F'] if l in ('lake-shadow','WATER_AURORA-shadow') else ['RGBA16','R32F']
   for slot,fmt in enumerate(formats):
    prefix='effective['+str(slot)+']='+fmt+',mipmap=false,'
    settings,=[v for v in directives if v.startswith(prefix)]
    require(',clear=true,clearRGBA=0.0,0.0,0.0,0.0' in settings,'Missing effective zero clear')
   require('depthCompare=false,false' in directives,'Unexpected shadow compare sampler')
  paths=[vs,fs]
  results.append(dict(name=l,iris_directives=directives,stages=[hashlib.sha256(v.read_bytes()).hexdigest() for v in paths]))
  links.append(' '.join(map(quote,[l,*paths])))
 r=Runner(t,(shutil.which('g++') or r'C:\msys64\ucrt64\bin\g++.exe'));m=t/'drivers.txt';m.write_text('\n'.join(links),encoding='utf8')
 native=r.call('--compile-batch',m);require(native['compiled']==len(links),'Missing driver links')
 with out.open('x',encoding='utf8') as f:json.dump(dict(ok=True,shader_sha256=gpu.shader_digest(),iris=iris,gl=r.gl,driver_links=native['compiled'],programs=results),f,indent=2)
 print(out,native['compiled'])
