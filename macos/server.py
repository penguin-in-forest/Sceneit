"""Standalone server entry used by the macOS application bundle."""
import argparse
import json
import os
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ready-file', type=Path)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()

    from sceneit_fc import app, fc, run

    run.WORK.mkdir(parents=True, exist_ok=True)
    if args.self_test:
        from sceneit_fc import follow
        assert fc.available(), 'FilmCraft CLI is missing'
        subprocess.run([fc.binary(), '--version'], capture_output=True, check=True)
        assert app.FC_WEB.joinpath('index.html').is_file(), 'FilmCraft web editor is missing'
        assert app.WEB.joinpath('index.html').is_file(), 'Sceneit web editor is missing'
        assert app.WEB.joinpath('examples/en.jpg').is_file(), 'Preset preview is missing'
        assert run.PKG.joinpath('prompts/edit_ko.txt').is_file(), 'Quick edit prompt is missing'
        assert run.PKG.joinpath('prompts/plan.txt').is_file(), 'AI prompts are missing'
        assert run.PKG.joinpath('presets/roblox_ko/preset.json').is_file(), 'Presets are missing'
        assert fc.font_template().is_file(), 'Font bundle is missing'
        print(json.dumps({'ok': True, 'work': str(run.WORK), 'filmcraft': fc.binary()}))
        return

    import uvicorn

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', args.port))
    listener.listen()
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app.app, log_level='warning'))
    worker = threading.Thread(target=server.run, kwargs={'sockets': [listener]})
    worker.start()
    signal.signal(signal.SIGTERM, lambda *_: setattr(server, 'should_exit', True))
    signal.signal(signal.SIGINT, lambda *_: setattr(server, 'should_exit', True))
    try:
        while worker.is_alive() and not server.started:
            time.sleep(.05)
        if not server.started:
            raise RuntimeError('Sceneit server failed to start')
        if args.ready_file:
            args.ready_file.write_text(f'http://127.0.0.1:{port}', encoding='utf-8')
        worker.join()
    finally:
        server.should_exit = True
        worker.join(timeout=5)
        listener.close()
        if args.ready_file:
            args.ready_file.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
