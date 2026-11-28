"""Локальный импорт справочников. SQL и terms.py читаются как данные, не выполняются."""
import ast
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from difflib import SequenceMatcher

ROOT = Path(__file__).parent / 'data'
CASES = ('nomn', 'gent', 'datv', 'accs', 'ablt', 'loct')
TOKEN = re.compile(r'[А-Яа-яЁёA-Za-z0-9]+(?:[-‑–][А-Яа-яЁёA-Za-z0-9]+)*')


def key(text):
    # Только поисковая копия: диапазоны всегда берём из токенов исходной строки.
    return tuple(t.group().casefold().replace('ё', 'е').replace('‑', '-').replace('–', '-')
                 for t in TOKEN.finditer(unicodedata.normalize('NFC', text)))


def sql_rows(text):
    """Выделяет только фактические литеральные кортежи нужной схемы."""
    quoted = r"'((?:''|[^'])*)'"
    # Кортежи каталога имеют фиксированные четыре первых поля, затем ::jsonb, now().
    catalog = re.compile(r'\(\s*([12])\s*,\s*' + quoted + r'\s*,\s*' + quoted + r'\s*,\s*' + quoted + r'\s*::jsonb\s*,\s*now\(\)\s*\)', re.I)
    people, places = [], []
    for m in catalog.finditer(text):
        cat, name, short, params = m.groups()
        params = json.loads(params.replace("''", "'"))
        row = dict(name=name.replace("''", "'"), aliases=[short.replace("''", "'")], source='fake_reference_catalog.sql')
        if cat == '1':
            row.update(roles=[params['post']], department=params['department'])
            people.append(row)
        else:
            places.append(row)
    section = text.split('INSERT INTO general.organizations', 1)[1]
    org_pattern = re.compile(r'\(\s*'+quoted+r'\s*,\s*'+quoted+r'\s*,\s*'+quoted+r'\s*,\s*'+quoted+r'\s*,\s*now\(\)\s*,\s*now\(\)\s*\)', re.I)
    organizations = []
    for m in org_pattern.finditer(section):
        name, short, slang, manager = [v.replace("''", "'") for v in m.groups()]
        organizations.append(dict(name=name, aliases=[short, *[v.strip() for v in slang.split(',')]], manager=manager, source='fake_reference_catalog.sql'))
    if not people or not places or not organizations:
        raise ValueError('SQL не соответствует подтверждённой схеме справочников.')
    return people, places, organizations


def term_entries(text):
    tree = ast.parse(text)
    value = next(ast.literal_eval(n.value) for n in tree.body
                 if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'TERMS' for t in n.targets))
    entries, section = [], ''
    for line in value.splitlines():
        line = line.strip()
        if not line or line.startswith('---'):
            continue
        if re.match('[A-Za-z]', line):
            section = line
            continue
        cat = 'Топоним' if section in ('Settlements (Municipal Formations & Localities)', 'Cities', 'Regions & Administrative Units') else 'Организация'
        split = cat == 'Топоним' or section == 'Official Abbreviations (Departments & Services)'
        for name in (line.split(',') if split else [line]):
            name = name.strip()
            if not name:
                continue
            if name.startswith('«') and entries and entries[-1][0] == cat:
                entries[-1][1]['name'] += ' ' + name
                continue
            bare = re.sub(r'^(?:г\.п\.|с\.п\.|п\.г\.т\.|г\.|с\.|п\.|д\.)\s*', '', name)
            entries.append((cat, dict(name=name, aliases=[bare] if bare != name else [], source='terms.py')))
    return entries


def import_catalog(sql_path, terms_path, destination=ROOT/'catalog.json'):
    sql, terms = Path(sql_path).read_text('utf-8-sig'), Path(terms_path).read_text('utf-8-sig')
    people, places, orgs = sql_rows(sql)
    data = {'ФИО': people, 'Топоним': places, 'Организация': orgs}
    for cat, entry in term_entries(terms):
        data[cat].append(entry)
    data['sources'] = {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in (sql_path, terms_path)}
    destination = Path(destination)
    destination.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf-8')
    return {c:len(data[c]) for c in ('ФИО', 'Топоним', 'Организация')}


@lru_cache(maxsize=1)
def morphology():
    try:
        import pymorphy3
        return pymorphy3.MorphAnalyzer()
    except ImportError:
        return None


@lru_cache(maxsize=20000)
def inflect_word(word, case, kind='', gender=''):
    morph = morphology()
    if not morph or case == 'nomn' or not re.search('[а-яё]', word.lower()):
        return word
    if '-' in word:
        return '-'.join(inflect_word(w, case, kind, gender) for w in word.split('-'))
    # Женские фамилии на согласную, -енко, -ых и -их не склоняются.
    if kind == 'Surn' and (word.lower().endswith(('енко','ых','их')) or (gender == 'femn' and word[-1].lower() not in 'ая')):
        return word
    if kind == 'Surn' and gender == 'masc' and word.endswith(('ой','ый','ий')):
        base = word[:-2]
        soft = word.endswith('ий')
        endings = {'gent':'его' if soft else 'ого','datv':'ему' if soft else 'ому',
                   'accs':'его' if soft else 'ого','ablt':'им' if soft else 'ым',
                   'loct':'ем' if soft else 'ом'}
        return base + endings[case]
    parses = morph.parse(word)
    candidates = [p for p in parses if (not kind or kind in p.tag) and (not gender or p.tag.gender in (gender, None))]
    p = next(iter(candidates), parses[0])
    # У названия организации изменяем только исходные именительные слова:
    # зависимые "здравоохранения", "Югры" сохраняют свою форму.
    if not kind and p.tag.case not in (None, 'nomn'):
        return word
    value = p.inflect({case})
    if not value:
        return word
    return value.word.upper() if word.isupper() else value.word.capitalize() if word.istitle() else value.word


def forms(cat, entry):
    originals = list(dict.fromkeys([entry['name'], *entry.get('aliases', [])]))
    yield from originals
    for name in originals:
        words = name.split()
        if cat == 'ФИО' and name == entry['name'] and len(words) == 3:
            surname, first, patronymic = words
            gender = 'femn' if patronymic.endswith(('вна','чна')) else 'masc'
            for case in CASES:
                inflected = [inflect_word(w, case, kind, gender) for w, kind in zip(words, ('Surn','Name','Patr'))]
                yield ' '.join(inflected)
                yield ' '.join(inflected[1:] + inflected[:1])
                for initials in (first[0]+'.'+patronymic[0]+'.', first[0]+'.'):
                    yield initials+' '+inflected[0]
                    yield inflected[0]+' '+initials
        elif cat != 'ФИО':
            for case in CASES[1:]:
                yield TOKEN.sub(lambda m: inflect_word(m.group(), case), name)


class Catalog:
    def __init__(self, data):
        self.index = defaultdict(list)
        self.by_size = defaultdict(list)
        for cat in ('ФИО', 'Организация', 'Топоним'):
            for number, entry in enumerate(data[cat]):
                for form in dict.fromkeys(forms(cat, entry)):
                    k = key(form)
                    record = (cat, number, entry, form)
                    if k and not any(r[:2] == record[:2] for r in self.index[k]):
                        self.index[k].append(record)
        for k, records in self.index.items():
            self.by_size[len(k)].append((k, records))
        self.sizes = sorted(self.by_size, reverse=True)

    def scan(self, text):
        tokens = list(TOKEN.finditer(text))
        keys = [key(t.group())[0] for t in tokens]
        protected, found, issues = [], [], []
        occupied = set()
        # Сначала все верные формы, включая похожие реальные названия terms.py.
        for size in self.sizes:
            for start in range(len(tokens)-size+1):
                if any(i in occupied for i in range(start,start+size)):
                    continue
                records = self.index.get(tuple(keys[start:start+size]))
                if not records:
                    continue
                a, z = tokens[start].start(), tokens[start+size-1].end()
                protected.append((a,z)); occupied.update(range(start,start+size))
                persons = {r[1]:r[2] for r in records if r[0]=='ФИО'}
                if len(persons)>1:
                    issues.append(('ФИО',a,z,[], 'Инициалы соответствуют нескольким людям: '+ '; '.join(e['name'] for e in persons.values()), True, 'fake_reference_catalog.sql'))
                elif persons:
                    found.append((a,z,next(iter(persons.values()))))
        # Неизвестная запись сама по себе не ошибка. Сходство используется только
        # с контекстом сущности; неуверенный результат требует ручной сверки.
        for size in self.sizes:
            for start in range(len(tokens)-size+1):
                if any(i in occupied for i in range(start,start+size)):
                    continue
                original = text[tokens[start].start():tokens[start+size-1].end()]
                candidate = tuple(keys[start:start+size])
                if not original[0].isupper() or len(''.join(candidate)) < 5:
                    continue
                best, distance = {}, 3
                for k, records in self.by_size[size]:
                    different = [i for i,(a,b) in enumerate(zip(candidate,k)) if a!=b]
                    if len(different)!=1:
                        continue
                    i = different[0]
                    a,b = candidate[i],k[i]
                    # Одна вставка/пропуск/замена или перестановка; не исправляем
                    # цифры школ, номера и реальные альтернативные названия.
                    if any(c.isdigit() for c in a+b) or abs(len(a)-len(b))>1:
                        continue
                    ratio = SequenceMatcher(None,a,b).ratio()
                    if ratio < .72:
                        continue
                    from_diff = edit_distance(a,b)
                    if from_diff>1:
                        continue
                    for cat, number, entry, form in records:
                        if cat=='ФИО' and size<3:
                            continue
                        if size==1 and (cat!='Топоним' or not re.search(r'(?:\b[вкиз]+|\bг\.|\bгород[аеу]?|\bпос[её]лок|\bсело)\s*$',text[:tokens[start].start()],re.I)):
                            continue
                        if from_diff<distance:
                            best={};distance=from_diff
                        if from_diff==distance:
                            record = best.setdefault((cat,number), (entry,[]))
                            if form not in record[1]:
                                record[1].append(form)
                if not best:
                    continue
                a,z=tokens[start].start(),tokens[start+size-1].end()
                cats={c for c,_ in best}
                cat=next(iter(cats)) if len(cats)==1 else 'ФИО'
                options=list(dict.fromkeys(form for entry,fs in best.values() for form in fs))
                # При повторе последней буквы предпочитаем её удаление. Иные
                # неоднозначные окончания не превращаем в автоматическую замену.
                deduped = original[:-1] if len(original)>1 and original[-1]==original[-2] else None
                if deduped:
                    preferred=[f for f in options if key(f)==key(deduped)]
                    if preferred: options=preferred
                manual=len(best)>1 or len(options)>1 or size==1
                issues.append((cat,a,z,options,'Похоже на запись справочника. Сверьте контекст.' if manual else 'В написании сущности одно отличие от однозначной справочной формы.',manual,'fake_reference_catalog.sql / terms.py'))
                protected.append((a,z));occupied.update(range(start,start+size))
        # Должность связывается только с явным реквизитом той же строки.
        # Не соединяем разные блоки/строки и не выбираем человека по инициалам.
        all_roles = {r for records in self.index.values() for cat,_,e,_ in records if cat=='ФИО' for r in e.get('roles',[])}
        for a,z,entry in found:
            prefix=text[:a].split('\n')[-1]
            m=re.fullmatch(r'\s*([^:;.!?]+?)\s*:\s*',prefix)
            if not m:
                continue
            actual=key(m[1])
            allowed={key(form) for role in entry['roles'] for form in forms('Должность',dict(name=role))}
            known={key(form) for role in all_roles for form in forms('Должность',dict(name=role))}
            if actual in known and actual not in allowed:
                issues.append(('Должность',a,z,[],'В этом реквизите должность не соответствует params.post: '+', '.join(entry['roles'])+'. Подразделение: '+entry.get('department','не указано')+'.',False,entry['source']))
        return protected, issues


def edit_distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        next_row=[i]
        for j,y in enumerate(b,1):
            next_row.append(min(next_row[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=next_row
    return row[-1]


@lru_cache(maxsize=1)
def catalog():
    return Catalog(json.loads((ROOT/'catalog.json').read_text('utf-8')))


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Безопасный импорт справочников организаторов')
    parser.add_argument('--sql',type=Path,default=ROOT/'fake_reference_catalog.sql')
    parser.add_argument('--terms',type=Path,default=ROOT/'terms.py')
    args=parser.parse_args()
    print(import_catalog(args.sql,args.terms))
