"""Explicit one-time setup of the pinned Tenmulate reader, outside the match.

Download public code only. No project argument, upload, account or installer scripts.
An existing trusted collaboration/match checkout still works with --kit.
"""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen

from coach_exchange_series import LARGE_READER, READERS, SCHEMA_SHA, conformance, sha
from coach_record import check
from job_workspace import safe_path

PIN = '233ac4df10952f730135ccb164a6321f061f0423'
BASE = 'https://raw.githubusercontent.com/XiaoTianFan/Tenmulate/' + PIN + '/'
LOCK = '82c8c0b34384d25cce58b56f2ff0f6db8ecb1ae66e71cf4fafae8f37338ec8e3'
FILES = {
    'check.mjs': LARGE_READER, **READERS[LARGE_READER], 'schema.json': SCHEMA_SHA,
    'example.json': '1027444363484145516ef6b1f7cae85418b4318828cc02320a778cb31f16af41',
}


def public_file(path, digest):
    with urlopen(BASE + path, timeout=30) as response:
        body = response.read(1024 * 1024)
    check(sha(body) == digest, 'Pinned Tenmulate checksum mismatch for ' + path)
    return body


def reader_packages(lock):
    # Use exactly the reviewed versions, registry URLs and integrities.
    packages = lock['packages']
    needed = ['ajv', *packages['node_modules/ajv']['dependencies']]
    project = dict(name='tenmulate-local-reader', version='1.0.0',
                   dependencies={'ajv': packages['node_modules/ajv']['version']})
    trimmed = {'': project}
    for name in needed:
        key = 'node_modules/' + name
        fields = {k: v for k, v in packages[key].items() if k != 'dev'}
        check(fields.get('integrity') and fields['resolved'].startswith('https://registry.npmjs.org/')
              and set(fields.get('dependencies', {})) <= set(needed), 'Unexpected checker dependency')
        trimmed[key] = fields
    return project, dict(name=project['name'], version=project['version'], requires=True,
                         lockfileVersion=3, packages=trimmed)


def prepare(folder):
    destination = safe_path(folder)
    check(not destination.is_relative_to(Path(__file__).resolve().parents[1]),
          'Choose a runtime folder outside the installed skill')
    if destination.exists():
        conformance(destination, destination / 'example.json')
        return destination
    npm = shutil.which('npm')
    check(npm and shutil.which('node'), 'Install Node 24 LTS with npm')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / 'reader'
        stage.mkdir(mode=0o700)
        for name, key in FILES.items():
            (stage / name).write_bytes(public_file('collaboration/match/' + name, key))
        project, lock = reader_packages(json.loads(public_file('package-lock.json', LOCK)))
        (stage / 'package.json').write_text(json.dumps(project), encoding='utf-8')
        (stage / 'package-lock.json').write_text(json.dumps(lock), encoding='utf-8')
        subprocess.run([npm, 'ci', '--ignore-scripts', '--no-audit', '--no-fund', '--no-workspaces'],
                       cwd=stage, check=True, timeout=180, stdout=subprocess.DEVNULL)
        conformance(stage, stage / 'example.json')
        check(not destination.exists(), 'Checker folder changed while installing')
        os.rename(stage, destination)
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='New private runtime folder, outside the project')
    try:
        print(prepare(parser.parse_args().folder))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))

