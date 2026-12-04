"""Plot transverse crest displacement fitted from the GPU's optical normals."""
import argparse
import json
import math
from pathlib import Path
from render_water_bench import draw_text,png

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('report',type=Path);p.add_argument('plot',type=Path)
    args=p.parse_args()
    d=json.loads(args.report.read_text(encoding='utf8'))
    x=d['fixed_world_samples_x']
    rows=[[(18,25,31)]*896 for _ in range(242)]
    draw_text(rows,13,10,'NATIVE NORMALS / OUTWARD CREST OFFSET RELATIVE TO EACH INSTANTS STRAIGHT WAVE')
    def line(x0,y0,x1,y1,color):
        count=max(abs(x1-x0),abs(y1-y0),1)
        for j in range(count+1):
            u=j/count
            i=round(x0+u*(x1-x0));k=round(y0+u*(y1-y0))
            rows[k][i]=rows[k+1][i]=color
    def xx(a):return round(48+815*(a-x[0])/(x[-1]-x[0]))
    def yy(mm):return round(119-1.9*mm)
    colors=((210,215,224),(88,211,216),(255,168,78))
    for label,mm in (('40 MM',40),('0',0),('NEG 40',-40)):
        draw_text(rows,3,yy(mm)-4,label);line(xx(x[0]),yy(mm),xx(x[-1]),yy(mm),(66,78,87))
    for n,(name,title) in enumerate((('straight_0_0','STRAIGHT'),('curved_0_0','CURVED AT 17.0 S'),('curved_0_1','CURVED AT 17.1 S'))):
        phase=d['phases'][name]['actual_world_column_phase']
        # A positive phase shift moves a crest towards smaller outward distance.
        coords=[(xx(a),yy(-1000*q/(8*math.pi))) for a,q in zip(x,phase)]
        for (u,v),(i,j) in zip(coords,coords[1:]):line(u,v,i,j,colors[n])
        line(58+n*226,225,75+n*226,225,colors[n]);draw_text(rows,83+n*226,221,title)
    for a,label in ((-.75,'LEFT 0.75 M'),(0,'0'),(.9,'RIGHT 0.9 M')):
        draw_text(rows,min(xx(a)-10,886-6*len(label)),204,label)
    png(args.plot,rows)

if __name__=='__main__':main()
