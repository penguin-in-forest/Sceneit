"""Build Sceneit.app with its own Python runtime and FilmCraft on macOS."""
import argparse
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def file_hashes(folder):
    result = {}
    for path in sorted(folder.rglob('*')):
        name = str(path.relative_to(folder))
        if path.is_symlink():
            result[name] = ('link', os.readlink(path))
        elif path.is_file():
            result[name] = ('file', hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def package(app, folder):
    archive = app.parent / f'Sceneit-macos-{platform.machine()}.zip'
    if archive.exists():
        raise FileExistsError(archive)
    resources = app / 'Contents/Resources'
    original_resources = file_hashes(resources)
    # Sign only Sceneit's outer bundle. Nested vendor binaries keep their signatures.
    run('codesign', '--force', '--sign', '-', '--timestamp=none', app)
    if file_hashes(resources) != original_resources:
        raise RuntimeError('Packaging changed a bundled resource or vendor binary')
    run('codesign', '--verify', '--deep', '--strict', '--verbose=2', app)
    run('ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', app, archive)
    with tempfile.TemporaryDirectory(prefix='verify-', dir=folder) as tmp:
        run('ditto', '-x', '-k', archive, tmp)
        extracted = Path(tmp) / app.name
        run('codesign', '--verify', '--deep', '--strict', '--verbose=2', extracted)
        if file_hashes(extracted) != file_hashes(app):
            raise RuntimeError('Extracted application differs from packaged application')
    result = {'app': str(app), 'zip': str(archive), 'architecture': platform.machine(),
              'adhoc_signed': True, 'signature_verified': True, 'zip_extraction_verified': True,
              'vendor_resources_unchanged': True, 'zip_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
              'developer_id_signed': False, 'notarized': False}
    (app.parent / 'packaging-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    return result


def build(folder, output):
    if sys.platform != 'darwin':
        raise SystemExit('macOS에서 빌드해 주세요.')
    if folder.exists() and any(folder.iterdir()):
        raise SystemExit('비어 있는 빌드 폴더를 지정해 주세요.')
    folder.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    app = output / 'Sceneit.app'
    if app.exists():
        raise SystemExit('출력 위치에 Sceneit.app이 이미 있습니다. 새 출력 폴더를 지정해 주세요.')

    venv = folder / 'venv'
    run(sys.executable, '-m', 'venv', venv)
    python = venv / 'bin/python'
    run(python, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', ROOT / 'requirements.txt', 'pyinstaller==6.22.3')
    if not (ROOT / 'bin/filmcraft-cli').exists() or not (ROOT / 'bin/filmcraft-web/index.html').exists():
        run(python, ROOT / 'scripts/get_filmcraft.py')

    assets = folder / 'assets'
    assets.mkdir()
    engine = assets / 'bin'
    engine.mkdir()
    # Keep the complete official engine distribution, including its notices.
    shutil.copytree((ROOT / 'bin/filmcraft-cli').resolve().parent, engine / 'engine')
    (engine / 'filmcraft-cli').symlink_to('engine/filmcraft-cli')
    shutil.copytree((ROOT / 'bin/filmcraft-web').resolve(), engine / 'filmcraft-web')
    os.chmod(engine / 'engine/filmcraft-cli', 0o755)
    command = [python, '-m', 'PyInstaller', '--noconfirm', '--name', 'sceneit-server',
               '--distpath', folder / 'dist', '--workpath', folder / 'pyinstaller', '--specpath', folder,
               '--paths', ROOT, '--collect-submodules', 'sceneit_fc', '--collect-submodules', 'uvicorn',
               '--add-data', str(engine) + ':bin']
    for name in ('assets', 'presets', 'prompts', 'web'):
        command += ['--add-data', str(ROOT / 'sceneit_fc' / name) + ':sceneit_fc/' + name]
    command.append(ROOT / 'macos/server.py')
    run(*command, cwd=folder, env={**os.environ, 'PYINSTALLER_CONFIG_DIR': str(folder / 'pyinstaller-cache')})

    contents = app / 'Contents'
    executable = contents / 'MacOS'
    resources = contents / 'Resources'
    executable.mkdir(parents=True)
    resources.mkdir()
    shutil.copytree(folder / 'dist/sceneit-server', resources / 'server', symlinks=True)
    run('swiftc', '-O', '-module-cache-path', folder / 'swift-cache', ROOT / 'macos/Sceneit.swift',
        '-o', executable / 'Sceneit', '-target', platform.machine() + '-apple-macos14.0', '-framework', 'Cocoa')
    info = {'CFBundleName': 'Sceneit', 'CFBundleDisplayName': 'Sceneit', 'CFBundleExecutable': 'Sceneit',
            'CFBundleIdentifier': 'io.sceneit.editor', 'CFBundlePackageType': 'APPL',
            'CFBundleShortVersionString': '0.1.0', 'CFBundleVersion': '5',
            'LSMinimumSystemVersion': '14.0', 'NSHighResolutionCapable': True}
    with (contents / 'Info.plist').open('wb') as f:
        plistlib.dump(info, f)
    licenses = resources / 'licenses'
    licenses.mkdir()
    for name in ('LICENSE', 'README.md'):
        if (ROOT / name).exists():
            shutil.copyfile(ROOT / name, resources / name)
    collect = '''import importlib.metadata as m, pathlib, shutil, sys
out = pathlib.Path(sys.argv[1])
for dist in m.distributions():
    for entry in dist.files or []:
        if any(x.lower().startswith(('license', 'copying', 'notice')) for x in entry.parts):
            source = pathlib.Path(dist.locate_file(entry))
            if source.is_file():
                dest = out / dist.metadata['Name'] / pathlib.Path(*entry.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
'''
    run(python, '-c', collect, licenses)
    test_env = {**os.environ, 'SCENEIT_WORK': str(folder / 'self-test-work'), 'PATH': '/usr/bin:/bin'}
    run(resources / 'server/sceneit-server', '--self-test', cwd=folder, env=test_env)
    package(app, folder)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.build_dir.resolve(), args.output.resolve())
