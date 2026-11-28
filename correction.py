"""Создание отдельной копии с заменами, явно выбранными пользователем."""
import io
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from checker import check
from reader import read_docx
from xml.sax.saxutils import quoteattr


def serialize_part(root, original):
    serialized = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    # Word хранит имена префиксов также в значениях mc:Ignorable.
    # ElementTree удаляет неиспользованные объявления, поэтому возвращаем
    # объявления исходного корня для совместимости расширений Office.
    declarations = []
    root_start = serialized.index(b'<', serialized.index(b'?>') + 2)
    root_end = serialized.index(b'>', root_start)
    header = serialized[root_start:root_end]
    for event, value in ET.iterparse(io.BytesIO(original), events=('start-ns', 'start')):
        if event == 'start':
            break
        prefix, uri = value
        name = ('xmlns:' + prefix) if prefix else 'xmlns'
        if (name + '=').encode() not in header:
            declarations.append(' ' + name + '=' + quoteattr(uri))
    insertion = root_end-1 if serialized[root_end-1:root_end] == b'/' else root_end
    return serialized[:insertion] + ''.join(declarations).encode('utf-8') + serialized[insertion:]


def correct(raw, filename, choices):
    # Повторно вычисляем замечания по оригиналу. Клиент передаёт только id и вариант.
    result = check(raw, filename)
    issues = {issue['id']: issue for issue in result['issues']}
    edits = {}
    if not isinstance(choices, list) or not choices:
        raise ValueError('Выберите хотя бы одно исправление.')
    seen = set()
    for choice in choices:
        if not isinstance(choice, dict):
            raise ValueError('Некорректный список исправлений.')
        issue = issues.get(choice.get('id'))
        replacement = choice.get('replacement')
        if (not issue or issue['id'] in seen or issue['confidence'] != 'Ошибка'
                or replacement not in issue['suggestions']):
            raise ValueError('Исправление устарело или не входит в предложенные варианты. Повторите проверку.')
        seen.add(issue['id'])
        edits.setdefault(issue['block_id'], []).append((issue, replacement))
    blocks = {block['id']: block for block in result['blocks']}
    for block_id, changes in edits.items():
        previous_end = -1
        previous_start = -1
        for issue, _ in sorted(changes, key=lambda change: change[0]['start']):
            if issue['start'] < previous_end or issue['start'] == previous_start:
                raise ValueError('Выбранные исправления пересекаются. Выберите один вариант.')
            if blocks[block_id]['text'][issue['start']:issue['end']] != issue['original']:
                raise ValueError('Текст изменился. Повторите проверку.')
            previous_end = issue['end']
            previous_start = issue['start']
    extension = filename.rsplit('.', 1)[-1].lower()
    if extension == 'docx':
        return correct_docx(raw, edits), 'docx'
    if extension == 'txt':
        # Сохраняем кодировку, пустые строки и исходные переводы строк.
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            encoding = 'utf-16-le' if raw[:2] == b'\xff\xfe' else 'utf-16-be'
            prefix, content = raw[:2], raw[2:]
        elif raw.startswith(b'\xef\xbb\xbf'):
            encoding, prefix, content = 'utf-8', raw[:3], raw[3:]
        else:
            prefix, content = b'', raw
            try:
                raw.decode('utf-8')
                encoding = 'utf-8'
            except UnicodeError:
                encoding = 'cp1251'
        lines = content.decode(encoding).splitlines(keepends=True)
        for number, line in enumerate(lines, 1):
            for issue, replacement in sorted(edits.get(f'b{number}', []), key=lambda change: change[0]['start'], reverse=True):
                line = line[:issue['start']] + replacement + line[issue['end']:]
            lines[number-1] = line
        return prefix + ''.join(lines).encode(encoding), 'txt'
    # Для PDF выдаём исправленный извлечённый текст с явной маркировкой в интерфейсе.
    texts = []
    for block in result['blocks']:
        text = block['text']
        for issue, replacement in sorted(edits.get(block['id'], []), key=lambda change: change[0]['start'], reverse=True):
            text = text[:issue['start']] + replacement + text[issue['end']:]
        texts.append(text)
    return '\n\n'.join(texts).encode('utf-8'), 'txt'


def correct_docx(raw, edits):
    roots = {}
    applied = set()
    def update(block, part, root, text_nodes):
        changes = edits.get(block['id'], [])
        if not changes:
            return
        roots[part] = root
        applied.add(block['id'])
        for issue, replacement in sorted(changes, key=lambda change: change[0]['start'], reverse=True):
            start, end = issue['start'], issue['end']
            if start == end:
                insertion = next(((node, left) for node, left, right in text_nodes
                                  if left <= start <= right), None)
                if insertion is None:
                    raise ValueError('Не найден фрагмент Word для вставки.')
                node, left = insertion
                position = start-left
                node.text = (node.text or '')[:position] + replacement + (node.text or '')[position:]
                node.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                continue
            targets = [(node, left, right) for node, left, right in text_nodes if left < end and right > start]
            covered = sum(min(end, right) - max(start, left) for _, left, right in targets)
            if covered != end-start:
                raise ValueError('Замена пересекает разрыв строки или табуляцию. Исправьте этот фрагмент вручную.')
            # Записываем замену в первый затронутый фрагмент Word, сохраняя остальные стили.
            for index, (node, left, right) in enumerate(targets):
                a, b = max(0, start-left), min(right-left, end-left)
                node.text = (node.text or '')[:a] + (replacement if index == 0 else '') + (node.text or '')[b:]
                node.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    read_docx(raw, on_block=update)
    if applied != set(edits):
        raise ValueError('Не найдены блоки для исправления.')
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(output, 'w') as target:
        removed_parts, relationships = comment_parts(source)
        target.comment = source.comment
        for item in source.infolist():
            if item.filename in removed_parts:
                continue
            original = source.read(item)
            root = roots.get(item.filename)
            changed = root is not None
            if item.filename in relationships:
                root = relationships[item.filename]
                for relationship in list(root):
                    if (is_comment_relationship(relationship)
                            or relationship_target(item.filename, relationship) in removed_parts):
                        root.remove(relationship)
                        changed = True
            elif item.filename == '[Content_Types].xml':
                root = ET.fromstring(original)
                for entry in list(root):
                    if unquote(entry.get('PartName', '')).lstrip('/') in removed_parts:
                        root.remove(entry)
                        changed = True
            elif item.filename.startswith('word/') and item.filename.endswith('.xml'):
                if root is None:
                    root = ET.fromstring(original)
                # Удаляем якоря также в колонтитулах, сносках и текстовых полях.
                # Сам текст внутри диапазона комментария сохраняется.
                markers = {
                    '{'+namespace+'}'+tag
                    for namespace in (
                        'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
                        'http://purl.oclc.org/ooxml/wordprocessingml/main')
                    for tag in ('commentRangeStart', 'commentRangeEnd', 'commentReference')
                }
                for parent in root.iter():
                    for child in list(parent):
                        if child.tag in markers:
                            parent.remove(child)
                            changed = True
            content = serialize_part(root, original) if changed else original
            target.writestr(item, content)
    return output.getvalue()


def is_comment_relationship(relationship):
    # Классические примечания и дополнительные части современных обсуждений Word.
    return relationship.get('Type', '').rsplit('/', 1)[-1] in {
        'comments', 'commentsExtended', 'commentsIds', 'commentsExtensible', 'people', 'person'
    }


def relationship_target(name, relationship):
    if relationship.get('TargetMode') == 'External':
        return None
    path = unquote(relationship.get('Target', ''))
    if path.startswith('/'):
        return posixpath.normpath(path).lstrip('/')
    # word/_rels/document.xml.rels задаёт пути относительно word/.
    directory = posixpath.dirname(posixpath.dirname(name))
    return posixpath.normpath(posixpath.join(directory, path))


def comment_parts(archive):
    removed = set()
    relationships = {}
    for name in archive.namelist():
        if name.endswith('.rels'):
            root = ET.fromstring(archive.read(name))
            relationships[name] = root
            for relationship in root:
                if is_comment_relationship(relationship):
                    target = relationship_target(name, relationship)
                    if target:
                        removed.add(target)
    # Удаляем также осиротевшие части, оставшиеся после редактирования в Word.
    types = ET.fromstring(archive.read('[Content_Types].xml'))
    for entry in types:
        content_type = entry.get('ContentType', '').lower()
        if any(token in content_type for token in (
                'wordprocessingml.comments+', 'ms-word.comment', 'ms-word.people+', 'ms-word.person+')):
            removed.add(unquote(entry.get('PartName', '')).lstrip('/'))
    for name in archive.namelist():
        if name.startswith('word/') and posixpath.basename(name).lower() in {
                'comments.xml', 'commentsextended.xml', 'commentsids.xml',
                'commentsextensible.xml', 'people.xml', 'person.xml'}:
            removed.add(name)
    for name in tuple(removed):
        removed.add(posixpath.join(posixpath.dirname(name), '_rels', posixpath.basename(name)+'.rels'))
    return removed, relationships
