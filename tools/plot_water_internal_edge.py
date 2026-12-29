"""Draw the paired blue-channel readbacks for one finite-floor reflection."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def chart(data):
    rows = [r for r in data['camera_sweep'] if .05 < r['depth_m'] <= .054]
    assert data['ok'] and len(rows)==8 and data['probe']==[48,30]
    mint,coral = '#6ae6c8','#ff977a'
    muted,white = '#acc3d7','#f2f8ff'
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 940 406" role="img" aria-labelledby="title desc">',
             '<title id="title">Internal reflection near the clip guard · 近裁剪处的全内反射</title>',
             '<desc id="desc">At one pixel the old fixed offset drops abruptly at 53.52 mm. Limiting the offset smooths the transition. Markers are OpenGL readbacks.</desc>',
             '<rect width="940" height="406" rx="14" fill="#081929"/>',
             '<g font-family="Segoe UI,Microsoft YaHei,sans-serif">']
    def label(x,y,s,size=15,c=muted,anchor='start',weight=400):
        lines.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="{c}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{s}</text>')
    def px(mm):
        return 94.+(mm-50.)*137.
    def py(blue):
        return 120.+(.170-blue)*13000.
    label(26,36,'全内反射的亮度跳变',23,white,weight=600)
    label(267,35,'Internal reflection near the camera',18)
    label(26,73,'线性蓝通道  /  Linear blue',15)
    label(330,73,'旧偏移  /  Fixed',15,coral)
    label(497,73,'修正后  /  Limited',15,mint)
    for value in (.158,.162,.166,.170):
        y = py(value)
        lines.append(f'<path d="M94 {y:.2f}H642" stroke="#2a4257"/>')
        label(78,y+5,f'{value:.3f}',14,muted,'end')
    for mm in range(50,55):
        x = px(mm)
        lines.append(f'<path d="M{x} 104V300" stroke="#21384b"/>')
        label(x,322,str(mm),14,muted,'middle')
    label(368,352,'沿视轴的深度  /  View depth (mm)',15,muted,'middle')
    for field,color in [('before',coral),('after',mint)]:
        points = [(px(r['depth_m']*1000.),py(r[field][2])) for r in rows]
        coords = ' '.join(f'{x:.2f},{y:.2f}' for x,y in points)
        dash = ' stroke-dasharray="7 4"' if field=='before' else ''
        lines.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round"{dash}/>')
        radius = 5 if field=='before' else 3.5
        for x,y in points:
            lines.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius}" fill="{color}"/>')
    lines.append('<rect x="679" y="90" width="235" height="235" rx="9" fill="#112b40"/>')
    label(700,125,'53.50 → 53.53 mm',19,white,weight=600)
    label(700,154,'单像素变化  /  |ΔB|',15)
    for y,field,color in ((201,'before',coral),(261,'after',mint)):
        label(700,y,f"{data['jump'][field]:.6f}",27,color,weight=600)
        label(700,y+19,'Fixed offset' if field=='before' else 'Limited offset',13)
    label(26,385,'GPU  /  96 × 64   ·   (48, 30)   ·   −20°',14)
    label(914,385,'点为实测值，连线仅供读图  /  Lines connect measured samples',14,muted,'end')
    lines += ['</g>','</svg>']
    svg = '\n'.join(lines)+'\n'
    ET.fromstring(svg)
    return svg


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    with args.output.open('x',encoding='utf8',newline='\n') as stream:
        stream.write(chart(json.loads(args.report.read_text(encoding='utf8'))))
