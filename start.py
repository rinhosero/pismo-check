"""Локальный запуск сервиса и LanguageTool из одной команды."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser

from app import Handler, ThreadingHTTPServer


ROOT = Path(__file__).resolve().parent


def language_tool_ready():
    port = os.environ.get('LANGUAGETOOL_PORT', '8081')
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/v2/languages', timeout=1) as response:
            return response.status == 200
    except Exception:
        return False


def main():
    if not language_tool_ready():
        server_dir = Path(os.environ.get('LANGUAGETOOL_HOME') or (
            Path.home()/'Downloads/LanguageTool-latest-snapshot/LanguageTool-6.9-SNAPSHOT'))
        if (server_dir/'languagetool-server.jar').is_file():
            print('Запускаем LanguageTool. Первый запуск может занять около минуты.', flush=True)
            log_path = ROOT/'languagetool.log'
            with log_path.open('ab') as log:
                process = subprocess.Popen(
                    [sys.executable, str(ROOT/'language_tool.py'), '--server-dir', str(server_dir)],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline and process.poll() is None:
                if language_tool_ready():
                    break
                time.sleep(.5)
    if language_tool_ready():
        print('LanguageTool готов к проверке русского текста.', flush=True)
    else:
        print('LanguageTool пока недоступен. Сервис покажет предупреждение о резервном режиме.', flush=True)
    # ОС выбирает свободный порт после создания сервера.
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    url = f'http://127.0.0.1:{server.server_port}/'
    print(f'Корректум запущен: {url}', flush=True)
    print('Оставьте это окно открытым. Для остановки нажмите Ctrl+C.', flush=True)
    browser = threading.Timer(.5, webbrowser.open, args=(url,))
    browser.daemon = True
    browser.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('Сервис остановлен.')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
