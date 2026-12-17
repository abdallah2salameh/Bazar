"""Measure successful cache notification RTTs during real sequential writes."""
import csv
import json
import re
import statistics
import subprocess
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:5000'
BOOK = 7
N = 10
PATTERN = re.compile(r'CACHE_RTT replica=(\w+) action=(\w+) book=(\d+) operation=([\w-]+) status=(\d+) ms=([\d.]+)')


def api(method, path, payload=None):
    r = requests.request(method, BASE + path, json=payload, timeout=150)
    r.raise_for_status()
    return r.json(), r.headers


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def info():
    return api('GET', f'/info/{BOOK}')[0]


def stats():
    return api('GET', '/cache/stats')[0]


def update(**payload):
    return api('PATCH', f'/update/{BOOK}', payload)[0]['book']


def logs():
    return subprocess.check_output(['docker', 'compose', 'logs', '--no-color', 'catalog', 'catalog2', 'order', 'order2'], cwd=ROOT, text=True, encoding='utf-8', errors='replace')


def entries():
    return [m.groups() for m in PATTERN.finditer(logs())]


def main():
    require(stats()['enabled'] and not stats()['pending_books'], 'Cache must be enabled and ready')
    original = info()
    print('Original:', original, flush=True)
    recovery = ROOT / 'docs' / 'overhead-original-state.json'
    require(not recovery.exists(), 'Recovery file exists: inspect previous run before proceeding')
    recovery.write_text(json.dumps(original, indent=2), encoding='utf-8')
    rows = []
    # Temporary stock, outside measured operations.
    update(quantity_delta=N-original['quantity'])
    for kind in ('update', 'purchase'):
        for i in range(N):
            before = info()
            _, headers = api('GET', f'/info/{BOOK}')
            require(headers.get('X-Cache') == 'HIT', 'Expected warm cache')
            old = Counter(entries())
            if kind == 'update':
                price = 45.0 if before['price'] != 45.0 else 46.0
                update(price=price)
                expected = (before['quantity'], price)
                expected_calls = Counter({('catalog1','invalidate'):1, ('catalog2','invalidate'):1, ('catalog1','complete'):1})
            else:
                api('POST', f'/purchase/{BOOK}')
                expected = (before['quantity']-1, before['price'])
                expected_calls = Counter({('catalog1','invalidate'):1, ('catalog2','invalidate'):1, ('catalog1','complete'):1, ('order1','invalidate'):1, ('order2','invalidate'):1, ('order1','complete'):1})
            fresh, headers = api('GET', f'/info/{BOOK}')
            require(headers.get('X-Cache') == 'MISS' and (fresh['quantity'], fresh['price']) == expected and not stats()['pending_books'], 'Consistency check failed')
            new = list((Counter(entries())-old).elements())
            require(Counter((r[0],r[1]) for r in new) == expected_calls, f'Unexpected timing records: {new}')
            for replica, action, book, operation, status, ms in new:
                require(int(book)==BOOK and status=='200', 'Unexpected notification')
                rows.append(dict(experiment=kind, trial=i+1, replica=replica, action=action, operation_id=operation, latency_ms=float(ms)))
            print(f'{kind} {i+1}/{N}: {sum(float(r[-1]) for r in new):.3f} ms notification RTT sum', flush=True)
    current = info()
    update(quantity_delta=original['quantity']-current['quantity'], price=original['price'])
    require(info()==original and not stats()['pending_books'], 'Restoration failed')
    with (ROOT/'docs'/'overhead-raw.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    summary={}
    for kind in ('update','purchase'):
        subset=[r for r in rows if r['experiment']==kind]
        totals=[sum(r['latency_ms'] for r in subset if r['trial']==i) for i in range(1,N+1)]
        summary[kind]={'trials':N,'calls':len(subset),'mean_notification_sum_ms':statistics.mean(totals)}
        for action in ('invalidate','complete'):
            summary[kind][action+'_mean_rtt_ms']=statistics.mean(r['latency_ms'] for r in subset if r['action']==action)
    (ROOT/'docs'/'overhead-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    recovery.unlink()
    print(json.dumps(summary,indent=2))
    print('OVERHEAD TEST PASSED; inventory restored; 10 test orders retained')


if __name__=='__main__':
    main()
