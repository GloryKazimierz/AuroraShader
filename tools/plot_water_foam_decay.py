"""Draw a static history diagram from validate_gpu_water_shore_decay.py results."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def plot(data):
    old, new = data['before'], data['fft']
    t = [v - data['time_s'][0] for v in data['time_s']]
    if not data['ok'] or old['strong'] != new['strong'] or len(t) != 14:
        raise ValueError('Expected a matched pair of 14-frame shoreline runs')
    svg = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', viewBox='0 0 960 334',
                     width='960', height='334', role='img')
    ET.SubElement(svg, 'title').text = 'Shore foam history and median remaining coverage'
    ET.SubElement(svg, 'rect', width='960', height='334', rx='16', fill='#0c1c2e')
    pale, faint, aqua, rose = '#eaf7ff', '#a6c4d5', '#4cdec8', '#ff977c'

    def label(x, y, text, color=pale, size=15, anchor='start'):
        ET.SubElement(svg, 'text', x=str(x), y=str(y), fill=color,
                      style=f'font:{size}px Segoe UI,Arial,sans-serif', **{'text-anchor':anchor}).text = text

    def line(points, color, width=1):
        ET.SubElement(svg, 'polyline', fill='none', stroke=color, points=' '.join(
            f'{x:.2f},{y:.2f}' for x,y in points), **{'stroke-width':str(width)})

    for x, title in [(82,'Samples retaining their original age'), (552,'Median coverage remaining')]:
        label(x,42,title,size=20)
        for f in (0.,.5,1.):
            y = 250 - f * 150
            line([(x,y),(x+354,y)],'#324960')
            label(x-10,y+5,f'{f:.0%}',faint,13,'end')
        for i in (0, 2, 6, 10, 13):
            label(x+354*t[i]/t[-1],275,f'{t[i]:.2f}',faint,13,'middle')
    for x, color, name in [(82,rose,'Before'), (210,aqua,'After'), (552,faint,'Target'), (681,aqua,'Measured')]:
        line([(x,71),(x+23,71)],color,3)
        label(x+31,76,name,color)
    for record, color in [(old,rose),(new,aqua)]:
        points = [(82+354*s/t[-1],250-150*n/record['strong'])
                  for s,n in zip(t,record['tracked_by_age'],strict=True)]
        line(points,color,2)
        for x,y in points:
            ET.SubElement(svg,'circle',cx=str(x),cy=str(y),r='3.5',fill=color)
    values = new['median_surviving_fractions']
    line([(552+354*s/t[-1],250-150*2**(-s/.65)) for s in t],faint,2)
    for s,v in zip(t,values,strict=True):
        ET.SubElement(svg,'circle',cx=str(552+354*s/t[-1]),cy=str(250-150*v),r='4',fill=aqua)
    label(436,128,f"{new['kept']} / {new['strong']} retained",aqua,15,'end')
    label(906,208,f'{values[-1]:.2%} at 0.65 s',aqua,15,'end')
    label(480,311,'Seconds since the bank disappeared   /   50 ms per update   /   synthetic OpenGL',faint,14,'middle')
    ET.indent(svg)
    return ET.tostring(svg,encoding='unicode')+'\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    chart = plot(json.loads(args.report.read_text('utf8')))
    with args.output.open('x',encoding='utf8',newline='\n') as f:
        f.write(chart)
