"""Plot two actual OpenGL samples across a shallow camera turn."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def draw(report):
    pitches = report['pitches']
    if not report['ok'] or report['baseline_only'] or len(pitches)!=11:
        raise ValueError('Supply the paired 11-angle run')
    svg = ET.Element('svg',xmlns='http://www.w3.org/2000/svg',width='1040',height='444',
                     viewBox='0 0 1040 444',role='img')
    ET.SubElement(svg,'title').text = 'Light through water as the camera tilts by 0.90 degrees'
    ET.SubElement(svg,'desc').text = 'The nearest sample jumps between two texels. Filtered planar refraction changes continuously.'
    ink,muted,grid,old,new = '#eff7fd','#a5c0d3','#264354','#ffb776','#59e5cf'

    def text(x,y,value,color=ink,size=16,anchor='start'):
        node = ET.SubElement(svg,'text',x=str(x),y=str(y),fill=color,
                             **{'font-family':'Segoe UI,Arial,sans-serif','font-size':str(size),'text-anchor':anchor})
        node.text = value

    def stroke(pts,color=grid,width=1):
        ET.SubElement(svg,'polyline',points=' '.join(f'{x:.1f},{y:.2f}' for x,y in pts),
                      fill='none',stroke=color,**{'stroke-width':str(width),'stroke-linejoin':'round'})

    ET.SubElement(svg,'rect',width='1040',height='444',fill='#091925')
    text(32,34,'A U R O R A    /    W A T E R    L A B',new,14)
    text(32,75,'When a ray crosses a pixel boundary',ink,27)
    text(32,103,'Linear red channel     /     2 m pool     /     Planar refraction     /     OpenGL',muted)
    for x,color,caption in ((740,old,'Nearest'),(866,new,'Filtered')):
        stroke([(x,67),(x+24,67)],color,3)
        text(x+32,73,caption,color,17)
    for left,probe,caption in ((74,'uniform_share','Uniform direct lighting'),
                               (576,'split_share','Sunlit and shaded texels')):
        text(left,149,caption,ink,19)
        for i in range(4):
            y = 362-60*i
            text(left-12,y+5,f'{i*.2:.1f}',muted,14,'end')
            stroke([(left,y),(left+412,y)])
        for i in (0,2,4,6,8,10):
            text(left+i*41.2,387,f'{pitches[i]:.2f}',muted,14,'middle')
        for version,color in (('baseline',old),('candidate',new)):
            row, = [r for r in report['cases'] if r['revision']==version
                    and r['mode']==1 and r['probe']==probe]
            values = row['red_channel']
            if len(values)!=11 or not all(0<=v<=.60 for v in values):
                raise ValueError('Incomplete or out-of-range series')
            points = [(left+41.2*i,362-300*v) for i,v in enumerate(values)]
            stroke(points,color,3)
            for x,y in points:
                ET.SubElement(svg,'circle',cx=f'{x:.1f}',cy=f'{y:.2f}',r='3.6',fill=color)
    text(520,425,'Camera pitch in degrees    /    0.09 degrees per sample',muted,16,'middle')
    ET.indent(svg)
    return ET.tostring(svg,encoding='unicode')+'\n'


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    chart = draw(json.loads(args.report.read_text('utf8')))
    with args.output.open('x',encoding='utf8',newline='\n') as out:
        out.write(chart)
