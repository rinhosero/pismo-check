import json
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from checker import check
from report import render
from correction import correct
from annotation import annotate

ROOT=Path(__file__).parent
class Handler(BaseHTTPRequestHandler):
    def reply(self,status,kind,data):
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        files={'/':('web/index.html','text/html; charset=utf-8'),'/style.css':('web/style.css','text/css'),'/ui.js':('web/ui.js','application/javascript'),'/demo.docx':('examples/demo.docx','application/octet-stream')}
        if self.path not in files: return self.send_error(404)
        name,kind=files[self.path]
        self.reply(200,kind,(ROOT/name).read_bytes())

    def do_POST(self):
        if self.path == '/correct':
            return self.correct_file()
        if self.path not in ('/check','/annotate'): return self.send_error(404)
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<=8_000_000:
                raise ValueError('Размер файла должен быть от 1 байта до 8 МБ.')
            filename = unquote(self.headers.get('X-Filename', 'document.docx'))
            raw = self.rfile.read(size)
            if self.path == '/annotate':
                content, extension = annotate(raw, filename)
                mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if extension == 'docx' else 'text/html; charset=utf-8'
                self.reply(200, mime, content)
                return
            result=check(raw, filename)
            data=dict(result=result,html=render(result))
        except ValueError as error:
            self.reply(400,'text/plain; charset=utf-8',str(error).encode('utf-8'))
            return
        except Exception:
            self.reply(400,'text/plain; charset=utf-8','Не удалось прочитать документ. Поддерживаются DOCX, PDF и TXT до 8 МБ.'.encode())
            return
        self.reply(200,'application/json',json.dumps(data,ensure_ascii=False).encode())

    def correct_file(self):
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 12_000_000:
                raise ValueError('Слишком большой запрос исправления.')
            request = json.loads(self.rfile.read(size))
            raw = base64.b64decode(request['file'], validate=True)
            if not 0 < len(raw) <= 8_000_000:
                raise ValueError('Размер исходного файла должен быть до 8 МБ.')
            content, extension = correct(raw, request['filename'], request['choices'])
        except Exception as error:
            message = str(error) if isinstance(error, ValueError) else 'Не удалось создать исправленную копию. Повторите проверку.'
            self.reply(400, 'text/plain; charset=utf-8', message.encode('utf-8'))
            return
        mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if extension == 'docx' else 'text/plain; charset=utf-8'
        self.reply(200, mime, content)

if __name__=='__main__':
    print('Корректум • http://127.0.0.1:8000',flush=True)
    ThreadingHTTPServer(('127.0.0.1',8000),Handler).serve_forever()

