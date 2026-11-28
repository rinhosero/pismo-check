import argparse
import json
from pathlib import Path
from time import perf_counter
from checker import check
from report import render

def main():
    p=argparse.ArgumentParser(description='Пакетная проверка писем')
    p.add_argument('files',nargs='+',type=Path)
    p.add_argument('--out',type=Path,default=Path('results'))
    p.add_argument('--expected',type=Path,help='JSON с эталонными координатами одного письма')
    args=p.parse_args()
    if args.expected and len(args.files)!=1:p.error('Для оценки выберите одно письмо')
    args.out.mkdir(parents=True,exist_ok=True)
    for path in args.files:
        start=perf_counter()
        result=check(path.read_bytes(), path.name)
        (args.out/(path.stem+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        (args.out/(path.stem+'.html')).write_text(render(result),encoding='utf8')
        print(f'{path.name}: {len(result["issues"])} замечаний, {perf_counter()-start:.6f} с')
        if args.expected:
            pred={(i['category'],i['block_id'],i['start'],i['end']) for i in result['issues']}
            gold=set(map(tuple,json.loads(args.expected.read_text(encoding='utf8'))))
            tp=len(pred & gold)
            print(f'precision={tp/max(1,len(pred)):.3f} recall={tp/max(1,len(gold)):.3f} F1={2*tp/max(1,len(pred)+len(gold)):.3f}')

if __name__=='__main__':main()
