"""Plot the two measured glint traces. Only the dots are GPU samples."""
import argparse
import json
from pathlib import Path


def chart(before, after):
    if not before['expect_pop'] or after['expect_pop']:
        raise ValueError('Supply the original and then the filtered recording')
    for key in ('fixed_water_pixels', 'viewport_px', 'driver'):
        if before[key] != after[key]:
            raise ValueError('Incompatible comparison: '+key)
    old, new = before['samples'], after['samples']
    for a,b in zip(old,new,strict=True):
        if a['margin_px'] != b['margin_px'] or abs(a['incident_rgb_sum']/b['incident_rgb_sum']-1.)>1e-5:
            raise ValueError('Mismatched lighting or camera')
    def x(pixels):
        return 104.+22.*(pixels+2.)
    def y(ratio):
        return 306.-192.*ratio
    point, = [s for s in new if s['margin_px']==8.5]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="390" viewBox="0 0 960 390" role="img" aria-labelledby="title description">',
           '<title id="title">Water glint as a cloud enters the view</title>',
           '<desc id="description">The former response changes in one pixel. The new response decreases gradually over the margin. Dots are measured values.</desc>',
           '<rect width="960" height="390" rx="14" fill="#0b1926"/>',
           '<g font-family="Segoe UI, Arial, sans-serif" font-size="15" fill="#b3c8d5">',
           '<text x="38" y="42" fill="#f1f8fa" font-size="23" font-weight="600">Direct glint retained on the lake</text>',
           f'<text x="38" y="72">Fixed sun and cloud   ·   {after["fixed_water_pixels"]} water pixels   ·   Measured samples</text>']
    for percent in (0,25,50,75,100):
        v=y(percent/100.)
        out += [f'<path d="M84 {v}H914" stroke="#284053"/>',
                f'<text x="72" y="{v+5}" text-anchor="end">{percent}%</text>']
    out += [f'<path d="M{x(0)} 96V312" stroke="#7391a2" stroke-dasharray="3 4"/>']
    for tick in range(0,33,4):
        out += [f'<text x="{x(tick)}" y="332" text-anchor="middle">{tick}</text>']
    out += ['<text x="498" y="369" text-anchor="middle">Sun direction inside the viewport (pixels)</text>']
    for rows,color,label,lx,r in ((old,'#ffac80','Before',646,6),(new,'#4ee1c2','Filtered',788,3.5)):
        pts=' '.join(f'{x(s["margin_px"]):.2f},{y(s["glint_ratio"]):.3f}' for s in rows)
        out += [f'<path d="M{lx} 47h26" stroke="{color}" stroke-width="3"/>',
                f'<text x="{lx+34}" y="52" fill="{color}">{label}</text>',
                f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linejoin="round"/>']
        for s in rows:
            out += [f'<circle cx="{x(s["margin_px"])}" cy="{y(s["glint_ratio"]):.3f}" r="{r}" fill="{color}"/>']
    out += [f'<text x="{x(8.5)+20}" y="{y(point["glint_ratio"])-8:.2f}" fill="#8af1da">{point["glint_ratio"]:.1%} at 8.5 px</text>',
            '</g></svg>']
    return '\n'.join(out)+'\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('before','after','output'):
        parser.add_argument(arg,type=Path)
    args = parser.parse_args()
    svg = chart(*(json.loads(p.read_text('utf8')) for p in (args.before,args.after)))
    with args.output.open('x',encoding='utf8',newline='\n') as f:
        f.write(svg)
