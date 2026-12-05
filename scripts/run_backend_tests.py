"""Run the isolated backend suite with a dependency check, from any directory."""
import importlib.util
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    modules = {
        'django': 'Django', 'whitenoise': 'whitenoise', 'bcrypt': 'bcrypt',
        'dotenv': 'python-dotenv', 'pytest': 'pytest',
        'pytest_django': 'pytest-django', 'pytest_cov': 'pytest-cov',
        'pytest_playwright': 'pytest-playwright',
    }
    missing = [package for module, package in modules.items()
               if importlib.util.find_spec(module) is None]
    if missing:
        print('Missing backend test dependencies: ' + ', '.join(missing), file=sys.stderr)
        print('Install them using the same Python interpreter:', file=sys.stderr)
        print(f'"{sys.executable}" -m pip install -r "{ROOT / "zvukfest/zvukfest/requirements-test.txt"}"', file=sys.stderr)
        return 2
    command = [sys.executable, '-m', 'pytest', '-c', 'pytest.local.ini',
               'zvukfest/zvukfest/tests', 'zvukfest/zvukfest/zvukfest/tests',
               '--cov=main', '--cov-report=term-missing',
               '--cov-report=html:artifacts/coverage', '--cov-fail-under=60',
               '--junitxml=artifacts/backend/results.xml', '-ra', *sys.argv[1:]]
    return subprocess.run(command, cwd=ROOT).returncode


if __name__ == '__main__':
    raise SystemExit(main())
