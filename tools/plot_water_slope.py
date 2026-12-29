"""Compare the worst tracking direction at each heading and the sun glint edge."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def diagram(angles,glint):
    if not (angles['ok'] and glint['ok'] and glint['uniform_bed'] and
            angles['shader_sha256']==glint['shader_sha256'] and
            angles['baseline_sha256']==glint['before']['shader_sha256']):
        raise ValueError('Supply matching slope and glint reports')
    root = ET.Element('svg',xmlns='http://www.w3.org/2000/svg',viewBox='0 0 1120 400',
                      width='1120',height='400',role='img')
    ET.SubElement(root,'title').text = 'Downstream motion and sun highlight at the tangent'
    ET.SubElement(root,'rect',width='1120',height='400',rx='18',fill='#091925')
    ink,muted,grid = '#f1f8fc','#a3bfcd','#284154'

    def label(x,y,s,c=ink,size=15,anchor='start'):
        ET.SubElement(root,'text',x=str(x),y=str(y),fill=c,
                      style=f'font:{size}px Segoe UI,Arial,sans-serif',**{'text-anchor':anchor}).text=s

    def draw(points,c,weight):
        ET.SubElement(root,'polyline',points=' '.join(f'{x:.3f},{y:.3f}' for x,y in points),
                      stroke=c,fill='none',**{'stroke-width':str(weight),'stroke-linejoin':'round'})

    def axis(x,ys,xs):
        for pos,value in ys:
            y = 310-180*pos
            draw([(x,y),(x+440,y)],grid,1)
            label(x-12,y+5,value,muted,14,'end')
        for pos,value in xs:
            start = x+440*pos
            label(start,333,value,muted,14,'middle')

    label(42,38,'A U R O R A    /    W A T E R   L A B',muted,15)
    label(42,81,'Does the ripple follow the current?',ink,23)
    label(591,81,'How abruptly does sunlight appear?',ink,23)
    label(42,107,'Lowest similarity in four half-second tracks per direction',muted)
    label(591,107,'Largest RGB channel change from the glint after tone mapping',muted)
    axis(80,[(i/5,str(round(-.25+i*.25,2))) for i in range(6)],
         [(i/4,str(i*90)) for i in range(5)])
    axis(629,[(i/5,f'{i/10:.1f}') for i in range(6)],
         [((i+.6)/6.6,f'{i/1000:.3f}') for i in (0,2,4,6)])
    tangent = 629+440*.6/6.6
    draw([(tangent,130),(tangent,310)],muted,1)
    for name,x,color in (('before',850,'#ffb174'),('after',980,'#63ecce')):
        draw([(x,33),(x+24,33)],color,3)
        label(x+33,38,name.title(),color)
        data = angles[name]
        rows = [dict(zip(data['fields'],r,strict=True)) for r in data['observations']]
        headings = {}
        for row in rows:
            headings.setdefault(row['angle'],[]).append(row['down'])
        if sorted(headings)!=list(range(0,360,5)) or any(len(v)!=4 for v in headings.values()):
            raise ValueError('Missing slope observation')
        # Repeat the first direction to close the compass at 360 degrees.
        points = [(80+440*a/360,310-180*(min(headings[a%360])+.25)/1.25)
                  for a in range(0,361,5)]
        draw(points,color,2.3)
        samples = next(r['display_edge_curve'] for r in glint[name]['sweeps']
                       if r['pitch_deg']==2.3 and not r['fft'])
        draw([(629+440*(q+.0006)/.0066,310-180*v/.5) for q,v in samples],color,2.5)
    label(300,373,'Heading in degrees, X toward Z',muted,16,'middle')
    label(849,373,'Normal Z near the view tangent, camera 2.3° down',muted,16,'middle')
    ET.indent(root)
    return ET.tostring(root,encoding='unicode')+'\n'


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('angles',type=Path)
    parser.add_argument('glint',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    svg = diagram(*(json.loads(p.read_text('utf8')) for p in (args.angles,args.glint)))
    with args.output.open('x',encoding='utf8',newline='\n') as f:
        f.write(svg)
