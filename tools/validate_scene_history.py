"""Check reviewed scene edits separately from old water comparisons.

Only the two pinned comparison entry points use legacy_scene_source.
Resolve nested includes by path, so the fog's celestial dependency is
restored even when reached through the shared sky palette. Other includes
and all live shader/property tests keep reading the working tree.
"""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import re
import subprocess
from zipfile import ZipFile

from compile_glsl import ROOT, SHADERS


PRE_SCENE = '2a261677b516ceffe97ad598e075ecbe7fe7dcd8'
# SHA-256 of LF-normalized original, a NUL separator and approved replacement.
SCENE_PAIRS = {
    'deferred.fsh': 'ae4d3b35c8cde3e0f400471dfd1b3c532e102401472ef50de797dffcf28433e4',
    'lib/shadow.glsl': '434d98c7bda32a4f2a1b9be1b2ef1b0829aea5fcd1f0b6f3d9d8f2cb17f4d252',
    'lib/fog.glsl': 'f070a55b570c292275ba4c8e5f9b9085670dba7009200976f7aed60f6e33e05f',
    'lib/celestial.glsl': 'c8533dc8ddaff175c31c98ab31b254e5142cc361c14f5620750b321015b72860',
}


@lru_cache(maxsize=1)
def checked_scene_sources():
    paths = ['shaders/'+name for name in SCENE_PAIRS]
    data = subprocess.check_output(['git', '-C', str(ROOT), 'archive', '--format=zip', PRE_SCENE, *paths])
    previous = {}
    with ZipFile(BytesIO(data)) as archive:
        for name, expected in SCENE_PAIRS.items():
            before = archive.read('shaders/'+name).replace(b'\r\n', b'\n')
            after = (SHADERS/name).read_bytes().replace(b'\r\n', b'\n')
            if sha256(before+b'\0'+after).hexdigest() != expected:
                raise ValueError('Unexpected historical scene change in '+name)
            previous[name] = before.decode('utf8')
    # Check the real property declaration. Never replace the property file.
    lines = (SHADERS/'shaders.properties').read_text(encoding='utf8').splitlines()
    if lines.count('uniform.bool.auroraEndBiome = in(biome_category, CAT_THE_END)') != 1:
        raise ValueError('Unexpected scene dimension property')
    return previous


@lru_cache(maxsize=None)
def legacy_scene_source(entry, chain=()):
    path = entry.resolve()
    root = SHADERS.resolve()
    if path in chain or root not in path.parents:
        raise ValueError('Invalid historical include: '+str(path))
    name = path.relative_to(root).as_posix()
    previous = checked_scene_sources()
    text = previous[name] if name in previous else path.read_text(encoding='utf8')
    return re.sub(r'^#include "([^"]+)"\s*$',
                  lambda m: legacy_scene_source(root/m[1].lstrip('/'), chain+(path,)),
                  text, flags=re.M)
