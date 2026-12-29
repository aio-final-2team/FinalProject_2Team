import contextlib
import importlib.util
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import yaml

root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('ci_tests', root / 'tools/ci_tests.py')
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
workflow = yaml.safe_load((root / '.github/workflows/ci.yml').read_text())
jobs = workflow['jobs']
checks = 0
for names, expected in [(['apps/web/src/index.tsx'], True), (['apps/web/tests/new.test.mjs'], True),
                        (['apps/web/package-lock.json'], True), (['.github/workflows/ci.yml'], True),
                        (['tools/ci_tests.py'], True), (['apps/api/app/main.py'], False),
                        (['Docs/guide.md'], False), ([], False), (['apps/web-old/a'], False)]:
    ci.changed_files = lambda: names
    with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()):
        ci.main(['changes'])
    assert f'web={str(expected).lower()}' in output.getvalue(), names
    checks += 1
ci.changed_files = lambda: (_ for _ in ()).throw(ValueError('unknown merge'))
with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()):
    ci.main(['changes'])
assert 'web=true' in output.getvalue() and 'full=true' in output.getvalue()
checks += 1
script = jobs['tests']['steps'][0]['run']
assert jobs['tests']['if'] == 'always()' and 'test-web' in jobs['tests']['needs']
assert jobs['test-web']['if'] == "needs.changes.outputs.web != 'false'"
assert jobs['test-web']['defaults']['run']['shell'] == 'bash'
node = re.search(r'FROM node:(\d+)', (root / 'apps/web/Dockerfile').read_text())[1]
assert jobs['test-web']['steps'][1]['with']['node-version'] == node
checks += 4
for full in ('true', 'false'):
    for changed in ('true', 'false'):
        baseline = dict(FULL=full, WEB_CHANGED=changed, CHANGES='success', MOCK='success',
                        DB='success' if full == 'true' else 'skipped', HTTP='success' if full == 'true' else 'skipped',
                        WEB='success' if changed == 'true' else 'skipped')
        for key, value in [(None, None)] + [(key, value) for key in ('CHANGES', 'MOCK', 'DB', 'HTTP', 'WEB')
                                           for value in ('success', 'skipped', 'failure', 'cancelled') if value != baseline[key]]:
            env = baseline | ({key: value} if key else {})
            result = subprocess.run(['bash', '-eo', 'pipefail', '-c', script], env=os.environ | env, capture_output=True)
            assert (result.returncode == 0) == (key is None), env
            checks += 1
        print(f'[TEST] aggregate full={full} web={changed}: expected skip/success passes; failures rejected')
print(f'[TEST] CI checks passed: {checks}')
