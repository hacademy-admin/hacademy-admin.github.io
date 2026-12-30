"""samz에서 고친 반을 index.html에 적는다. (깃헙에서 고친 반은 samz가 5분마다 읽어 간다)

- 지난번 samz 값과 달라진 칸만 적는다. 그 사이 이 파일에서도 다르게 고친 칸은 그대로 둔다.
- 예전 파일로 통째로 덮이면(표시 번호 "samz"가 낮거나 없으면) samz에서 고친 것과 samz 연결을 다시 넣는다.
- 지난번 값은 samz-state 가지의 state.json에 둔다.
"""
import json, os, re, sys, time, urllib.request

SITE = 'https://samz.io/api/v1/public/academy-pages/h-academy/site'
SHEET = 'https://script.google.com/macros/s/AKfycbzJ5QbCHaCZ2aeicB4etCvfpdpm5Fbr5G09p7TJESlwUuetNSDQGmGOJ46_oX9cjvr1Tw/exec'
DATA = re.compile(r'(<script[^>]*\bid="data"[^>]*>)([\s\S]*?)(</script>)')
IDS = re.compile(r'(const IDS\s*=\s*)(\{[^\n]*?\})(;)')
CLOCK = re.compile(r'^(\d\d):(\d\d)–(\d\d):(\d\d)$')
FIELDS = {
    'name': ['name'], 'teacher': ['teacher'], 'time': ['days', 'start', 'student'], 'target': ['target', 'levels'], 'open': ['open', 'ongoing'],
    'close': ['close'], 'subject': ['subject'], 'book': ['book'], 'season': ['winter', 'inJan', 'inWin'],
}
WAIT_AFTER_RESTORE = 15 * 60


class Skip(Exception):
    pass


def label(r):
    who = '' if r['winter'] or not r['teacher'] else r['teacher'] + 'T, '
    return f"{r['branch']} · {r['name']} ({who}{r['days']} {r['student'].replace('–', '~')})"


def tidy(target):
    return '·'.join(sorted(re.sub(r'예비|\s*전체', '', target or '').split('·')))


def value(r, field):
    if field == 'time':
        return [r['days'], r['student']]
    if field == 'target':
        return tidy(r['target'])
    if field == 'season':
        return 'winter' if r['winter'] else 'vacation' if r['inWin'] else 'regular'
    return r.get(field) or ''


def length_note(student):
    a, b, c, d = map(int, CLOCK.match(student).groups())
    hours, minutes = divmod(c * 60 + d - a * 60 - b, 60)
    return '총 ' + ' '.join(([f'{hours}시간'] if hours else []) + ([f'{minutes}분'] if minutes else []))


def link(s):
    """페이지가 samz를 읽고 신청도 samz로 보내게 한다. 모양이 달라 못 넣으면 그대로 둔다."""
    if 'academy-pages' in s:
        return s, False

    def sub(a, b):
        nonlocal s
        if s.count(a) != 1:
            raise Skip(f'연결을 넣을 자리를 찾지 못함: {a[:50]}')
        s = s.replace(a, b)
    before = s
    try:
        found = re.findall(r'"api": "https://script\.google\.com[^"]*"', s)
        if len(found) != 1:
            raise Skip('api 자리를 찾지 못함')
        sub(found[0], f'"api": "{SITE}"')
        for a, b in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'link.json'), encoding='utf-8')):
            sub(a, b)
    except Skip as error:
        print(f'::warning::{error}')
        return before, False
    return s, True


def merge(html, state, site, sheet, now=None):
    """(새 html, 새 state, 한 일들). 바꿀 것이 없으면 html은 그대로다."""
    now = now or time.time()
    head, raw, tail = DATA.search(html).groups()
    data = json.loads(raw)
    rows, ids = data['rows'], json.loads(IDS.search(html)[2])
    if not rows or not site.get('ok') or not site.get('rows'):
        raise Skip('samz 시간표가 비어 있어 그대로 둠')
    fresh = {r['code']: r for r in site['rows']}
    if not state:
        html, _ = link(html)
        return html, {'n': 0, 'last': fresh, 'writes': [], 'restored': 0, 'ids': {}}, []

    state = json.loads(json.dumps(state))
    last, n, notes = state['last'], state['n'], []
    seen_n = data.get('samz') or 0
    stale = seen_n < n
    base = dict(last)
    if stale:
        for w in reversed(state['writes']):
            if w['n'] > seen_n:
                base[w['code']] = w['old']
        state['restored'] = now
        notes.append('예전 파일로 덮여 samz에서 고친 것을 다시 넣음')
    # 되살린 직후에는 samz가 잠깐 옛 값을 읽었을 수 있다. 제자리로 올 때까지 새 값을 받지 않는다.
    elif now - state['restored'] < WAIT_AFTER_RESTORE:
        fresh = last

    # 선생님을 감췄거나 페이지를 닫은 지점은 건드리지 않는다.
    for branch in {r['branch'] for r in last.values()}:
        old = [r for r in last.values() if r['branch'] == branch]
        new = [r for r in fresh.values() if r['branch'] == branch]
        gone = [r for r in old if r['code'] not in fresh and label(r) not in {label(x) for x in new} and any(label(x) == label(r) for x in rows)]
        hidden = any(r['teacher'] for r in old) and not any(r['teacher'] for r in new)
        if hidden or len(gone) > max(3, len(old) * 0.2):
            print(f'::warning::{branch}: 한꺼번에 많이 달라져 그대로 둠')
            fresh = {c: r for c, r in fresh.items() if r['branch'] != branch} | {r['code']: r for r in old}

    def find(*items):
        for item in items:
            if item:
                hit = [r for r in rows if label(r) == label(item)]
                if len(hit) == 1:
                    return hit[0]
        return None

    keep, writes = {}, []
    live = {label(r) for r in fresh.values()}
    for code in sorted(set(base) | set(fresh)):
        old, new = base.get(code), fresh.get(code)
        if old == new:
            if new:
                keep[code] = new
            continue
        if new is None:
            row = find(old)
            if row and label(old) not in live:
                rows.remove(row)
                ids.pop(label(old), None)
                writes.append({'code': code, 'old': old, 'new': None})
                notes.append(f"내림: {label(old)}")
            continue
        if not CLOCK.match(new['student']):  # 요일마다 시간이 다른 반은 이 파일에 적을 수 없다
            print(f"::warning::시간이 여러 개라 적지 않음: {label(new)}")
            if old:
                keep[code] = old
            continue
        row = find(new, old)
        if old is None:
            keep[code] = new
            if not row:
                row = {**{k: v for k, v in new.items() if k != 'code'}, 'studentNote': length_note(new['student']), 'test': '', 'testNote': '', 'lecture': '', 'testMode': ''}
                rows.append(row)
                # 옛 파일에서 되살려도 바로 신청 주소(#beomeo/S01)가 바뀌지 않는다
                ids[label(new)] = state['ids'].setdefault(code, f"S{len(state['ids']) + 1:02d}")
                writes.append({'code': code, 'old': None, 'new': new})
                notes.append(f"추가: {label(new)}")
            continue
        if not row:  # 이 파일에서 이름·시간을 함께 고쳤거나 내린 반
            keep[code] = old
            continue
        kept, was, done = dict(new), label(row), []
        for field, parts in FIELDS.items():
            a, b, here = value(old, field), value(new, field), value(row, field)
            if a == b or here == b:
                continue
            if here != a:
                kept.update({k: old[k] for k in parts})
                continue
            row.update({k: new[k] for k in parts})
            if field == 'time':
                row.update(studentNote=length_note(new['student']), test='', testNote='', lecture='', testMode='')
            done.append(field)
        if old['enroll'] != new['enroll']:
            mark = None if sheet is None else sheet.get(label(new), '')
            want = '' if new['enroll'] in ('', mark) else new['enroll']
            if mark is None or row['enroll'] not in ('', want, old['enroll']):
                kept.update(enroll=old['enroll'], enrollLabel=old['enrollLabel'])
            elif row['enroll'] != want:
                row.update(enroll=want, enrollLabel=new['enrollLabel'] if want else '')
                done.append('enroll')
        keep[code] = kept
        if done:
            if {'name', 'teacher', 'target', 'subject', 'season'} & set(done):  # 묶음과 찾기 말
                row['group'] = new['group']
                for k in ('sf', 'tags', 'texts'):
                    row[k] = list(dict.fromkeys(new[k] + [x for x in row[k] if x not in old[k]]))
            if label(row) != was and was in ids:
                ids = {(label(row) if k == was else k): v for k, v in ids.items()}
            writes.append({'code': code, 'old': old, 'new': kept})
            notes.append(f"고침({', '.join(done)}): {label(row)}")

    if writes and not stale:
        state['n'] = n = n + 1
        state['writes'] = (state['writes'] + [{'n': n, **w} for w in writes])[-500:]
    elif writes:
        known = {(w['code'], json.dumps(w['new'], sort_keys=True)) for w in state['writes']}
        more = [w for w in writes if (w['code'], json.dumps(w['new'], sort_keys=True)) not in known]
        if more:
            state['n'] = n = n + 1
            state['writes'] = (state['writes'] + [{'n': n, **w} for w in more])[-500:]
    state['last'] = keep
    if writes or stale:
        data['samz'] = n
        dump = lambda v: json.dumps(v, ensure_ascii=False).replace('</', '<\\/')
        a, b = dump(data), dump(ids)
        html = DATA.sub(lambda m: m[1] + a + m[3], html, count=1)
        html = IDS.sub(lambda m: m[1] + b + m[3], html, count=1)
    html, linked = link(html)
    if linked:
        notes.append('samz 연결을 다시 넣음')
    return html, state, notes


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'h-academy-site-sync'}), timeout=40) as r:
        return json.load(r)


def main(page, state_path):
    site = get(SITE)
    try:
        listed = get(SHEET)
        sheet = {f"{r['지점']} · {r['신청서이름']}": 'closed' if '마감' in r['상태'] and '임박' not in r['상태'] else 'soon' if '임박' in r['상태'] else '' for r in listed['반']} if listed.get('ok') else None
    except Exception as error:  # 마감 상태만 다음으로 미룬다
        print(f'::warning::신청 목록을 읽지 못함({type(error).__name__})')
        sheet = None
    html = open(page, encoding='utf-8', newline='').read()
    state = json.load(open(state_path, encoding='utf-8')) if os.path.exists(state_path) else None
    try:
        out, state, notes = merge(html, state, site, sheet)
    except Skip as error:
        print(f'::warning::{error}')
        return
    if out != html:
        open(page, 'w', encoding='utf-8', newline='').write(out)
    json.dump(state, open(state_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=0, sort_keys=True)
    text = '\n'.join(notes) or ('samz 연결을 넣음' if out != html else '바뀐 것 없음')
    print(text)
    open(os.environ.get('NOTES', os.devnull), 'w', encoding='utf-8').write('samz에서 바뀐 반 반영\n\n' + text + '\n')


if __name__ == '__main__':
    main(*sys.argv[1:])
