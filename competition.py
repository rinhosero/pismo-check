"""Конкурсная копия: исходный текст + собственные JSON-комментарии оценщика."""
from copy import deepcopy
import io
import json
from pathlib import PurePosixPath
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

from annotation import highlight_docx, styled_run
from checker import check
from correction import serialize_part
from reader import read_docx, W

REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT = 'http://schemas.openxmlformats.org/package/2006/content-types'
COMMENTS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments'
DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def export_docx(raw, result=None):
    result = result if result is not None else check(raw)
    blocks = {b['id']:b['text'] for b in result['blocks']}
    # Ручная сверка и ошибки без надёжной замены не превращаются в ложные
    # удаления: у оценщика replace="" означает удаление, а не неизвестную замену.
    grouped = {}
    for issue in result['issues']:
        a,z = issue['start'],issue['end']
        if blocks[issue['block_id']][a:z] != issue['original']:
            raise ValueError('Неверные координаты конкурсной разметки.')
        if issue['confidence']=='Ошибка' and len(issue['suggestions'])==1:
            grouped.setdefault(issue['block_id'],[]).append(issue)
    for issues in grouped.values():
        issues.sort(key=lambda i:(i['start'],i['end']))
        for left,right in zip(issues,issues[1:]):
            if right['start'] < left['end'] or right['start']==left['start']:
                raise ValueError('Конкурсная выгрузка содержит пересекающиеся ошибки. Требуется разрешить конфликт правил.')
    # highlight_docx удаляет эталонные комментарии и сохраняет исходные слова.
    cleaned = highlight_docx(raw,result)
    roots = {}
    comments = ET.Element(W+'comments')
    next_id = 0

    def attach(block, part, root, text_nodes):
        nonlocal next_id
        if part != 'word/document.xml' or block['id'] not in grouped:
            return
        issues = grouped[block['id']]
        # Разбиваем текстовые run на точных границах, не пересобирая абзац:
        # сохраняются таблицы, стили, ссылки, табуляция и неразрывные пробелы.
        boundaries={v for i in issues for v in (i['start'],i['end'])}
        parents={c:p for p in root.iter() for c in p}
        positions={element:(a,z) for element,a,z in text_nodes}
        runs={parents[e] for e,a,z in text_nodes if parents[e].tag==W+'r'}
        spans=[]
        for run in runs:
            parent=parents[run]; index=list(parent).index(run); replacements=[]
            for child in run:
                if child.tag==W+'rPr': continue
                if child not in positions:
                    replacements.append(styled_run(run,deepcopy(child),None));continue
                a,z=positions[child]
                cuts=sorted({a,z,*[v for v in boundaries if a<v<z]})
                for left,right in zip(cuts,cuts[1:]):
                    node=deepcopy(child);node.text=(child.text or '')[left-a:right-a]
                    node.set('{http://www.w3.org/XML/1998/namespace}space','preserve')
                    new=styled_run(run,node,None);replacements.append(new)
                    spans.append((left,right,parent,new))
            parent.remove(run)
            for offset,new in enumerate(replacements): parent.insert(index+offset,new)
        spans.sort(key=lambda s:s[:2])
        for issue in issues:
            a,z=issue['start'],issue['end']
            first=next((s for s in spans if s[0]==a),None)
            last=next((s for s in reversed(spans) if s[1]==z),None)
            # Нулевая длина: ставим оба маркера в точке вставки, не выделяя
            # соседний символ (подсветка соседнего символа — лишь оформление).
            if a==z:
                point=first or last
                if point is None: raise ValueError('Невозможно привязать вставку к DOCX.')
                parent,run=point[2:]; index=list(parent).index(run)+(0 if first else 1)
                marker_start=ET.Element(W+'commentRangeStart',{W+'id':str(next_id)})
                marker_end=ET.Element(W+'commentRangeEnd',{W+'id':str(next_id)})
                parent.insert(index,marker_start);parent.insert(index+1,marker_end)
                ref_parent,ref_index=parent,index+2
            else:
                if first is None or last is None:
                    raise ValueError('Ошибка включает неподдерживаемый элемент DOCX: экспорт остановлен без изменения исходника.')
                p,r=first[2:];p.insert(list(p).index(r),ET.Element(W+'commentRangeStart',{W+'id':str(next_id)}))
                p,r=last[2:];index=list(p).index(r)+1
                p.insert(index,ET.Element(W+'commentRangeEnd',{W+'id':str(next_id)}))
                ref_parent,ref_index=p,index+1
            ref=ET.Element(W+'r');ET.SubElement(ref,W+'commentReference',{W+'id':str(next_id)})
            ref_parent.insert(ref_index,ref)
            comment=ET.SubElement(comments,W+'comment',{W+'id':str(next_id),W+'author':'Корректум',W+'initials':'К'})
            p=ET.SubElement(comment,W+'p');r=ET.SubElement(p,W+'r');t=ET.SubElement(r,W+'t')
            classes={'ФИО':'Справочник: ФИО','Организация':'Справочник: организация',
                     'Топоним':'Справочник: топоним','Должность':'Справочник: должность',
                     'Пунктуация и оформление':'Пунктуация'}
            t.text=json.dumps({'class':classes.get(issue['category'],issue['category']),
                'comment':issue['reason'],'replace':issue['suggestions'][0]},ensure_ascii=False)
            next_id+=1
        roots[part]=root

    read_docx(cleaned,on_block=attach)
    output=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cleaned)) as source,zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as target:
        rel_name='word/_rels/document.xml.rels'
        rels=ET.fromstring(source.read(rel_name)) if rel_name in source.namelist() else ET.Element('{'+REL+'}Relationships')
        ids={e.get('Id') for e in rels};n=1
        while 'rId'+str(n) in ids:n+=1
        if next_id:
            ET.SubElement(rels,'{'+REL+'}Relationship',{'Id':'rId'+str(n),'Type':COMMENTS_REL,'Target':'comments.xml'})
        types=ET.fromstring(source.read('[Content_Types].xml'))
        if next_id:
            ET.SubElement(types,'{'+CONTENT+'}Override',{'PartName':'/word/comments.xml','ContentType':'application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml'})
        for item in source.infolist():
            if item.filename in (rel_name,'[Content_Types].xml'):continue
            content=source.read(item)
            if item.filename in roots:content=serialize_part(roots[item.filename],content)
            target.writestr(item,content)
        target.writestr('[Content_Types].xml',ET.tostring(types,encoding='utf-8',xml_declaration=True))
        target.writestr(rel_name,ET.tostring(rels,encoding='utf-8',xml_declaration=True))
        if next_id:target.writestr('word/comments.xml',ET.tostring(comments,encoding='utf-8',xml_declaration=True))
    exported=output.getvalue()
    if read_docx(raw)[0]!=read_docx(exported)[0]:
        raise ValueError('Контроль исходного текста конкурсного DOCX не пройден.')
    return exported


def export_zip(entries):
    """entries — пары (относительное имя, bytes). Не распаковывает архив на диск."""
    names=set();documents=[]
    for name,raw in entries:
        path=PurePosixPath(name.replace('\\','/'))
        if path.is_absolute() or '..' in path.parts or ':' in name:
            raise ValueError('Небезопасное имя в архиве.')
        if path.name.startswith('~$') or path.suffix.lower()!='.docx':continue
        normalized=unicodedata.normalize('NFC',path.name).casefold()
        if normalized in names:
            raise ValueError('Оценщик требует уникальные имена DOCX: '+path.name)
        names.add(normalized);documents.append((path,raw))
    if not documents:raise ValueError('В архиве нет DOCX.')
    if len(documents)>300 or sum(len(raw) for _,raw in documents)>100_000_000:
        raise ValueError('Архив превышает предел 300 документов / 100 МБ распакованных данных.')
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as target:
        for path,raw in documents:
            # Одна серия preds/, исходное имя и вложенность сохраняются.
            target.writestr('preds/'+str(path),export_docx(raw))
    return out.getvalue()


def export_uploaded_zip(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as source:
            if len(source.infolist())>1000 or sum(i.file_size for i in source.infolist())>100_000_000:
                raise ValueError('Слишком большой распакованный архив.')
            return export_zip((i.filename,source.read(i)) for i in source.infolist() if not i.is_dir())
    except zipfile.BadZipFile as e:
        raise ValueError('Повреждённый ZIP.') from e
