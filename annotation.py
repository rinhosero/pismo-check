"""Выгрузка исходного текста с цветными выделениями без применения замен."""
from copy import deepcopy
import io
import zipfile
import xml.etree.ElementTree as ET

from checker import check
from correction import correct_docx, serialize_part
from reader import read_docx, W
from report import CATEGORY_COLORS, render_marked


def annotate(raw, filename):
    result = check(raw, filename)
    if filename.lower().endswith('.docx'):
        return highlight_docx(raw, result), 'docx'
    return render_marked(result).encode('utf-8'), 'html'


def highlight_docx(raw, result):
    # Очищаем прежние комментарии, оставляя исходные слова и структуру документа.
    cleaned = correct_docx(raw, {})
    roots = {}
    issues_by_block = {}
    for issue in result['issues']:
        issues_by_block.setdefault(issue['block_id'], []).append(issue)

    def highlight(block, part, root, text_nodes):
        issues = issues_by_block.get(block['id'], [])
        if not issues or not block['text']:
            return
        intervals = []
        for issue in issues:
            start, end = issue['start'], issue['end']
            if start==end:
                # Для пропущенного знака подсвечиваем ближайший символ.
                start = min(start, len(block['text'])-1)
                end = start+1
            intervals.append((start, end, CATEGORY_COLORS.get(issue['category'], 'DEF2F2')))
        positions = {element:(left,right) for element,left,right in text_nodes}
        parents = {child:parent for parent in root.iter() for child in parent}
        affected = set()
        for element,left,right in text_nodes:
            if any(start<right and end>left for start,end,_ in intervals):
                affected.add(element)
        runs = {parents[element] for element in affected if parents[element].tag==W+'r'}
        for run in runs:
            parent = parents[run]
            index = list(parent).index(run)
            replacements = []
            for child in run:
                if child.tag==W+'rPr':
                    continue
                if child in positions:
                    left, right = positions[child]
                    cuts = {0,right-left}
                    for start,end,_ in intervals:
                        cuts.add(max(0,min(right-left,start-left)))
                        cuts.add(max(0,min(right-left,end-left)))
                    cuts = sorted(cuts)
                    for a,b in zip(cuts,cuts[1:]):
                        color = next((fill for start,end,fill in intervals if start<left+b and end>left+a), None)
                        text = deepcopy(child)
                        text.text = (child.text or '')[a:b]
                        text.set('{http://www.w3.org/XML/1998/namespace}space','preserve')
                        replacements.append(styled_run(run,text,color))
                else:
                    replacements.append(styled_run(run,deepcopy(child),None))
            parent.remove(run)
            for offset,replacement in enumerate(replacements):
                parent.insert(index+offset,replacement)
            roots[part] = root

    read_docx(cleaned,on_block=highlight)
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cleaned)) as source, zipfile.ZipFile(output,'w') as target:
        target.comment = source.comment
        for item in source.infolist():
            content = source.read(item)
            if item.filename in roots:
                content = serialize_part(roots[item.filename],content)
            target.writestr(item,content)
    return output.getvalue()


def styled_run(original, content, color):
    run = ET.Element(original.tag,original.attrib)
    properties = original.find(W+'rPr')
    if properties is not None:
        run.append(deepcopy(properties))
    if color:
        properties = run.find(W+'rPr')
        if properties is None:
            properties = ET.SubElement(run,W+'rPr')
        for shading in list(properties.findall(W+'shd')):
            properties.remove(shading)
        for highlight in list(properties.findall(W+'highlight')):
            properties.remove(highlight)
        ET.SubElement(properties,W+'shd',{W+'val':'clear',W+'fill':color,W+'color':'auto'})
    run.append(content)
    return run
