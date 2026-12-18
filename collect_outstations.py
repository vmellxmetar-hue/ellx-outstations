
import argparse, json, re, urllib.request, urllib.parse
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from reference_taf import resolve

UTC=timezone.utc
AIRPORTS=('LEAL', 'LEMG', 'HEMA', 'HEGN', 'GCTS', 'LTAI', 'LEVC', 'LEPA', 'LPFR', 'DTTJ', 'GCLP', 'GCRR', 'GCFV', 'GVAC', 'GVNP', 'GVBA', 'GVSV', 'DTTA', 'GOBD', 'EFRO', 'LICA', 'LIEE', 'LIBD', 'LICJ', 'LICC', 'LIRN', 'LIRI', 'GCLA', 'LEJR', 'LEAM', 'LPPS', 'LPMA', 'LGRP', 'LTBJ', 'LGIR', 'LGSA', 'DTMB', 'DTNH', 'GMMX', 'LMML', 'GMAD', 'LEBB', 'LEBL', 'LPPT', 'LPPR', 'LEMD', 'EGCC', 'EGLC', 'EGPH', 'EIDW', 'EFHK', 'EKCH', 'LKPR', 'ENGM', 'LJLJ', 'EPKK', 'ESSA', 'LHBP', 'LIML', 'LIRQ', 'LIPZ', 'LIRF', 'LIPE', 'LIBP', 'LIMC', 'LOWW', 'LDZD', 'LDSP', 'LFPG', 'LFBD', 'LFMT', 'LFMN', 'LSGG', 'LROP', 'OMDW', 'EDDB', 'EDDH', 'EDDM')
ROOT=Path('docs/outstations')

class Reports(HTMLParser):
    def __init__(self):
        super().__init__(); self.active=False; self.parts=[]; self.reports=[]
    def handle_starttag(self,tag,attrs):
        if tag=='pre': self.active=True; self.parts=[]
    def handle_data(self,data):
        if self.active: self.parts.append(data)
    def handle_endtag(self,tag):
        if tag=='pre' and self.active:
            self.reports.append(' '.join(''.join(self.parts).strip().rstrip('=').split())); self.active=False

def parse_tafs(html,base,nil_reports=None,events=None):
    p=Reports(); p.feed(html); result={a:[] for a in AIRPORTS}
    for raw in p.reports:
        m=re.match(r'(?:TAF\s+)?(?:(?:AMD|COR)\s+)*([A-Z]{4})\s+(\d{2})(\d{2})(\d{2})Z\s+(\d{2})(\d{2})/(\d{2})(\d{2})\b',raw)
        event=re.match(r'(?:TAF\s+)?(?:(?:AMD|COR)\s+)*([A-Z]{4})\s+(\d{2})(\d{2})(\d{2})Z\s+(?:\d{4}/\d{4}\s+)?(NIL|CNL)$',raw)
        if event:
            a,d,h,mi,state=event.groups()
            if a in result:
                if events is not None: events[a].append(dict(issue=resolve(base,d,h,mi).isoformat(),raw=raw,status=state))
                if state=="NIL" and nil_reports is not None: nil_reports.append(raw)
            continue
        if not m:
            if re.match(r'(?:TAF\s+)?(?:(?:AMD|COR)\s+)*[A-Z]{4}\s+\d{6}Z\s+NIL$',raw):
                print('NIL forecast (not scored):',raw)
                if nil_reports is not None: nil_reports.append(raw)
                continue
            if raw.startswith('TAF '): print('Unsupported TAF:',raw)
            continue
        a,d,h,mi,sd,sh,ed,eh=m.groups()
        if a not in result: continue
        issue=resolve(base,d,h,mi); start=resolve(issue,sd,sh); end=resolve(start,ed,eh)
        if not timedelta(0)<end-start<=timedelta(hours=72): raise ValueError(raw)
        result[a].append(dict(issue=issue.isoformat(),start=start.isoformat(),end=end.isoformat(),raw=raw))
    return result

def get(url,params):
    req=urllib.request.Request(url+'?'+urllib.parse.urlencode(params),headers={'User-Agent':'ELLX-outstations/19.0'})
    with urllib.request.urlopen(req,timeout=90) as r: return r.read().decode('utf-8-sig')

def merge(a,name,rows,keys):
    if not rows: print(a,name,'NO REPORTS — archive unchanged'); return
    p=ROOT/a/name; p.parent.mkdir(parents=True,exist_ok=True)
    old=json.loads(p.read_text()) if p.exists() else []
    k=lambda r:tuple(r[x] for x in keys)
    merged={k(r):r for r in old}; merged.update({k(r):r for r in rows})
    tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(sorted(merged.values(),key=k),indent=2)+'\n'); tmp.replace(p)
    print(a,name,len(rows),'received;',len(merged),'archived')

def publish_status(source, started, counts, error=None, nil_reports=None):
    p=ROOT/'collection_status.json'
    p.parent.mkdir(parents=True,exist_ok=True)
    status=json.loads(p.read_text()) if p.exists() else {'schema_version':1}
    previous=status.get(source,{})
    covered=sorted(a for a,n in counts.items() if n)
    state='success' if not error else ('partial' if covered and len(covered)<len(AIRPORTS) else 'failed')
    finished=datetime.now(UTC).isoformat()
    entry=dict(status=state,attempted_utc=started,completed_utc=finished,
        last_success_utc=finished if state=='success' else previous.get('last_success_utc'),
        expected_airports=len(AIRPORTS),covered_airports=len(covered),
        missing_airports=sorted(set(AIRPORTS)-set(covered)),reports_received=sum(counts.values()),
        reports_by_airport=counts,error=error,provider='AWC' if source=='metar' else 'Ogimet')
    if source=='taf': entry['nil_reports']=sorted(set(nil_reports or []))
    status[source]=entry
    tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(status,indent=2)+'\n'); tmp.replace(p)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--sample',type=Path); ap.add_argument('--source', choices=['metar','taf','both'], default='both'); args=ap.parse_args()
    now=datetime.now(UTC)
    failures=[]
    if args.source in ('taf','both'):
        started=datetime.now(UTC).isoformat(); counts={}; nil_reports=[]; error=None
        try:
            if args.sample:
                html=args.sample.read_text()
                stamp=re.search(r'Query made at (\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}) UTC',html)
                if not stamp: raise ValueError('Sample query timestamp missing')
                now=datetime.strptime(stamp.group(1),'%m/%d/%Y %H:%M:%S').replace(tzinfo=UTC)
            else:
                now=now.replace(minute=0,second=0,microsecond=0)
                begin=now-timedelta(hours=24)
                html=get('https://www.ogimet.com/display_metars2.php',dict(lang='en',lugar=','.join(AIRPORTS),tipo='ALL',ord='REV',nil='SI',fmt='html',ano=begin.strftime("%Y"),mes=begin.strftime("%m"),day=begin.strftime("%d"),hora=begin.strftime("%H"),anof=now.strftime("%Y"),mesf=now.strftime("%m"),dayf=now.strftime("%d"),horaf=now.strftime("%H"),minf=now.strftime("%M"),send='send'))
            if re.search(r"Bad date argument",html,re.I): raise ValueError("Ogimet: Bad date argument")
            events={a:[] for a in AIRPORTS}
            parsed=parse_tafs(html,now,nil_reports,events)
            for a,rows in events.items():
                if rows: merge(a,"taf_status_archive.json",rows,("issue","raw"))
            if not any(parsed.values()): raise ValueError('No valid TAF reports')
            for a,rows in parsed.items():
                merge(a,'taf_archive.json',rows,('issue','raw'))
                counts[a]=len(rows)
            missing=[a for a,rows in parsed.items() if not rows]
            print(f'TAF coverage: {len(AIRPORTS)-len(missing)}/{len(AIRPORTS)}')
            if missing: raise ValueError('Missing TAF airports: '+', '.join(missing))
        except Exception as e:
            print('TAF failed:',e); failures.append('TAF'); error=str(e)
        finally:
            if not args.sample: publish_status('taf',started,counts,error,nil_reports)

    if not args.sample and args.source in ('metar','both'):
        started=datetime.now(UTC).isoformat(); counts={}; error=None
        try:
            # TEMPORARY 24-HOUR BATCHED METAR RECOVERY
            incoming=[]
            for i in range(0,len(AIRPORTS),10):
                batch=AIRPORTS[i:i+10]
                if i:
                    time.sleep(65)
                reports=json.loads(get(
                    'https://aviationweather.gov/api/data/metar',
                    dict(ids=','.join(batch),format='json',hours=24)
                ))
                incoming.extend(reports)
                times=[
                    datetime.fromtimestamp(x['obsTime'],UTC)
                    if isinstance(x['obsTime'],(int,float))
                    else datetime.fromisoformat(x['obsTime'].replace('Z','+00:00')).astimezone(UTC)
                    for x in reports if x.get('obsTime') is not None
                ]
                print(f'Batch {i//10+1}: {len(reports)} METARs received',flush=True)
                if times:
                    print('Observation range:',min(times).isoformat(),'to',max(times).isoformat(),flush=True)
            print(f'Total METARs received: {len(incoming)}',flush=True)
            # END TEMPORARY RECOVERY

            missing=[]
            for a in AIRPORTS:
                rows=[]
                for x in incoming:
                    if x.get('icaoId')!=a or not x.get('rawOb') or x.get('obsTime') is None: continue
                    t=x['obsTime']; t=datetime.fromtimestamp(t,UTC) if isinstance(t,(int,float)) else datetime.fromisoformat(t.replace('Z','+00:00')).astimezone(UTC)
                    rows.append(dict(utc=t.isoformat(),metar=x['rawOb'],temperature_c=x.get('temp'),wind_kt=x.get('wspd'),visibility=x.get('visib'),qnh_hpa=x.get('altim')))
                merge(a,'archive.json',rows,('utc','metar'))
                counts[a]=len(rows)
                if rows:
                    print(a,'Observation range:',min(r['utc'] for r in rows),'to',max(r['utc'] for r in rows))
                if not rows: missing.append(a)
            print(f'METAR coverage: {len(AIRPORTS)-len(missing)}/{len(AIRPORTS)}')
            if missing: raise ValueError('Missing METAR airports: '+', '.join(missing))
        except Exception as e:
            print('METAR failed:',e); failures.append('METAR'); error=str(e)
        finally:
            publish_status('metar',started,counts,error)
    if failures: raise SystemExit('Failed sources: '+', '.join(failures))

if __name__=='__main__': main()
