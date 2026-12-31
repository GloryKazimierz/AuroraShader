"""Independent grid check for a downward reflection leaving empty 8x8 tiles.

Enumerate FP64 pixel crossings up to a proven row. Compare the first cell
after that row to direct projection, including grazing and corner cases.
This checks geometry and budget accounting, not the depth texture or GLSL.
"""
import itertools
import math
from random import Random


def crossings(start,delta,lo,hi):
    if delta==0.:
        return []
    return [(v-start)/delta for v in range(lo,hi+1) if 0.<(v-start)/delta<1.]


def trial(x,y,dx,dy,row,budget):
    # Coordinates decrease toward the reflected bed. The trace limit counts
    # rows from the first significant cell, including its partial interval.
    t = (row-y)/dy
    if not (0.<t<1. and -dy>abs(dx)):
        return 'slope_or_range'
    across = x+t*dx
    if abs(across-round(across))<=.02:
        return 'corner'
    first_y = math.ceil(y)-1
    skipped = first_y-row+1
    if skipped<9 or skipped>=budget:
        return 'budget'
    # Independently enumerate and sort the two sets of crossing times.
    a,b = sorted((math.floor(x),math.ceil(across)))
    events = sorted(set([0.,t,1.]+crossings(x,dx,a-2,b+2)+crossings(y,dy,row-2,first_y+1)))
    j = events.index(t)
    if events[1]*abs(dy)<=.002:
        return 'leading_sliver'
    expected = math.floor(across),row-1
    def pixel(i):
        mid = (events[i]+events[i+1])*.5
        return math.floor(x+mid*dx),math.floor(y+mid*dy)
    first = pixel(0)
    actual = pixel(j)
    if expected!=actual or 1+max(abs(u-v) for u,v in zip(first,actual))!=skipped+1:
        raise AssertionError((x,y,dx,dy,row,first,expected,actual,skipped))
    return 'resume'


def check():
    rng = Random(5241)
    cases = {}
    def record(*args):
        k=trial(*args)
        cases[k]=cases.get(k,0)+1
    for _ in range(4000):
        row = rng.randrange(8,121)*8
        y = row+rng.uniform(1.,350.)
        dy = -rng.uniform(10.,500.)
        record(rng.uniform(600.,1300.),y,rng.uniform(-1.15,1.15)*dy,dy,row,rng.choice((152,173,227,260,320)))
    for shift,dx,dy,frac in itertools.product((0.,.0001,.012,.027,.5,.9999),
                                             (-256.,-255.,-128.,-2.,0.,2.,128.,255.,256.),
                                             (-256.,-300.),(0.,.0001,.5,.9999)):
        record(810.+shift,272.+frac,dx,dy,144,227)
    if set(cases)!={'resume','slope_or_range','corner','leading_sliver','budget'}:
        raise AssertionError(cases)
    return cases


if __name__=='__main__':
    print(check())
