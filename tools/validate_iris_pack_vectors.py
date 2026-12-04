"""Run the installed Iris vector-directive consumers on configured production fragments and compute stages."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

here=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--tools',type=Path,default=here)
parser.add_argument('--shaders',type=Path,default=here.parent/'shaders')
parser.add_argument('--iris-jar',type=Path,required=True)
parser.add_argument('--report',type=Path,required=True)
args=parser.parse_args()
out=args.report.resolve()
if out.exists():raise FileExistsError(out)
sys.path.insert(0,str(args.tools.resolve()))
import compile_glsl as cg
import validate_gpu as gpu
import validate_iris_water_patch as ir
cg.SHADERS=gpu.SHADERS=args.shaders.resolve()

JAVA=r'''import java.nio.file.*;
import java.util.*;
import net.irisshaders.iris.shaderpack.preprocessor.JcppProcessor;
import net.irisshaders.iris.shaderpack.parsing.*;
import net.irisshaders.iris.shaderpack.properties.*;
import net.irisshaders.iris.shaderpack.programs.ComputeSource;
public class WaterPatcher {
 public static void main(String[] args) throws Exception {
  Path root=Path.of(args[0]);
  var attachments=new LinkedHashSet<Integer>();
  for(int i=0;i<16;i++) attachments.add(i);
  var props=ShaderProperties.empty();
  var lines=new ArrayList<String>();
  for(String key:Files.readAllLines(root.resolve("list.txt"))) {
   String text=JcppProcessor.glslPreprocessSource(Files.readString(root.resolve(key)),List.of());
   boolean compute=key.endsWith(".csh");
   var pack=new PackDirectives(attachments,props);
   var holder=new DispatchingDirectiveHolder();pack.acceptDirectivesFrom(holder);
   var program=compute?new ComputeSource(key,text,null,props):null;
   for(var d:ConstDirectiveParser.findDirectives(text)) {
    switch(d.getKey()) {
     case "workGroups":
      if(compute) try {
       ComputeDirectiveParser.setComputeWorkGroups(program,d);
       var v=program.getWorkGroups();
       if(v==null||v.x<1||v.y<1||v.z<1) throw new IllegalStateException("unusable absolute group count");
       lines.add(key+"\t"+d.getKey()+"\t"+d.getValue()+"\t"+v.x+","+v.y+","+v.z);
      } catch(RuntimeException err) {
       lines.add(key+"\t"+d.getKey()+"\t"+d.getValue()+"\tERROR "+err);
      } break;
     default:
      if(!compute) try {
       holder.processDirective(d);
       if(d.getKey().endsWith("ClearColor")) {
        var matcher=java.util.regex.Pattern.compile("(colortex|shadowcolor)([0-9]+)ClearColor").matcher(d.getKey());
        if(!matcher.matches()) continue;
        int index=Integer.parseInt(matcher.group(2));
        var value=matcher.group(1).equals("shadowcolor")?
         pack.getShadowDirectives().getColorSamplingSettings().get(index).getClearColor():
         pack.getRenderTargetDirectives().getRenderTargetSettings().get(index).getClearColor().orElseThrow();
        if(!Float.isFinite(value.x+value.y+value.z+value.w)) throw new IllegalStateException("nonfinite clear");
        lines.add(key+"\t"+d.getKey()+"\t"+d.getValue()+"\t"+value.x+","+value.y+","+value.z+","+value.w);
       }
      } catch(RuntimeException err) {
       lines.add(key+"\t"+d.getKey()+"\t"+d.getValue()+"\tERROR "+err);
      }
    }
   }
  }
  Files.write(root.resolve("dispatch.tsv"),lines);
 }
}
'''
caps=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_CUSTOM_IMAGES=True,IRIS_FEATURE_COMPUTE_SHADERS=True)
modes={'default':{},'capable':dict(caps),'lake':dict(caps,WATER_OPTICS=1,WATER_SCREEN_REFLECTIONS=1,WATER_LAKE_GUARD=1),
       'history_fft':dict(caps,WATER_OPTICS=1,WATER_SCREEN_REFLECTIONS=1,WATER_LAKE_GUARD=1,WATER_CAUSTICS=1,
                        WATER_FOAM=2,WATER_TEMPORAL=1,WATER_FFT=1),
       'debug':dict(caps,DEBUG_VIEW=7,WATER_OPTICS=0)}
ir.JAVA=JAVA
with tempfile.TemporaryDirectory(dir=out.parent,prefix='pack-dispatch-') as td:
 work=Path(td);cp,iris=ir.prepare_java(work,args.iris_jar);entries=[]
 for label,options in modes.items():
  for file in sorted(cg.SHADERS.iterdir()):
   if file.suffix not in ('.fsh','.csh'):continue
   text=cg.configure(cg.expand(file),options)
   entry=label+'--'+file.name
   (work/entry).write_text(text,encoding='utf8');entries.append(entry)
 (work/'list.txt').write_text('\n'.join(entries),encoding='utf8')
 ir.checked(['java','-XX:-UsePerfData','-Djava.io.tmpdir='+str(work),'-Xmx1G','-cp',cp,'WaterPatcher',work],work)
 rows=[]
 for row in (work/'dispatch.tsv').read_text(encoding='utf8').splitlines():
  stage,key,literal,actual=row.split('\t')
  rows.append(dict(program=stage,directive=key,literal=literal,actual=actual))
 errors=[r for r in rows if r['actual'].startswith('ERROR')]
 expected={'workGroups'}|{'colortex'+str(i)+'ClearColor' for i in (1,2,5,6,7,8,9,12,13,14)}|{'shadowcolor0ClearColor','shadowcolor1ClearColor'}
 observed={r['directive'] for r in rows}
 if not expected<=observed:raise RuntimeError('Missing active pack vectors '+str(sorted(expected-observed)))
 # Check both the explicitly requested literal and the actual parsed vector.
 for r in rows:
  if r['actual'].startswith('ERROR'):continue
  vals=r['literal'].split('(',1)[1].rsplit(')',1)[0].split(',')
  want=[float(v.strip().rstrip('fF')) for v in vals]
  actual=[float(v) for v in r['actual'].split(',')]
  if len(want)==1:want*=len(actual)
  if actual!=want:raise RuntimeError('Parsed vector mismatch '+str(r))
 with out.open('x',encoding='utf8') as f:
  json.dump(dict(ok=not errors,iris=iris,shader_sha256=gpu.shader_digest(),programs=len(entries),profiles=list(modes),observations=rows,errors=errors),f,indent=2)
 print(out,'programs',len(entries),'checked',len(rows),'errors',len(errors))
 if errors:
  for item in sorted({(r['directive'],r['literal'],r['actual']) for r in errors}):print(*item)
  sys.exit(1)
