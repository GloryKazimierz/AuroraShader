"""Check native cloud orientation, cell encoding and whole-pixel coverage on a yawed camera.

Run on Windows using the same toolchain as validate_gpu.py. The six production
gbuffers_clouds draws use full display pixel spacing, cropped to a central strip.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import tempfile

import validate_cloud_cell_resolution as cell
import validate_gpu_cloud_quad as quad
import validate_gpu_cloud_reflection as chain
import validate_cloud_water_observation as o

T = o.terrain
YAW, FOV, NEAR, FAR = 27., 60., .05, 1024.
WIDTH = 128


def grid(c, slope, path):
    lines = [n + ' ' + ' '.join(map(str, o.matrix_uniform(m)))
             for n, m in (('projection', c.proj), ('modelview', c.model))]
    # Iris bottom-face vertex order and the same quad in the opposite winding.
    for i in range(-12, 59):
        for j in range(-90, -6):
            if not cell.occupied(i, j):
                continue
            x, z = i * cell.CELL + cell.OX, j * cell.CELL + cell.OZ
            p = (x, 0., z)
            if abs(T.dot(c.right, p)) > 193. or T.dot(c.forward, p) > 1045.:
                continue
            corners = []
            for u, v in ((1, 0), (1, 1), (0, 1), (0, 0)):
                px, pz = x + cell.CELL * u, z + cell.CELL * v
                py = cell.ALT + slope * T.dot(c.right, (px, 0., pz))
                corners.append((px, py, pz))
            if (i + j) % 2:
                corners.reverse()
            for k in (0, 1, 2, 0, 2, 3):
                pos = T.sub(corners[k], c.eye)
                vertex = (*pos, 0., -1., 0., .5, .5, 0., 1., 0., 0., 0., 0., 0., 0.)
                lines.append('vertex ' + ' '.join(map(str, vertex)))
    mesh = path.with_suffix('.quad.mesh')
    mesh.write_text('\n'.join(lines) + '\n', encoding='ascii')
    return mesh


def fixture(h):
    w = h * 16 // 9
    o.W, T.W = w, w
    o.H, T.H = h, h
    a = math.radians(YAW)
    c = T.Camera((0., 4., 0.), (math.sin(a), 4., -math.cos(a)), FOV)
    c.proj = o.perspective_matrix(FOV, w / h, NEAR, FAR)
    left, bottom = (w - WIDTH) // 2, h * 3 // 5
    height = h - bottom
    crop = copy.copy(c)
    crop.proj = [list(row) for row in c.proj]
    for k in range(4):
        crop.proj[0][k] = (w / WIDTH) * c.proj[0][k] + ((w - 2 * left) / WIDTH - 1.) * c.proj[3][k]
        crop.proj[1][k] = (h / height) * c.proj[1][k] + ((h - 2 * bottom) / height - 1.) * c.proj[3][k]
    o.W, T.W = WIDTH, WIDTH
    o.H, T.H = height, height
    return c, crop, w, left, bottom, height


def corner_error(c, gx, gy, w, h, point):
    """Return maximum corner excursion in metres and screen L-infinity pixels."""
    i, j = cell.indices(point)
    bases = cell.OX + i * cell.CELL, cell.OZ + j * cell.CELL
    maximum = pixels = 0.
    dy = cell.ALT - c.eye[1]
    # For a level camera, X or Z on the cloud plane has the exact form
    # dy * (forward * focal + right * screenX) / screenY, in centred pixels.
    # Clear the denominator to obtain an affine edge equation. Dividing its
    # residual by the L1 gradient gives the L-infinity distance in pixels.
    for dx in (-.5, .5):
        for offset in (-.5, .5):
            ray = cell.direction(c, gx + dx, gy + offset, w, h)
            p = cell.at(c, ray, cell.ALT)
            for axis, lo in zip((0, 2), bases):
                wall = max(lo, min(lo + cell.CELL, p[axis]))
                outside = abs(wall - p[axis])
                maximum = max(maximum, outside)
                if outside > 0.:
                    gradient = abs(dy * c.right[axis]) + abs(wall - c.eye[axis])
                    pixels = max(pixels, outside * (gy + offset + .5 - h / 2) / gradient)
    return maximum, pixels


def measure(r, h, slope):
    c, crop, w, left, bottom, height = fixture(h)
    o.cloud_sheet_mesh = lambda camera, alt, path, **kw: grid(camera, slope, path)
    chain.OPTIONS['WATER_REFLECTED_CLOUDS'] = 2
    rgb, raw, tag = chain.capture(r, crop, cell.ALT, 1., f'angle-{h}-{slope}')
    count = eligible = encoded = full = bad = badcell = 0
    maxplane = maxcell = maxoutside = maxpixels = 0.
    for y in range(height):
        gy = y + bottom
        for x in range(WIDTH):
            if rgb[y][x][3] <= 0.:
                continue
            count += 1
            if raw[y][x][2] < 65536.:
                continue
            eligible += 1
            if slope:
                continue
            gx = x + left
            ray = cell.direction(c, gx, gy, w, h)
            actual = c.eye[1] - raw[y][x][3]
            maxplane = max(maxplane, abs(actual - cell.ALT))
            code = tuple(round(255. * t) for t in tag[y][x][1:3])
            if code != (0, 0):
                o.gpu.require(all(1 <= b <= 254 for b in code), 'Malformed cell')
                encoded += 1
                pos = cell.at(c, ray, actual)
                err = max(abs(math.remainder(a - origin - (b - 1) * cell.CELL / 253., cell.CELL))
                          for a, origin, b in zip((pos[0], pos[2]), (cell.OX, cell.OZ), code))
                maxcell = max(maxcell, err)
                badcell += err >= .045
            if raw[y][x][0] > -1.:
                continue
            full += 1
            outside, pixels = corner_error(c, gx, gy, w, h, cell.at(c, ray, cell.ALT))
            maxoutside = max(maxoutside, outside)
            maxpixels = max(maxpixels, pixels)
            bad += outside > 0.
    # Some far-plane fragments reach depth 1.0 on the display path.
    ok = count > 1000 and (eligible == 0 if slope else (
        eligible >= .99 * count and encoded > 0 and full > 0 and badcell == 0
        and bad == 0 and maxplane < .002))
    row = dict(ok=ok, display=[w, h], crop=[left, bottom, WIDTH, height],
               slope=slope, covered=count, eligible=eligible)
    if not slope:
        row.update(encoded=encoded, full_pixel=full, outside_face=bad,
                   max_outside_m=maxoutside, max_outside_pixels_linf=maxpixels,
                   invalid_cell=badcell, max_plane_error_m=maxplane, max_axis_error_m=maxcell)
    print(json.dumps(row), flush=True)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--shaders', type=Path, default=Path(__file__).resolve().parents[1] / 'shaders')
    ap.add_argument('--report', type=Path, required=True)
    args = ap.parse_args()
    out = args.report.resolve()
    o.gpu.require(not out.exists(), 'Use a fresh report')
    o.cg.SHADERS = o.gpu.SHADERS = args.shaders.resolve()
    o.cg.expand.cache_clear()
    digest = o.gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='angles-') as scratch:
        runner = quad.make_runner(Path(scratch))
        rows = [measure(runner, h, slope) for h in (720, 1080, 2160) for slope in (0., .20)]
        ok = all(row['ok'] for row in rows) and digest == o.gpu.shader_digest()
        report = dict(ok=ok, driver=runner.gl, draws=len(rows), shader_sha256=digest,
                      fov=FOV, yaw=YAW, pitch=0., camera_height=4., deck_height=cell.ALT,
                      near=NEAR, far=FAR, cases=rows,
                      scope='Offscreen production gbuffers_clouds, indexed 12 m grid with holes, both bottom-face windings. '
                            'Crops preserve display spacing. The 0.20 slope is a deliberately invalid synthetic face. '
                            'No game, deferred, water composite or timing measurement.')
    with out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')
    o.gpu.require(ok, 'Cloud orientation or cell coverage failed. See ' + str(out))


if __name__ == '__main__':
    main()
