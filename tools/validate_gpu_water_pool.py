"""Compare two revisions of composite1 on synthetic pools with native OpenGL."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_exit import exit_tests, reflection_tests
from validate_gpu_water_terrace import terrace_tests
from validate_gpu_water_underwater import underwater_tests


def check(runner, tree, baseline):
    record = dict(digest=bind(tree))
    for name, test in (('transmission',exit_tests), ('tir',reflection_tests), ('step',terrace_tests)):
        record[name] = test(runner, baseline)
        print('PASS', 'reference' if baseline else 'candidate', name, flush=True)
    return record


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    tree = gpu.SHADERS
    path = args.report.resolve()
    digest = gpu.shader_digest()
    require(not path.exists() and tree not in path.parents,'Use a fresh report outside the pack')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-pool-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            old = check(runner,args.baseline,True)
            new = check(runner,tree,False)
            suite = underwater_tests(runner)
    require(old['digest'] != new['digest'] == digest == gpu.shader_digest(),'Unexpected revisions')
    data = dict(ok=True, scope=__doc__, shader_sha256=digest, graphics=runner.gl,
                before=old, after=new, underwater=suite)
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf8')


if __name__ == '__main__':
    main()
