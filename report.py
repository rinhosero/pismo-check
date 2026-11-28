from html import escape

CATEGORY_COLORS = {
    'Орфография': 'FFE3E1',
    'Грамматика': 'FFF0CF',
    'Пунктуация и оформление': 'FFF0CF',
    'ФИО': 'EEE2FF',
    'Организация': 'DCEEFF',
    'Топоним': 'DEF4E5',
    'Должность': 'FFE1EF',
    'Стиль': 'DEF2F2',
}


def render_marked(result):
    """Автономный файл с исходным текстом и подсветкой для TXT/PDF."""
    parts = ['<!doctype html><html lang="ru"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>Документ с выделенными ошибками</title>',
             '<style>body{max-width:900px;margin:40px auto;padding:20px;font:18px/1.6 Georgia,serif;color:#202239}'
             '.block{white-space:pre-wrap;overflow-wrap:anywhere}mark{color:inherit;border-radius:3px}'
             'a:target{outline:2px solid #6657d9}small{font:14px Arial,sans-serif}</style>',
             '<h1>Документ с выделенными ошибками</h1>',
             '<p>Исходный текст. Предложенные исправления перечислены после документа.</p>']
    for warning in result['warnings']:
        parts.append('<p>'+escape(warning)+'</p>')
    for block in result['blocks']:
        issues = [i for i in result['issues'] if i['block_id']==block['id']]
        boundaries = sorted({0, len(block['text']), *(i['start'] for i in issues), *(i['end'] for i in issues)})
        parts.append('<small>'+escape(block['label']+' '+block['id'])+'</small><p class="block">')
        for index, start in enumerate(boundaries):
            for issue in issues:
                if issue['start']==start:
                    parts.append('<a id="'+escape(issue['id'], quote=True)+'"></a>')
                    if issue['start']==issue['end']:
                        parts.append('<mark title="'+escape(issue['reason'], quote=True)+'">▏</mark>')
            if index+1==len(boundaries):
                break
            end = boundaries[index+1]
            text = escape(block['text'][start:end])
            matches = [i for i in issues if i['start']<end and i['end']>start]
            if matches:
                color = CATEGORY_COLORS.get(matches[0]['category'], 'DEF2F2')
                title = ' · '.join(i['category']+': '+i['reason'] for i in matches)
                text = '<mark style="background:#'+color+'" title="'+escape(title, quote=True)+'">'+text+'</mark>'
            parts.append(text)
        parts.append('</p>')
    parts.append('<h2>Ошибки и варианты исправления</h2>')
    for issue in result['issues']:
        description = ' · '.join([issue['category'],issue['confidence'],issue['original'],
                                  *issue['suggestions'],issue['reason']])
        parts.append('<p><a href="#'+escape(issue['id'], quote=True)+'">'+escape(description)+'</a></p>')
    if not result['issues']:
        parts.append('<p>Ошибок не найдено.</p>')
    return ''.join(parts)+'</html>'

def render(result):
    parts=['<!doctype html><html lang="ru"><meta charset="utf-8"><title>Отчёт проверки</title><style>body{max-width:58rem;margin:3rem auto;padding:1rem;font:18px/1.6 system-ui;color:#183a38}p{white-space:pre-wrap;overflow-wrap:anywhere}mark:target{background:orange;outline:2px solid}</style><h1>Отчёт проверки</h1>']
    for warning in result['warnings']: parts.append('<p>'+escape(warning)+'</p>')
    parts.append(f"<h2>Замечания · {len(result['issues'])}</h2>")
    for i in result['issues']:
        desc=' · '.join([i['category'],i['confidence'],i['original'],*i['suggestions'],i['reason'],i['source']])
        parts.append(f'<p><a href="#{i["id"]}">{escape(desc)}</a></p>')
    for b in result['blocks']:
        pos=0
        parts.append('<h3>'+escape(b['label']+' '+b['id'])+'</h3><p>')
        for i in sorted((i for i in result['issues'] if i['block_id']==b['id']),key=lambda i:i['start']):
            parts.append(escape(b['text'][pos:i['start']])+f'<mark id="{i["id"]}">{(escape(i["original"]) or "▏")}</mark>')
            pos=i['end']
        parts.append(escape(b['text'][pos:])+'</p>')
    return ''.join(parts)+'</html>'
