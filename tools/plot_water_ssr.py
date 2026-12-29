"""Plot a six-pixel traversal example and the recorded SSR angular response."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def figure(report):
    qs = report['reflected_y']
    if not report['ok'] or qs != sorted(qs) or len(qs) != 87:
        raise ValueError('Supply the 87-point grazing sweep with both revisions')
    root = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', width='1120',
                      height='424', viewBox='0 0 1120 424', role='img')
    ET.SubElement(root, 'title').text = 'Pixel reach on the left and measured reflection intensity on the right'
    ink, dim, grid, warm, cool = '#eff7fd', '#aac6d7', '#2b4657', '#ffb36e', '#59e5cf'

    def rect(x, y, w, h, fill):
        ET.SubElement(root, 'rect', x=str(x), y=str(y), width=str(w), height=str(h), fill=fill)

    def line(points, color, width=1):
        ET.SubElement(root, 'polyline', points=' '.join(f'{x:.2f},{y:.2f}' for x,y in points),
                      fill='none', stroke=color, **{'stroke-width':str(width), 'stroke-linejoin':'round'})

    def label(x, y, value, size=16, color=ink, anchor='start'):
        node = ET.SubElement(root, 'text', x=str(x), y=str(y), fill=color,
                             **{'font-size':str(size), 'font-family':'Segoe UI,Arial,sans-serif',
                                'text-anchor':anchor})
        node.text = value

    rect(0, 0, 1120, 424, '#091925')
    label(36, 37, 'A U R O R A    /    W A T E R    L A B', 15, cool)
    label(36, 79, 'How far does a ray travel?', 24)
    label(36, 105, 'A quarter-pixel nudge adds five side cells.', 16, dim)
    for x in range(6):
        for y in range(6):
            fill = '#165254' if y == x else '#714835' if y == x+1 else '#132938'
            rect(36+x*38, 316-y*38, 36, 36, fill)
    line([(54, 334), (244, 144)], dim, 1.5)
    line([(54, 334), (244, 134.5)], cool, 3)
    for y, color, title, note in [(157, cool, '6 diagonal cells', 'Both rays cross these.'),
                                  (236, warm, '5 extra cells', 'Check for blockers here.')]:
        rect(294, y-13, 12, 12, color)
        label(318, y, title, 18, color)
        label(294, y+27, note, 15, dim)
    label(294, 311, '11 cells checked', 19)
    label(294, 337, '6 units of reach', 19, cool)
    label(36, 393, 'Illustration   /   (0.5, 0.5) to (5.5, 5.75)', 15, dim)
    line([(547, 60), (547, 392)], grid)
    label(592, 79, 'What changes at the cutoff?', 24)
    label(592, 105, 'Final red channel across 87 reflected directions', 16, dim)
    for i in range(4):
        y = 335-i*60
        line([(639,y), (1071,y)], grid)
        label(625, y+5, f'{.4+.1*i:.1f}', 14, dim, 'end')
    for i in range(5):
        x = 673+98*i
        label(x, 383, f'{-.1+.005*i:.3f}', 14, dim, 'middle')
    for key, color, x, title in [('before', warm, 843, 'Before'), ('after', cool, 965, 'After')]:
        row = report[key]['display']['rgb']
        if len(row) != len(qs):
            raise ValueError('Missing samples')
        pts = [(673+19600*(q+.10), 335-600*(rgb[0]-.4)) for q,rgb in zip(qs,row)]
        if any(not (639 <= a <= 1071 and 155 <= b <= 365) for a,b in pts):
            raise ValueError('Sweep outside chart range')
        line(pts, color, 3)
        line([(x,131), (x+22,131)], color, 3)
        label(x+30, 136, title, 15, color)
    label(855, 409, 'Reflected direction dotted with world up', 14, dim, 'middle')
    ET.indent(root)
    return ET.tostring(root, encoding='unicode')+'\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    svg = figure(json.loads(args.report.read_text('utf8')))
    with args.output.open('x', encoding='utf8', newline='\n') as out:
        out.write(svg)
