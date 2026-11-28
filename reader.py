import io
import zipfile
import xml.etree.ElementTree as ET

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

def read(raw, filename='document.docx'):
    extension = filename.rsplit('.', 1)[-1].lower()
    if extension == 'txt':
        return read_txt(raw)
    if extension == 'pdf':
        return read_pdf(raw)
    if extension != 'docx':
        raise ValueError('Выберите DOCX, PDF или TXT.')
    return read_docx(raw)


def read_txt(raw):
    warnings = []
    try:
        encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        text = raw.decode(encoding)
    except UnicodeError:
        try:
            text = raw.decode('cp1251')
        except UnicodeError as error:
            raise ValueError('Не удалось определить кодировку TXT. Сохраните файл в UTF-8.') from error
        warnings.append('TXT прочитан в Windows-1251. Если текст искажён, сохраните файл в UTF-8.')
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        raise ValueError('Файл содержит двоичные данные. Выберите текстовый TXT.')
    if not text.strip():
        raise ValueError('В файле нет текста для проверки.')
    if len(text) > 250_000:
        raise ValueError('Слишком много текста. Допускается до 250 000 символов.')
    # splitlines сохраняет содержимое строк. Координаты считаются внутри строки.
    blocks = [dict(id=f'b{number}', label=f'Строка {number}', text=line)
              for number, line in enumerate(text.splitlines(), 1) if line.strip()]
    return blocks, warnings


def read_pdf(raw):
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise ValueError('Для PDF установите зависимости командой python -m pip install -r requirements.txt.') from error
    try:
        pdf = PdfReader(io.BytesIO(raw), strict=True)
        if pdf.is_encrypted:
            raise ValueError('PDF защищён паролем. Загрузите копию без защиты.')
        if len(pdf.pages) > 100:
            raise ValueError('PDF содержит больше 100 страниц.')
        blocks, warnings = [], ['PDF проверяется по извлечённому тексту. Порядок текста и переносы могут отличаться от страницы.']
        total = 0
        for number, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ''
            total += len(text)
            if total > 250_000:
                raise ValueError('Слишком много текста. Допускается до 250 000 символов.')
            if text.strip():
                blocks.append(dict(id=f'p{number}', label=f'Страница {number}', text=text))
            else:
                warnings.append(f'Страница {number} без текстового слоя пропущена. Для сканов требуется OCR.')
        if not blocks:
            raise ValueError('В PDF нет доступного текста. Для скана сначала выполните распознавание OCR.')
        return blocks, warnings
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('Не удалось прочитать PDF. Проверьте, что файл открывается в программе просмотра.') from error


def read_docx(raw, on_block=None):
    blocks, warnings = [], []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist()) > 2000 or sum(i.file_size for i in z.infolist()) > 32_000_000:
            raise ValueError('Слишком большой документ')
        names = z.namelist()
        parts = ['word/document.xml'] + sorted(n for n in names if n.startswith(('word/header','word/footer')) and n.endswith('.xml'))
        if any(n.startswith(('word/media/', 'word/footnotes','word/endnotes','word/comments','word/embeddings/')) for n in names):
            warnings.append('Изображения, вложения, сноски и комментарии не проверяются.')
        for part in parts:
            root = ET.fromstring(z.read(part))
            if part == parts[0] and root.find(W+'body') is None:
                raise ValueError('Не найден основной текст DOCX')
            def walk(node, table=False):
                if node.tag == W+'p':
                    chunks = []
                    text_nodes = []
                    def collect(el):
                        if el.tag in {W+'drawing', W+'pict', W+'del', W+'object', W+'txbxContent'}:
                            warnings.append('Пропущены графика, объект или удалённый текст.')
                            return
                        if el.tag == W+'t':
                            start = sum(map(len, chunks))
                            chunks.append(el.text or '')
                            text_nodes.append((el, start, start + len(el.text or '')))
                        if el.tag == W+'tab': chunks.append('\t')
                        if el.tag in (W+'br', W+'cr'): chunks.append('\n')
                        for child in el: collect(child)
                    collect(node)
                    if chunks:
                        kind = 'Таблица' if table else 'Абзац' if part == parts[0] else 'Колонтитул'
                        blocks.append(dict(id=f'b{len(blocks)+1}', label=kind, text=''.join(chunks)))
                        if on_block:
                            on_block(blocks[-1], part, root, text_nodes)
                else:
                    if node.tag == W+'altChunk': warnings.append('Встроенная часть пропущена.')
                    for child in node: walk(child, table or node.tag == W+'tbl')
            walk(root)
    return blocks, list(dict.fromkeys(warnings))
