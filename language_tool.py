"""Адаптер локального HTTP API LanguageTool, русский язык."""
import json
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class LanguageToolError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def codepoint_offset(text, offset):
    # LanguageTool использует позиции Java UTF-16, результат сервиса — Unicode.
    units = 0
    for index, char in enumerate(text):
        if units == offset:
            return index
        units += 2 if ord(char) > 0xFFFF else 1
    if units == offset:
        return len(text)
    raise LanguageToolError('LanguageTool вернул некорректные координаты.')


def check_blocks(blocks):
    port = os.environ.get('LANGUAGETOOL_PORT', '8081')
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise LanguageToolError('Некорректный LANGUAGETOOL_PORT.')
    url = f'http://127.0.0.1:{port}/v2/check'
    opener = build_opener(ProxyHandler({}), NoRedirect())
    found, warnings = {}, []
    deadline = time.monotonic() + 60
    for block in blocks:
        text, cursor = block['text'], 0
        found[block['id']] = []
        while cursor < len(text):
            end = min(cursor + 10000, len(text))
            if end < len(text):
                split = text.rfind(' ', cursor + 7500, end)
                if split != -1:
                    end = split + 1
                warnings.append('Длинный блок разделён для LanguageTool. Проверка связей между частями ограничена.')
            fragment = text[cursor:end]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LanguageToolError('Превышено время проверки LanguageTool.')
            request = Request(url, data=urlencode({'text':fragment, 'language':'ru'}).encode(),
                              headers={'Content-Type':'application/x-www-form-urlencoded'})
            try:
                with opener.open(request, timeout=min(15, remaining)) as response:
                    payload = response.read(8_000_001)
                    if len(payload) > 8_000_000:
                        raise ValueError('Большой ответ')
                    data = json.loads(payload)
                if data.get('warnings', {}).get('incompleteResults'):
                    raise ValueError('Неполный ответ')
                matches = data['matches']
                if not isinstance(matches, list):
                    raise ValueError('Неверный ответ')
                for match in matches:
                    offset, length = match['offset'], match['length']
                    if not isinstance(offset, int) or not isinstance(length, int) or offset < 0 or length < 0:
                        raise ValueError('Неверные координаты')
                    start = codepoint_offset(fragment, offset)
                    stop = codepoint_offset(fragment, offset + length)
                    rule = match.get('rule', {})
                    kind = rule.get('issueType', '')
                    category = rule.get('category', {}).get('id', '')
                    label = 'Грамматика'
                    if kind == 'misspelling':
                        label = 'Орфография'
                    elif category in ('PUNCTUATION', 'TYPOGRAPHY') or kind == 'typographical':
                        label = 'Пунктуация и оформление'
                    elif kind in ('style', 'register'):
                        label = 'Стиль'
                    suggestions = list(dict.fromkeys(r['value'] for r in match.get('replacements', []) if isinstance(r.get('value'), str)))
                    found[block['id']].append(dict(start=cursor+start, end=cursor+stop,
                        suggestions=suggestions[:10], category=label,
                        reason=match.get('message', 'Проверьте фрагмент.'), manual=label=='Стиль',
                        source='LanguageTool · ' + rule.get('id', 'ru')))
            except LanguageToolError:
                raise
            except Exception as error:
                raise LanguageToolError('Локальный LanguageTool недоступен или вернул ошибку. Запустите сервер на порту ' + port + '.') from error
            cursor = end
    return found, list(dict.fromkeys(warnings))


def main():
    import argparse
    from pathlib import Path
    import shutil
    import subprocess
    parser = argparse.ArgumentParser(description='Запуск локального сервера LanguageTool')
    parser.add_argument('--server-dir', type=Path, default=os.environ.get('LANGUAGETOOL_HOME'),
                        help='Папка с languagetool-server.jar')
    parser.add_argument('--java', help='Путь к java.exe')
    args = parser.parse_args()
    if args.server_dir is None or not (args.server_dir/'languagetool-server.jar').is_file():
        parser.error('Укажите --server-dir с распакованной серверной папкой LanguageTool.')
    java = args.java or shutil.which('java')
    if not java and os.environ.get('JAVA_HOME'):
        java = str(Path(os.environ['JAVA_HOME'])/'bin/java.exe')
    if not java:
        bundled = Path('C:/python/PyCharm 2025.2.4/jbr/bin/java.exe')
        if bundled.is_file():
            java = str(bundled)
    if not java:
        parser.error('Java не найдена. Укажите --java с путём к java.exe.')
    port = os.environ.get('LANGUAGETOOL_PORT', '8081')
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        parser.error('Некорректный LANGUAGETOOL_PORT.')
    command = [java, '-cp', 'languagetool-server.jar',
               'org.languagetool.server.HTTPServer', '--port', port]
    print('Запускаем локальный LanguageTool. Оставьте этот терминал открытым.', flush=True)
    try:
        subprocess.run(command, cwd=args.server_dir.resolve(), check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, 'Не удалось запустить LanguageTool: ' + str(error) + '\n')


if __name__ == '__main__':
    main()
