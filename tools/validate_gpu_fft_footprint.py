"""Compare the production horizontal FFT footprint against four independent ray hits."""
import argparse
import json
import math
import shutil
import tempfile
from pathlib import Path

from compile_glsl import ROOT, SHADERS, expand
from validate_gpu import Runner, require, shader_digest, write_text
from validate_gpu_depth import matrix_uniform


def rotate_angles(yaw, pitch, roll):
    def rotate(point):
        x, y, z = point
        c, s = math.cos(roll), math.sin(roll)
        x, y = c*x - s*y, s*x + c*y
        c, s = math.cos(pitch), math.sin(pitch)
        y, z = c*y - s*z, s*y + c*z
        c, s = math.cos(yaw), math.sin(yaw)
        return c*x + s*z, y, c*z - s*x

    axes = [rotate(v) for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    # A direction must be independent of the camera translation.
    return [list(row) + [t] for row, t in zip(zip(*axes), (128, 7, -96))] + [[0, 0, 0, 1]]


def product(rows, vector):
    return [sum(a*b for a, b in zip(row, vector)) for row in rows[:3]]


def samples(projection, rotation, width, height):
    def view(x, y):
        return product(projection, (x, y, 0, 1))

    def ray(x, y):
        return product(rotation, view(x, y))

    for x in (-.85, -.22, 0, .73):
        for y in (-.8, -.33, -.06, -.016, .024, .31, .83):
            direction = ray(x, y)
            for eye_height in (.08, 1.62, 16.0):
                if abs(direction[1]) < .002:
                    continue
                distance = eye_height / abs(direction[1])
                if not .05 < distance < 1024:
                    continue
                plane = math.copysign(eye_height, direction[1])

                def hit(u, v):
                    a, b, c = ray(u, v)
                    require(b * plane > 0, 'Test fixture straddles the horizon')
                    return a * plane / b, c * plane / b

                def axis(du, dv):
                    a, b = hit(x + du, y + dv), hit(x - du, y - dv)
                    return [i-j for i, j in zip(a, b)]

                yield ([v*distance for v in view(x, y)] + [1],
                       axis(1/width, 0) + axis(0, 1/height), plane)


def exercise(runner):
    source = ('#version 330 compatibility\n' + expand(SHADERS/'lib/water_filtered_waves.glsl')
              + '\n' + expand(SHADERS/'lib/water_fft_footprint.glsl') + """
uniform sampler2D points;
uniform vec2 resolution;
layout(location=0) out vec4 span;
void main() {
    vec3 view = texelFetch(points, ivec2(gl_FragCoord.xy), 0).xyz;
    vec2 dx, dy;
    bool ok = waterFftCenteredFootprint(view, resolution, dx, dy);
    span = ok ? vec4(dx, dy) : vec4(-77777.0);
}
""")
    pair = runner.pair('composite1', wrapper=source)

    def draw(points, size, projection, rotation):
        return runner.render('FFT projected pixel', pair, len(points), 1,
                             [('points', [points], 'RGBA32F')],
                             [('gbufferProjectionInverse', 'm4', matrix_uniform(projection)),
                              ('gbufferModelViewInverse', 'm4', matrix_uniform(rotation)),
                              ('resolution', 'f2', size)])[0]

    rows = []
    for w, h, fov, yaw, pitch, roll, shift in (
            (1920, 1080, 60, 0, 0, 0, (0, 0)),
            (1280, 720, 70, 47, -8, 0, (.07, -.018)),
            (3840, 2160, 95, 133, 14, 17, (-.11, .09)),
            (2560, 1080, 45, 201, -87, -3, (0, 0)),
            (1024, 1024, 100, 22, 77, 34, (.03, -.05))):
        t = math.tan(math.radians(fov) * .5)
        # Common nonzero residual from inverting a standard perspective matrix.
        p = [[t*w/h, 0, 0, shift[0]], [0, t, 0, shift[1]],
             [0, 0, 2**-53, -1], [0, 0, -10, 10.001]]
        r = rotate_angles(*map(math.radians, (yaw, pitch, roll)))
        points, expected, planes = zip(*samples(p, r, w, h))
        image = draw(points, (w, h), p, r)
        errors = [math.dist(a[i:i+2], b[i:i+2])/math.hypot(*b[i:i+2])
                  for a, b in zip(image, expected) for i in (0, 2)]
        require(len(errors) == 2*len(points) and all(e < .0001 for e in errors),
                'Pixel span differs from plane intersections: '+str(max(errors)))
        rows.append(dict(size=[w, h], fov_y=fov, yaw=yaw, pitch=pitch, roll=roll,
                         shift=shift, above=sum(y < 0 for y in planes),
                         below=sum(y > 0 for y in planes), max_relative_error=max(errors)))

    p = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, -1], [0, 0, -10, 10]]
    r = rotate_angles(0, 0, 0)
    bad = [(0, 1, 2, 1), (0, 0, -1, 1), (0, -.0001, -1, 1), (0, .002, -1e7, 1),
           (0, -1e6, -1e9, 1)]
    rejected = draw(bad, (1920, 1080), p, r)
    test = [(0, -1, -20, 1)]
    rejected += draw(test, (1920, 0), p, r)
    for row, column in ((2, 2), (3, 0), (3, 1)):
        modified = [line[:] for line in p]
        modified[row][column] = .1
        rejected += draw(test, (1920, 1080), modified, r)
    p[3][2] = 0
    rejected += draw(test, (1920, 1080), p, r)
    require(all(v == (-77777.,)*4 for v in rejected), 'Unsafe footprint accepted')
    return dict(cameras=rows, valid_pixels=sum(row['above'] + row['below'] for row in rows),
                rejected=len(rejected), tolerance=.0001, inverse_residual=2**-53)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    digest = shader_digest()
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='fft-pixel-') as folder:
        runner = Runner(Path(folder), shutil.which('g++') or 'g++')
        result = exercise(runner)
        require(shader_digest() == digest, 'Shaders changed during the test')
        result.update(ok=True, shader_sha256=digest, gl=runner.gl,
                      scope='OpenGL helper readback against double-precision ray/plane intersections')
    if args.report:
        require(ROOT.resolve() in args.report.resolve().parents, 'Choose a project report')
        write_text(args.report, json.dumps(result, indent=2, allow_nan=False)+'\n')
    print('PASS: {valid_pixels} projected pixels and {rejected} invalid cases'.format(**result))


if __name__ == '__main__':
    main()
