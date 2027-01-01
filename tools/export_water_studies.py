"""Bundle the bilingual GPU comparisons into a portable offline HTML file."""
import argparse
import base64
from html import escape
import json
from pathlib import Path
import re


DOCS = Path(__file__).resolve().parents[1]/'docs'
EDGE = ('reflection-edge-before', 'reflection-edge-after', 'water-bed-motion-cove',
        'water-reflection-edge-cove', 'water-reflection-edge-muted')
CREEK = ('creek-flat', *(f'creek-{build}-{time}' for build in ('baseline','candidate')
                         for time in (495,500,505)))
GLINT = tuple('water-'+part for key in ('baseline','candidate')
              for part in ('sunset-'+key,'glint-'+key+'-0','glint-'+key+'-1'))
SOLAR = ('water-sunset-candidate', *(f'solar-{version}-{angle}'
         for version in ('baseline','candidate') for angle in (3,5,8,15,25)
         if (version,angle)!=('baseline',5)))


VALLEY = tuple(f'valley-{frame}-{mode}' for frame in (0,4) for mode in ('0','1','2','ref'))
WORLDS = tuple(f'fog-{world}-{version}' for world in ('islands', 'vault')
               for version in ('baseline', 'candidate'))
BALANCE = ('balance-baseline-35','balance-candidate-35','solar-sweep-baseline','solar-sweep-candidate')
WIND = (*(f'{tag}-candidate-{angle}' for tag in ('solar','wind') for angle in (15,25)),
        *(f'solar-motion-{tag}-{angle}' for tag in ('baseline','candidate') for angle in (15,25,35,55,75)),
        'phase-baseline-35-17','phase-candidate-35-17')


def embed(viewer, names):
    html = (DOCS/(viewer+'.html')).read_text('utf8')
    images = {}
    for stem in names:
        path = 'images/'+stem+'.png'
        images[path] = 'data:image/png;base64,'+base64.b64encode((DOCS/path).read_bytes()).decode()
    # All viewers set their initial sources on load. Keep the same controls
    # and replace only the local image lookup. Omit the repository-only link.
    html = re.sub(r'<a href="WATER_REFLECTION_EDGE.md".*?</a>', '', html)
    html, count = re.subn(r' src="images/[^"]+\.png"', '', html)
    html, dynamic = re.subn(r"const src\s*=\s*('images/[^\n]+?\.png')", r"const src = assets[\1]", html)
    expected = {'scene-aa':3, 'water-balance':4, 'water-wind':6, 'water-glint':3}.get(viewer,2)
    if count!=expected or dynamic!=1 or html.count('<script>')!=1 or 'href=' in html:
        raise ValueError('Viewer asset contract changed in '+viewer)
    script = '<script>const assets = '+json.dumps(images)+'</script><script>'
    return escape(html.replace('<script>',script), quote=True)


def bundle():
    shell = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AuroraShader · 光影对照 / Shader studies</title>
<style>
body{margin:0;background:#08131e;color:#edf8ff;display:grid;grid-template-rows:auto 1fr;height:100vh;height:100dvh}
nav{display:grid;justify-content:center;grid-template-columns:repeat(8,auto);gap:6px;padding:6px;border-bottom:1px solid #2a4759}
button{color:inherit;background:transparent;border:1px solid #355162;border-radius:8px;padding:7px 10px;
       font:600 13px system-ui,"Microsoft YaHei",sans-serif;cursor:pointer}
button[aria-pressed=true]{background:#8bf3d6;color:#08131e}
@media(max-width:1100px){nav{grid-template-columns:repeat(4,1fr);gap:4px}
button{padding:5px 1px;font-size:12px}}
@media(max-width:460px){nav{grid-template-columns:repeat(6,1fr)}
button{grid-column:span 2}button:nth-child(-n+2){grid-column:span 3}}
main{position:relative}
iframe{position:absolute;inset:0;border:none;width:100%;height:100%}
iframe[inert]{visibility:hidden}
</style>
<nav><button aria-pressed="true">抗锯齿 · Edges</button><button aria-pressed="false">维度 · Worlds</button><button aria-pressed="false">日光 · Sun</button><button aria-pressed="false">风纹 · Ripples</button><button aria-pressed="false">碎金 · Sunset</button><button aria-pressed="false">稳定性 · Stability</button><button aria-pressed="false">水流 · Currents</button><button aria-pressed="false">倒影 · Reflections</button></nav>
<main>
"""
    frames = []
    for name,images,inactive in [('scene-aa',VALLEY,''),('scene-coverage',WORLDS,' inert'),
                                 ('water-balance',BALANCE,' inert'),('water-wind',WIND,' inert'),('water-sunset',SOLAR,' inert'),
                                 ('water-glint',GLINT,' inert'),
                                 ('creek-view',CREEK,' inert'),
                                 ('water-reflection-edge',EDGE,' inert')]:
        frames.append(f'<iframe title="{name}" sandbox="allow-scripts"{inactive} srcdoc="{embed(name,images)}"></iframe>')
    return shell+'\n'.join(frames)+"""
</main>
<script>
const tabs = [...document.querySelectorAll('button')]
const panes = [...document.querySelectorAll('iframe')]
tabs.forEach((tab,i)=>tab.onclick=()=>{
  tabs.forEach((button,j)=>{
    button.setAttribute('aria-pressed',String(i===j))
    panes[j].inert=i!==j
  })
  panes[i].focus()
})
</script>
</html>
"""


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path,help='New .html file outside the shader directory')
    dest=parser.parse_args().output.resolve()
    if dest.suffix.lower()!='.html' or DOCS.parent/'shaders' in dest.parents:
        parser.error('Choose a new HTML file outside shaders')
    document = bundle()
    with dest.open('x',encoding='utf8',newline='\n') as f:
        f.write(document)
