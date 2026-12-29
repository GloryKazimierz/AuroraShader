"""Synthetic GPU checks for a continuous water surface above submerged stairs.

The caller selects the shader tree. With baseline=True the 33c98ff resolve
must exhibit the old two-pixel seam, while the negative controls stay native.
"""
from copy import deepcopy
import math

from validate_gpu import require
from validate_gpu_water_transport import render_resolve, slab_expected, slab_scene, smooth


def _stairs(pitch, depths, axis=0, height=32):
    # The split passes through the camera's vertical axis. With pitch 90 it
    # can run either way. For a tilted camera, x=0 avoids an exposed riser.
    planes = [slab_scene(48, height, d, pitch, source_rgb=rgb, share=q)
              for d, rgb, q in zip(depths, ((.80, .25, .08), (.05, .48, .92)), (0., 1.))]
    scene = deepcopy(planes[0])
    for key, image in scene["textures"].items():
        for y, row in enumerate(image):
            start = 24 if axis == 0 else (0 if y >= height // 2 else 48)
            row[start:] = planes[1]["textures"][key][y][start:]
    return scene, planes


def _difference(a, b):
    require(all(math.isfinite(v) for v in a), "Non-finite terrace output")
    require(a[3] == b[3], "Changed raw scene alpha")
    return max(abs(x - y) for x, y in zip(a[:3], b[:3]))


def _positive(runner, baseline):
    rows = []
    for pitch, depths, axis in ((90., (1., 2.), 0), (80., (2., 1.), 0),
                                (65., (1., 1.5), 0), (45., (1., 2.), 0),
                                (90., (1.5, 1.), 1), (90., (1., 2.), 1)):
        scene, planes = _stairs(pitch, depths, axis)
        image = render_resolve(runner, scene, label="terrace-positive")
        # The unbroken plane on each side supplies an independent analytical
        # oracle including the ordinary depth-slope and screen-edge penalties.
        expected = [slab_expected(plane) for plane in planes]
        native = scene["textures"]["colortex0"]
        errors, gaps = [], []
        for adjacent in (-2, -1, 0, 1):
            for tangent in range(-2, 3):
                dx, dy = (adjacent, tangent) if axis == 0 else (tangent, adjacent)
                x, y = 24 + dx, 16 + dy
                flat = expected[int(adjacent >= 0)][y][x]
                is_seam = adjacent in (-1, 0)
                target = native[y][x] if baseline and is_seam else flat
                errors.append(_difference(image[y][x], target))
                if is_seam:
                    require(_difference(native[y][x], flat) > .035, "Degenerate terrace oracle")
                    gaps.append(_difference(image[y][x], flat))
        require(max(errors) < .001, f"Terrace at {pitch} degrees: {max(errors)}")
        rows.append(dict(pitch=pitch, depths_m=depths, axis="xy"[axis],
                         seam_samples=len(gaps), mean_seam_error=sum(gaps)/len(gaps),
                         max_oracle_error=max(errors)))
    return rows


def _rejections(runner):
    # One fault per row group. The probe is on the shallow side, so defects
    # on the other bank must prevent recovery even when the centre is valid.
    faults = (
        ("glass", 1), ("glass", -1), ("glass", 2), ("glass", 0),
        ("no-water", 1), ("second-layer", 1), ("falling-water", 1),
        ("nearer-depth", 1), ("nearer-depth", 2), ("nearer-depth", -1),
        ("water-level", 1), ("water-level", 2), ("water-level", -1),
        ("slope", 1), ("slope", 2), ("slope", -1),
        ("negative-share", 1), ("negative-share", 2), ("negative-share", -1),
        ("missing-source", 2), ("depth-pair", 2), ("single-spike", 2),
        ("single-spike", -1), ("off-grid-step", 1), ("uneven-support", -1),
        ("uneven-support", 2), ("cross-axis-step", 0), ("cross-axis-glass", 0),
    )
    height = 3 * len(faults) + 6
    scene, planes = _stairs(90., (1., 2.), height=height)
    t = scene["textures"]
    # At normal incidence a whole horizontal plane has constant window Z.
    def depth_at(meters):
        return slab_scene(depth=meters, pitch=90.)["textures"]["colortex6"][4][6]

    def set_bed(x, y, value):
        for key in ("colortex6", "depthtex1"):
            t[key][y][x] = value

    probes = {"edge": (23, 1)}
    for index, (name, offset) in enumerate(faults):
        x, y = 23 + offset, 3 + 3 * index
        probes[f"{name}/{offset:+d}"] = (23, y)
        if name == "glass":
            t["colortex8"][y][x] = (1., 0., 1., 0.)
        elif name == "no-water":
            t["colortex8"][y][x] = (0.,) * 4
        elif name == "second-layer":
            t["colortex8"][y][x] = (2./255., 0., 1., 0.)
        elif name == "falling-water":
            t["colortex8"][y][x] = (1./255., 0., 1., 2./255.)
        elif name == "nearer-depth":
            t["depthtex0"][y][x] = (.5, 0., 0., 1.)
        elif name == "water-level":
            value = depth_at(.0625)
            t["colortex7"][y][x] = (0., 0., 1., value[0])
            t["depthtex0"][y][x] = value
        elif name == "slope":
            t["colortex7"][y][x] = (.25, 0., math.sqrt(.9375), t["colortex7"][y][x][3])
        elif name == "negative-share":
            t["colortex9"][y][x] = (-1., 0., 0., 1.)
        elif name == "missing-source":
            t["colortex5"][y][x] = (0.,) * 4
        elif name == "depth-pair":
            t["depthtex1"][y][x] = (.5, 0., 0., 1.)
        elif name == "single-spike":
            set_bed(x, y, planes[int(offset < 0)]["textures"]["colortex6"][y][x])
        elif name == "off-grid-step":
            for xx in (x, x+1):
                set_bed(xx, y, depth_at(1.75))
        elif name == "uneven-support":
            set_bed(x, y, depth_at((2. if offset > 0 else 1.) + .0625))
        elif name == "cross-axis-step":
            set_bed(x, y+1, depth_at(2.))
        elif name == "cross-axis-glass":
            t["colortex8"][y+1][x] = (1., 0., 1., 0.)
        else:
            raise AssertionError(name)
    image = render_resolve(runner, scene, label="terrace-reject")
    for name, (x, y) in probes.items():
        require(image[y][x] == t["colortex0"][y][x], "Terrace recovery leaked: " + name)
    return list(probes)


def terrace_tests(runner, baseline=False):
    from validate_gpu_water_level_bed import fixture
    rows = _positive(runner, baseline)
    controls = _rejections(runner)
    probe = render_resolve(runner, fixture(720, 2., .1, 5., controls=True),
                           label="terrace-grazing")[16]
    target = smooth(.03, .12, math.sin(math.radians(5.)))
    require(abs(1. - probe[30][0] - target) < .001, "Grazing flat-bed confidence changed")
    require(all(probe[x][0] == 1. for x in range(5, 54, 6)), "Grazing controls leaked")
    return dict(baseline=baseline, cases=rows, rejected=controls, grazing_rejected=9,
                grazing_confidence=1. - probe[30][0], scope="Synthetic composite1 GPU probes")
