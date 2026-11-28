import hashlib
import json
import re
from pathlib import Path
from reader import read
from language_tool import check_blocks, LanguageToolError
from reference import catalog, morphology

DATA = json.loads((Path(__file__).parent/'data/reference.json').read_text(encoding='utf8'))

def pattern(value):
    # Варианты задаются в шаблоне, координаты match относятся к оригиналу.
    chars = {'е':'[её]', 'ё':'[её]', ' ':'\\s+', '-':'[-‑–]', '«':'[«„"]', '»':'[»“"]', '.':r'\.\s*'}
    return r'(?<!\w)' + ''.join(chars.get(c.lower(), re.escape(c)) for c in value).replace(r'\.\s*\s+',r'\.\s*') + r'(?!\w)'

def check(raw, filename='document.docx'):
    blocks, warnings = read(raw, filename)
    try:
        language_matches, language_warnings = check_blocks(blocks)
        warnings.extend(language_warnings)
    except LanguageToolError as error:
        language_matches = None
        warnings.append(str(error))
        warnings.append('LanguageTool не выполнил проверку. Активен ограниченный учебный список опечаток и справочные проверки.')
    issues = []
    reference = catalog()
    if morphology() is None:
        warnings.append('Не установлен pymorphy3: справочники работают без генерации падежных форм. Установите requirements.txt.')
    for b in blocks:
        s, protected = b['text'], []
        def add(cat,a,z,options,reason,manual=False,source='Учебный справочник'):
            issues.append(dict(id='i'+hashlib.sha256(json.dumps([b['id'],a,z,s[a:z],cat,source,reason],ensure_ascii=False).encode()).hexdigest()[:20],category=cat,block_id=b['id'],start=a,end=z,
                original=s[a:z],suggestions=options,reason=reason,source=source,
                confidence='Проверить вручную' if manual else 'Ошибка'))
        hits = {}
        real_protected, real_issues = reference.scan(s)
        protected.extend(real_protected)
        for values in real_issues:
            add(*values)
        for cat in ('ФИО','Организация','Топоним'):
            for entry in DATA[cat]:
                for form in [entry['name'],*entry['forms'],*entry['variants']]:
                    for m in re.finditer(pattern(form),s,re.I):
                        protected.append(m.span())
                        hits.setdefault((cat,*m.span()),[]).append((entry,form))
        for (cat,a,z), matches in hits.items():
            entry,form = matches[0]
            if len(matches)>1:
                add(cat,a,z,[],'Инициалы соответствуют нескольким людям.',True)
            elif form in entry['variants']:
                add(cat,a,z,[entry['variants'][form]],'Известная ошибочная форма.')
            elif cat=='ФИО':
                # Только явный реквизит в той же строке, без перехода между блоками.
                roles = {r for person in DATA['ФИО'] for r in person['roles']}
                role_pattern = '|'.join(re.escape(r) for r in roles)
                role = re.fullmatch(r'\s*('+role_pattern+r')\s*:[ \t]*',s[:a].split('\n')[-1],re.I)
                if role and role[1].lower() not in entry['roles']:
                    add('Должность',a,z,[],'Должность в реквизите расходится с указанной в справочнике.')
        if language_matches is not None:
            for match in language_matches[b['id']]:
                a, z = match['start'], match['end']
                if match['category'] == 'Орфография' and any(a < right and z > left for left, right in protected):
                    continue
                add(match['category'], a, z, match['suggestions'], match['reason'],
                    match['manual'], match['source'])
        else:
            for m in re.finditer(r'[А-Яа-яЁё]+',s):
                if any(a<=m.start()<z for a,z in protected): continue
                word=m[0].lower()
                replacement=DATA['Орфография'].get(word.replace('ё','е')) or next((v for k,v in DATA['Орфография'].items() if k.replace('ё','е')==word.replace('ё','е')),None)
                if replacement:
                    if m[0].isupper(): replacement=replacement.upper()
                    elif m[0].istitle(): replacement=replacement.capitalize()
                    add('Орфография',*m.span(),[replacement],'Известная опечатка.')
    texts={b['id']:b['text'] for b in blocks}
    for i in issues:
        assert texts[i['block_id']][i['start']:i['end']]==i['original']
    return dict(blocks=blocks,issues=issues,warnings=warnings)
