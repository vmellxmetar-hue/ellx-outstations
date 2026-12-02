import csv, io, json, pathlib, re, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone

P = pathlib.Path('docs/taf_archive.json')
UTC = timezone.utc

def resolve(base, day, hour, minute=0):
    candidates = []
    for offset in (-1, 0, 1):
        month = base.month + offset
        year = base.year + (month-1)//12
        month = (month-1)%12+1
        try:
            candidates.append(datetime(year, month, int(day), tzinfo=UTC)+timedelta(hours=int(hour), minutes=int(minute)))
        except ValueError:
            pass
    return min(candidates, key=lambda x: abs(x-base))

def parse(body):
    reader = csv.reader(io.StringIO(body.lstrip('\ufeff')))
    result = []
    for row in reader:
        if not row or row[0].strip().upper() != 'ELLX':
            continue
        if len(row) < 7:
            raise ValueError('Malformed Ogimet row')
        base = datetime(*map(int,row[1:6]),tzinfo=UTC)
        raw = ' '.join(','.join(row[6:]).strip().rstrip('=').split())
        m = re.search(r'\bELLX\s+(\d{2})(\d{2})(\d{2})Z\s+(\d{2})(\d{2})/(\d{2})(\d{2})\b',raw)
        if not m:
            raise ValueError('Unsupported TAF: '+raw)
        d,h,mi,sd,sh,ed,eh = m.groups()
        issue = resolve(base,d,h,mi)
        start = resolve(issue,sd,sh)
        end = resolve(start,ed,eh)
        if not timedelta(0) < end-start <= timedelta(hours=72):
            raise ValueError('Invalid validity: '+raw)
        result.append(dict(issue=issue.isoformat(),start=start.isoformat(),end=end.isoformat(),raw=raw))
    if not result:
        raise ValueError('No valid ELLX TAFs returned; archive unchanged')
    return result

def key(row):
    return (row['issue'], ' '.join(row['raw'].strip().rstrip('=').split()))

def main():
    old = json.loads(P.read_text()) if P.exists() else []
    now = datetime.now(UTC)
    begin = now-timedelta(days=1 if old else 7)
    if old:
        latest = max(datetime.fromisoformat(r['issue']) for r in old)
        begin = max(now-timedelta(days=7), min(begin,latest-timedelta(hours=6)))
    params = dict(icao='ELLX',begin=begin.strftime('%Y%m%d%H%M'),end=now.strftime('%Y%m%d%H%M'),lang='eng',header='yes')
    url = 'https://www.ogimet.com/cgi-bin/gettafor?'+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ELLX-TAF-Archive/9.0'}),timeout=60) as response:
        incoming = parse(response.read().decode('utf-8-sig'))
    merged = {key(r):r for r in old}
    for r in incoming:
        merged[key(r)] = r
    P.parent.mkdir(exist_ok=True)
    temp = P.with_suffix('.tmp')
    temp.write_text(json.dumps(sorted(merged.values(),key=key),indent=2)+'\n')
    temp.replace(P)
    print(f'Ogimet: {len(incoming)} received; {len(merged)-len(old)} net new; {len(merged)} archived')

if __name__ == '__main__':
    main()
