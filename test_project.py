import hashlib
import io
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
from checker import check
from report import render
from unittest.mock import MagicMock

ROOT=Path(__file__).parent


class LanguageToolTests(unittest.TestCase):
    def response(self, matches):
        import json
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {'matches':matches, 'warnings':{'incompleteResults':False}}).encode()
        return opener

    def test_russian_request_and_utf16_offsets(self):
        from language_tool import check_blocks
        from urllib.parse import parse_qs
        text = '😀 Готовим отччёт.'
        start = text.index('отччёт')
        matches = [dict(offset=start+1, length=6, message='Опечатка',
            replacements=[dict(value='отчёт')],
            rule=dict(id='RU_TEST', issueType='misspelling'))]
        opener = self.response(matches)
        with patch('language_tool.build_opener', return_value=opener):
            result, _ = check_blocks([dict(id='b1', text=text), dict(id='b2',text=text)])
        self.assertEqual(result['b1'][0]['start'], start)
        self.assertEqual(result['b2'][0]['end'], start+6)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:8081/v2/check')
        self.assertEqual(parse_qs(request.data.decode())['language'], ['ru'])

    def test_success_does_not_use_training_typo_list(self):
        with patch('language_tool.build_opener', return_value=self.response([])):
            result = check('Готовим отччёт.'.encode(), 'letter.txt')
        self.assertEqual(result['issues'], [])
        self.assertFalse(result['warnings'])

    def test_reference_spelling_not_duplicated(self):
        text = 'ООО «Северный архиф»'
        match = dict(offset=text.index('архиф'), length=5, message='Опечатка',
            replacements=[dict(value='архив')], rule=dict(id='RU_TEST',issueType='misspelling'))
        with patch('language_tool.build_opener', return_value=self.response([match])):
            result = check(text.encode(), 'letter.txt')
        self.assertEqual([i['category'] for i in result['issues']], ['Организация'])

    def test_insertion_can_be_downloaded_as_docx(self):
        from correction import correct
        text = 'Здравствуйте коллеги.'
        position = text.index(' ')
        match = dict(offset=position,length=0,message='Поставьте запятую',
                     replacements=[dict(value=',')], rule=dict(id='RU_COMMA',issueType='grammar'))
        raw = document(paragraph(text))
        with patch('language_tool.build_opener', return_value=self.response([match])):
            issue = check(raw)['issues'][0]
            self.assertEqual(issue['original'], '')
            updated, _ = correct(raw, 'letter.docx', [dict(id=issue['id'], replacement=',')])
        from reader import read
        self.assertEqual(read(updated)[0][0]['text'], 'Здравствуйте, коллеги.')

    def test_failure_is_visible(self):
        opener = MagicMock()
        opener.open.side_effect = OSError('connection refused')
        with patch('language_tool.build_opener', return_value=opener):
            result = check('Готовим отччёт.'.encode(), 'letter.txt')
        self.assertEqual(len(result['issues']), 1)
        self.assertTrue(any('LanguageTool не выполнил' in w for w in result['warnings']))

    def test_invalid_utf16_boundary(self):
        from language_tool import codepoint_offset, LanguageToolError
        with self.assertRaises(LanguageToolError):
            codepoint_offset('😀 слово', 1)
def paragraph(*runs):
    return '<w:p>'+''.join('<w:r><w:t xml:space="preserve">'+escape(t)+'</w:t></w:r>' for t in runs)+'</w:p>'

def document(body):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+body+'</w:body></w:document>')
    return buf.getvalue()

def demo():
    phrase=paragraph('Готовим отч','чёт.')
    return document(paragraph('Директор: Алла Соколова')+paragraph('ООО «Северный архиф»')+paragraph('Уважаемые коллеги!')+paragraph('Просим подтвердить встречу в Екатеринбурке.')+phrase+'<w:tbl><w:tblGrid><w:gridCol w:w="5000"/></w:tblGrid><w:tr><w:tc>'+phrase+'</w:tc></w:tr></w:tbl>'+paragraph('Исполнитель: Анна Соколва'))

@patch('checker.check_blocks',side_effect=__import__('language_tool').LanguageToolError('Тестовый резервный режим'))
class Checks(unittest.TestCase):
    def test_annotated_docx_preserves_original_text_and_hash(self,_):
        from annotation import annotate
        from reader import read
        raw=demo()
        digest=hashlib.sha256(raw).digest()
        updated,extension=annotate(raw,'letter.docx')
        self.assertEqual(extension,'docx')
        self.assertEqual(read(updated)[0],read(raw)[0])
        self.assertEqual(hashlib.sha256(raw).digest(),digest)
        import xml.etree.ElementTree as ET
        w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        with zipfile.ZipFile(io.BytesIO(updated)) as archive:
            root=ET.fromstring(archive.read('word/document.xml'))
            shaded=[r for r in root.iter(w+'r') if r.find(w+'rPr/'+w+'shd') is not None]
            self.assertTrue(shaded)
            highlighted=''.join(''.join(t.text or '' for t in r.iter(w+'t')) for r in shaded)
            self.assertEqual(highlighted.count('отччёт'),2)
            self.assertNotIn('word/comments.xml',archive.namelist())

    def test_highlighting_keeps_run_styles_and_unicode(self,_):
        from annotation import annotate
        from reader import read
        import xml.etree.ElementTree as ET
        w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        raw=document('<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>😀 Готовим отч</w:t></w:r>'
                     '<w:r><w:rPr><w:i/></w:rPr><w:t>чёт. Конец.</w:t></w:r></w:p>')
        updated,_=annotate(raw,'letter.docx')
        self.assertEqual(read(updated)[0][0]['text'],'😀 Готовим отччёт. Конец.')
        with zipfile.ZipFile(io.BytesIO(updated)) as archive:
            root=ET.fromstring(archive.read('word/document.xml'))
            highlighted=[r for r in root.iter(w+'r') if r.find(w+'rPr/'+w+'shd') is not None]
            self.assertEqual(''.join(''.join(t.text or '' for t in r.iter(w+'t')) for r in highlighted),'отччёт')
            self.assertIsNotNone(highlighted[0].find(w+'rPr/'+w+'b'))
            self.assertIsNotNone(highlighted[1].find(w+'rPr/'+w+'i'))

    def test_annotated_html_for_txt_and_pdf(self,_):
        from annotation import annotate
        for name,raw in [('letter.txt','Готовим отччёт.'.encode()),('letter.pdf',(ROOT/'examples/demo.pdf').read_bytes())]:
            content,extension=annotate(raw,name)
            self.assertEqual(extension,'html')
            html=content.decode('utf-8')
            self.assertIn('отччёт',html)
            self.assertIn('background:#FFE3E1',html)
            self.assertIn('отчёт',html)

    def test_insertion_highlight_does_not_insert_text(self,_):
        from annotation import highlight_docx
        from reader import read
        raw=document(paragraph('Здравствуйте коллеги.'))
        blocks=read(raw)[0]
        updated=highlight_docx(raw,dict(blocks=blocks,issues=[
            dict(block_id=blocks[0]['id'],start=12,end=12,category='Грамматика')]))
        self.assertEqual(read(updated)[0],blocks)

    def test_http_annotation(self,_):
        from app import Handler
        from reader import read
        from unittest.mock import Mock
        raw=demo()
        handler=object.__new__(Handler)
        handler.path='/annotate'
        handler.headers={'Content-Length':str(len(raw)),'X-Filename':'letter.docx'}
        handler.rfile=io.BytesIO(raw)
        handler.reply=Mock()
        handler.do_POST()
        status,mime,content=handler.reply.call_args.args
        self.assertEqual(status,200)
        self.assertIn('wordprocessingml',mime)
        self.assertEqual(read(content)[0],read(raw)[0])

    def test_namespace_serialization_for_empty_relationships(self,_):
        import xml.etree.ElementTree as ET
        from correction import serialize_part
        original = b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="comment"/></Relationships>'
        root = ET.fromstring(original)
        root.remove(root[0])
        serialized = serialize_part(root, original)
        self.assertEqual(len(ET.fromstring(serialized)), 0)

    def test_corrected_docx_removes_all_comment_parts_and_anchors(self,_):
        import xml.etree.ElementTree as ET
        from correction import correct
        w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        anchors = '<w:commentRangeStart w:id="0"/>' + paragraph('Готовим отччёт.') + '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r>'
        base = document(anchors + '<w:tbl><w:tr><w:tc>' + anchors + '</w:tc></w:tr></w:tbl>')
        buffer = io.BytesIO()
        relationship_ns = 'http://schemas.openxmlformats.org/package/2006/relationships'
        main_relationships = ('<Relationships xmlns="'+relationship_ns+'">'
            '<Relationship Id="comments" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="annotations/note%20data.xml"/>'
            '<Relationship Id="extended" Type="http://schemas.microsoft.com/office/2011/relationships/commentsExtended" Target="commentsExtended.xml"/>'
            '<Relationship Id="people" Type="http://schemas.microsoft.com/office/2011/relationships/people" Target="people.xml"/>'
            '<Relationship Id="header" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
            '<Relationship Id="link" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.org" TargetMode="External"/>'
            '</Relationships>')
        comment_files = {
            'word/annotations/note data.xml': ('application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml', '<w:comments xmlns:w="'+w[1:-1]+'"><w:comment w:id="0" w:author="Разметка">'+paragraph('SECRET_ANNOTATION')+'</w:comment></w:comments>'),
            'word/commentsExtended.xml': ('application/vnd.ms-word.commentsExtended+xml', '<extended/>'),
            'word/commentsIds.xml': ('application/vnd.ms-word.commentsIds+xml', '<ids/>'),
            'word/commentsExtensible.xml': ('application/vnd.ms-word.commentsExtensible+xml', '<extensible/>'),
            'word/people.xml': ('application/vnd.ms-word.people+xml', '<people/>'),
        }
        with zipfile.ZipFile(io.BytesIO(base)) as source, zipfile.ZipFile(buffer, 'w') as target:
            for item in source.infolist():
                content = source.read(item)
                if item.filename == '[Content_Types].xml':
                    types = ET.fromstring(content)
                    for name, (content_type, _) in comment_files.items():
                        ET.SubElement(types, '{http://schemas.openxmlformats.org/package/2006/content-types}Override',
                                      PartName='/'+name, ContentType=content_type)
                    content = ET.tostring(types)
                target.writestr(item, content)
            for name, (_, content) in comment_files.items():
                target.writestr(name, content)
            target.writestr('word/annotations/_rels/note data.xml.rels', '<Relationships xmlns="'+relationship_ns+'"/>')
            target.writestr('word/_rels/document.xml.rels', main_relationships)
            target.writestr('word/header1.xml', '<w:hdr xmlns:w="'+w[1:-1]+'">'+anchors+'</w:hdr>')
            target.writestr('word/footnotes.xml', '<w:footnotes xmlns:w="'+w[1:-1]+'">'+anchors+'</w:footnotes>')
            target.writestr('word/media/image.png', b'untouched-image')
        raw = buffer.getvalue()
        digest = hashlib.sha256(raw).digest()
        issues = check(raw)['issues']
        choices = [dict(id=i['id'],replacement='отчёт') for i in issues if i['original']=='отччёт']
        updated, extension = correct(raw, 'annotated.docx', choices)
        self.assertEqual(extension, 'docx')
        self.assertEqual(hashlib.sha256(raw).digest(), digest)
        self.assertFalse(check(updated)['issues'])
        with zipfile.ZipFile(io.BytesIO(updated)) as result:
            self.assertFalse(set(comment_files) & set(result.namelist()))
            self.assertNotIn('word/annotations/_rels/note data.xml.rels', result.namelist())
            for name in result.namelist():
                if name.endswith('.xml'):
                    tree = ET.fromstring(result.read(name))
                    self.assertFalse(any(node.tag in {w+'commentRangeStart',w+'commentRangeEnd',w+'commentReference'} for node in tree.iter()))
                    self.assertNotIn(b'SECRET_ANNOTATION',result.read(name))
            types = ET.fromstring(result.read('[Content_Types].xml'))
            self.assertFalse(any('comment' in e.get('ContentType','').lower() or 'people' in e.get('ContentType','').lower() for e in types))
            relationships = ET.fromstring(result.read('word/_rels/document.xml.rels'))
            self.assertEqual({r.get('Id') for r in relationships}, {'header','link'})
            self.assertEqual(result.read('word/media/image.png'), b'untouched-image')

    def test_clean_copy_without_replacements_keeps_text(self,_):
        from correction import correct_docx
        from reader import read
        raw = document(paragraph('Абзац с пробелами.') + paragraph('Второй абзац.'))
        updated = correct_docx(raw, {})
        self.assertEqual(read(raw)[0], read(updated)[0])

    def test_correction_preserves_word_formatting_and_extensions(self,_):
        from correction import correct
        import xml.etree.ElementTree as ET
        body = ('<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>😀 отч</w:t></w:r>'
                '<w:r><w:rPr><w:i/></w:rPr><w:t>чёт и отччёт.</w:t></w:r></w:p>')
        original = document(body)
        modified = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(modified, 'w') as target:
            for item in source.infolist():
                content = source.read(item)
                if item.filename == 'word/document.xml':
                    content = content.replace(b'<w:document ', b'<w:document xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" mc:Ignorable="w14" ')
                target.writestr(item, content)
        raw = modified.getvalue()
        choices = [dict(id=i['id'], replacement=i['suggestions'][0]) for i in check(raw)['issues']]
        updated, _ = correct(raw, 'demo.docx', choices)
        self.assertFalse(check(updated)['issues'])
        with zipfile.ZipFile(io.BytesIO(updated)) as archive:
            xml = archive.read('word/document.xml')
            root = ET.fromstring(xml)
            namespace = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            self.assertIsNotNone(root.find('.//' + namespace + 'b'))
            self.assertIsNotNone(root.find('.//' + namespace + 'i'))
            self.assertIn(b'xmlns:w14=', xml)
        self.assertEqual(check(updated)['blocks'][0]['text'], '😀 отчёт и отчёт.')
    def test_correct_docx_runs_table_and_original(self,_):
        from correction import correct
        raw = demo()
        digest = hashlib.sha256(raw).digest()
        result = check(raw)
        choices = [dict(id=i['id'], replacement=i['suggestions'][0]) for i in result['issues'] if i['suggestions']]
        updated, extension = correct(raw, 'demo.docx', choices)
        self.assertEqual(extension, 'docx')
        self.assertEqual(digest, hashlib.sha256(raw).digest())
        self.assertEqual([i['category'] for i in check(updated)['issues']], ['Должность'])
        with zipfile.ZipFile(io.BytesIO(raw)) as before, zipfile.ZipFile(io.BytesIO(updated)) as after:
            self.assertEqual(before.namelist(), after.namelist())
            self.assertEqual(before.read('[Content_Types].xml'), after.read('[Content_Types].xml'))
    def test_correct_only_selected_occurrence(self,_):
        from correction import correct
        raw = demo()
        issues = [i for i in check(raw)['issues'] if i['original'] == 'отччёт']
        updated, _ = correct(raw, 'demo.docx', [dict(id=issues[1]['id'], replacement='отчёт')])
        remaining = [i for i in check(updated)['issues'] if i['original'] == 'отччёт']
        self.assertEqual([i['block_id'] for i in remaining], [issues[0]['block_id']])
    def test_correct_txt_encoding_and_newlines(self,_):
        from correction import correct
        for encoding in ('utf-8', 'utf-8-sig', 'utf-16', 'utf-16-be', 'cp1251'):
            text = 'Готовим отччёт.\r\n\r\nГотовим отччёт.\n'
            # UTF-16 BE требует BOM для определения кодировки.
            prefix = b'\xfe\xff' if encoding == 'utf-16-be' else b''
            raw = prefix + text.encode(encoding)
            issue = check(raw, 'demo.txt')['issues'][0]
            updated, _ = correct(raw, 'demo.txt', [dict(id=issue['id'], replacement='отчёт')])
            self.assertEqual(updated, prefix + text.replace('отччёт', 'отчёт', 1).encode(encoding))
    def test_correction_rejects_invalid_choices(self,_):
        from correction import correct
        raw = demo()
        issues = check(raw)['issues']
        for choices in ([], [dict(id='missing', replacement='x')],
                        [dict(id=issues[0]['id'], replacement='x')],
                        [dict(id=issues[1]['id'], replacement='x')]):
            with self.assertRaises(ValueError):
                correct(raw, 'demo.docx', choices)
    def test_pdf_corrected_text(self,_):
        from correction import correct
        raw = (ROOT/'examples/demo.pdf').read_bytes()
        issue = check(raw, 'demo.pdf')['issues'][0]
        updated, extension = correct(raw, 'demo.pdf', [dict(id=issue['id'], replacement='отчёт')])
        self.assertEqual(extension, 'txt')
        self.assertIn('Готовим отчёт.', updated.decode('utf-8'))
    def test_http_correction(self,_):
        import base64
        import json
        from app import Handler
        from unittest.mock import Mock
        raw = demo()
        issue = next(i for i in check(raw)['issues'] if i['suggestions'])
        request = json.dumps(dict(file=base64.b64encode(raw).decode(), filename='demo.docx',
            choices=[dict(id=issue['id'], replacement=issue['suggestions'][0])])).encode()
        handler = object.__new__(Handler)
        handler.path = '/correct'
        handler.headers = {'Content-Length':str(len(request))}
        handler.rfile = io.BytesIO(request)
        handler.reply = Mock()
        handler.do_POST()
        status, mime, body = handler.reply.call_args.args
        self.assertEqual(status, 200)
        self.assertIn('wordprocessingml', mime)
        self.assertEqual(len(check(body)['issues']), 5)
    def test_txt_encodings(self,_):
        for encoding in ('utf-8', 'utf-8-sig', 'utf-16', 'cp1251'):
            raw = 'Готовим отччёт.\r\nГотовим отччёт.'.encode(encoding)
            result = check(raw, 'письмо.TXT')
            self.assertEqual(len(result['issues']), 2)
            self.assertEqual([i['start'] for i in result['issues']], [8, 8])
            self.assertNotEqual(result['issues'][0]['block_id'], result['issues'][1]['block_id'])
    def test_invalid_txt(self,_):
        for raw in (b'', b'\x00binary'):
            with self.assertRaises(ValueError):
                check(raw, 'letter.txt')
        with self.assertRaises(ValueError):
            check(b'anything', 'letter.exe')
    def test_pdf(self,_):
        raw = (ROOT/'examples/demo.pdf').read_bytes()
        before = hashlib.sha256(raw).digest()
        result = check(raw, 'demo.pdf')
        self.assertEqual(len(result['issues']), 1)
        issue = result['issues'][0]
        self.assertEqual(issue['original'], 'отччёт')
        self.assertEqual(issue['block_id'], 'p1')
        self.assertEqual(before, hashlib.sha256((ROOT/'examples/demo.pdf').read_bytes()).digest())
    def test_pdf_empty_encrypted_and_corrupt(self,_):
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        for encrypted in (False, True):
            if encrypted:
                writer.encrypt('password')
            stream = io.BytesIO()
            writer.write(stream)
            with self.assertRaises(ValueError):
                check(stream.getvalue(), 'scan.pdf')
        with self.assertRaises(ValueError):
            check(b'%PDF-broken', 'broken.pdf')
    def test_http_txt(self,_):
        from app import Handler
        from unittest.mock import Mock
        from urllib.parse import quote
        import json
        raw = 'Готовим отччёт.'.encode('utf-8')
        handler = object.__new__(Handler)
        handler.path = '/check'
        handler.headers = {'Content-Length': str(len(raw)), 'X-Filename': quote('письмо.txt')}
        handler.rfile = io.BytesIO(raw)
        handler.reply = Mock()
        handler.do_POST()
        status, _, body = handler.reply.call_args.args
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result['result']['issues'][0]['start'], 8)
        self.assertIn('<mark', result['html'])
    def test_clean(self,_):
        self.assertEqual(check(document(paragraph('Анне Соколовой в Екатеринбурге.')))['issues'],[])
    def test_demo(self,_):
        path=ROOT/'examples/demo.docx'
        before=hashlib.sha256(path.read_bytes()).digest()
        r=check(path.read_bytes())
        self.assertEqual(before,hashlib.sha256(path.read_bytes()).digest())
        self.assertEqual(len(r['issues']),6)
        self.assertEqual(len({i['category'] for i in r['issues']}),5)
        copies=[i for i in r['issues'] if i['original']=='отччёт']
        self.assertEqual([(i['start'],i['end'],i['suggestions']) for i in copies],[(8,14,['отчёт'])]*2)
        self.assertNotEqual(copies[0]['block_id'],copies[1]['block_id'])
        for i in copies:self.assertIn(f'<mark id="{i["id"]}">',render(r))
    def test_ambiguity(self,_):
        r=check(document(paragraph('А.Соколова')))
        self.assertEqual(r['issues'][0]['confidence'],'Проверить вручную')
    def test_separate(self,_):
        self.assertFalse(check(document(paragraph('Директор:')+paragraph('Алла Соколова')))['issues'])
    def test_unicode(self,_):
        r=check(document(paragraph('😀 отччёт')))
        self.assertEqual(r['issues'][0]['start'],2)
        self.assertTrue(r['warnings'])
    def test_invalid(self,_):
        for raw in (b'PK',b'%PDF'):
            with self.assertRaises(zipfile.BadZipFile):check(raw)
