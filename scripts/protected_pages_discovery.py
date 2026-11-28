"""Passive read-only inventory of the three authenticated protected pages."""
from __future__ import annotations
import json, os, re, subprocess, sys, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

DEBUG="http://127.0.0.1:9222"
TARGETS=Path("/tmp/shared-browser-targets.json")
AUTH_STATUS=Path("/tmp/shared-browser-auth-status")
OUT=Path("protected-pages-discovery")
PAGES=[
 ("sberkassa_exchange","https://sberkassa.site/exchange","sberkassa-exchange-discovery.json"),
 ("sberkassa_deals","https://sberkassa.site/deals#tab-3","sberkassa-deals-discovery.json"),
 ("money_storage","https://storage.money/deals#tab-3","money-storage-discovery.json"),
]
SAFE_KEYS={"from","to","currency","currency_from","currency_to","pair","tab","page","offset","limit","sort","filter","lang","type"}
SECRET=re.compile(r"(?i)(token|secret|password|cookie|auth|session|csrf|code|email|phone|account|user.?id)")
EMAIL=re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
PHONE=re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")
EXPR = r"""(() => {
 const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0};
 const clean=s=>String(s||'').replace(/\s+/g,' ').trim().slice(0,400);
 const els=q=>Array.from(document.querySelectorAll(q)).filter(visible);
 const body=clean(document.body?.innerText||'');
 const controls=els('input,select,textarea,button,[role=button],[role=combobox],[role=listbox]');
 const selects=els('select').map(e=>({id:e.id,name:e.name,aria:e.getAttribute('aria-label'),selected:clean(e.selectedOptions?.[0]?.textContent),options:Array.from(e.options||[]).map(o=>({text:clean(o.textContent),value:clean(o.value),selected:o.selected}))}));
 const tables=els('table').map(t=>({caption:clean(t.caption?.textContent),headers:Array.from(t.querySelectorAll('thead th')).map(x=>clean(x.textContent)),row_count:t.querySelectorAll('tbody tr').length,first_rows:Array.from(t.querySelectorAll('tbody tr')).slice(0,5).map(r=>Array.from(r.cells).map(c=>clean(c.innerText)))}));
 const resources=performance.getEntriesByType('resource').map(e=>({name:e.name,initiatorType:e.initiatorType,durationMs:Math.round(e.duration),transferSize:e.transferSize||0,encodedBodySize:e.encodedBodySize||0,decodedBodySize:e.decodedBodySize||0}));
 const scripts=Array.from(document.scripts).map(s=>({src:s.src||null,type:s.type||'text/javascript',id:s.id||null,inline:!s.src,inlineLength:s.src?0:(s.textContent||'').length}));
 const nav=performance.getEntriesByType('navigation')[0];
 const lines=body.split(/[\n\r]+/).map(x=>x.trim()).filter(Boolean);
 return {
  url:location.href,title:document.title,readyState:document.readyState,bodyTextLength:body.length,
  headings:els('h1,h2,h3,h4,[role=heading]').map(e=>clean(e.innerText)),
  labels:els('label,th,[aria-label],[placeholder]').map(e=>clean(e.innerText||e.getAttribute('aria-label')||e.getAttribute('placeholder'))).filter(Boolean).slice(0,500),
  controls:controls.map(e=>({tag:e.tagName,type:e.type||null,id:e.id||null,name:e.name||null,role:e.getAttribute('role'),text:clean(e.innerText||e.getAttribute('aria-label')),disabled:!!e.disabled})).slice(0,500),
  selects,tables,links:els('a').slice(0,250).map(a=>({text:clean(a.innerText),href:a.href})),
  forms:els('form').map(f=>({action:f.action,method:(f.method||'get').toUpperCase(),fields:Array.from(f.querySelectorAll('input,select,textarea')).map(e=>({tag:e.tagName,type:e.type||null,name:e.name||null,id:e.id||null,placeholder:e.placeholder||null}))})),
  rateLikeText:lines.filter(x=>/(rate|курс|обмен|\d[.,]\d{2,}|\d{2,}\s*(₽|руб|usd|usdt))/i.test(x)).slice(0,120),
  currencyCodeCandidates:[...new Set(body.match(/[A-Z][A-Z0-9]{1,7}/g)||[])].slice(0,250),
  resources,scripts,frames:els('iframe').map(f=>({src:f.src,title:f.title,name:f.name})),
  navigation:nav?{type:nav.type,responseStatus:nav.responseStatus||0,domContentLoadedMs:Math.round(nav.domContentLoadedEventEnd),loadMs:Math.round(nav.loadEventEnd),transferSize:nav.transferSize||0}:null,
  serviceWorkerControlled:!!navigator.serviceWorker?.controller
 };
})()"""

def now(): return datetime.now(timezone.utc).isoformat()
def safe_url(raw):
 p=urlsplit(str(raw)); q=[]
 for k,v in parse_qsl(p.query,keep_blank_values=True):
  if SECRET.search(k): continue
  q.append({"name":k,"value":v[:100] if k.lower() in SAFE_KEYS else "[redacted]"})
 return {"origin":f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else "","path":p.path[:500],"query":q,"fragment":p.fragment[:100]}
def redact(x, key=""):
 if isinstance(x,str):
  if key in {"href","action","src"} and x.startswith(("http://","https://")): return safe_url(x)
  return PHONE.sub("[redacted-phone]",EMAIL.sub("[redacted-email]",x))
 if isinstance(x,list): return [redact(v) for v in x]
 if isinstance(x,dict): return {k:redact(v,k) for k,v in x.items()}
 return x
def call(ws,i,method,params=None):
 ws.send(json.dumps({"id":i,"method":method,"params":params or {}})); end=time.monotonic()+12
 while time.monotonic()<end:
  m=json.loads(ws.recv())
  if m.get("id")==i:
   if m.get("error"): raise RuntimeError("CDP command failed: "+method)
   return m.get("result",{})
 raise TimeoutError("CDP command timed out: "+method)
def capture(target_id,key,url):
 import websocket
 with urllib.request.urlopen(DEBUG+"/json/list",timeout=5) as r: targets=json.load(r)
 t=next((x for x in targets if x.get("id")==target_id and x.get("type")=="page"),None)
 if not t: raise RuntimeError("bound Chromium tab missing")
 ws=websocket.create_connection(t["webSocketDebuggerUrl"],timeout=15,suppress_origin=True)
 try:
  call(ws,1,"Runtime.enable")
  raw=call(ws,2,"Runtime.evaluate",{"expression":EXPR,"returnByValue":True,"awaitPromise":True}).get("result",{}).get("value")
  if not isinstance(raw,dict): raise RuntimeError("page DOM inventory unavailable")
  final=str(raw.get("url","")); parsed=urlsplit(final)
  if parsed.hostname not in {"sberkassa.site","storage.money"}: access="REDIRECTED_OUTSIDE_PROVIDER"
  elif any(x in parsed.path.lower() for x in ("login","auth","signin","oauth")): access="LOGIN_REQUIRED"
  elif raw.get("readyState")=="complete" and raw.get("bodyTextLength",0)>=20: access="PAGE_LOADED_AUTH_NOT_INDEPENDENTLY_PROVEN"
  else: access="PAGE_INCOMPLETE_OR_CHALLENGE"
  resources=[]; seen=set()
  for e in raw.get("resources",[]):
   n=e.get("name","")
   if n and n not in seen:
    seen.add(n); resources.append({"url":safe_url(n),"initiator_type":e.get("initiatorType"),"duration_ms":e.get("durationMs"),"transfer_size":e.get("transferSize"),"encoded_body_size":e.get("encodedBodySize"),"decoded_body_size":e.get("decodedBodySize")})
  for s in raw.get("scripts",[]):
   if s.get("src"): s["src"]=safe_url(s["src"])
  raw=redact(raw)
  return {"schema_version":1,"page_key":key,"requested_url":url,"final_url":safe_url(final),"captured_at_utc":now(),"page_access_classification":access,
   "page":raw,"resource_inventory":resources,
   "network_data_flow":{"observed_via":"PerformanceResourceTiming","request_methods":"not exposed by passive resource timing","response_bodies":"not captured","resource_count":len(resources),
    "limitations":["Resource timing does not expose request methods or response JSON schemas.","A resource entry alone does not prove which response populated a UI field."]},
   "currency_inventory_note":"All visible select options and uppercase code candidates are retained without pair filtering.",
   "errors":[],"evidence_confidence":"DOM_AND_RESOURCE_METADATA_ONLY"}
 finally: ws.close()
def main():
 print("PROTECTED_PAGES_DISCOVERY=STARTED",flush=True)
 print("DISCOVERY_MODE=PASSIVE_READ_ONLY_NO_QUOTE_COLLECTORS",flush=True)
 OUT.mkdir(parents=True,exist_ok=True)
 env={**os.environ,"SHARED_AUTH_TIMEOUT_SECONDS":"1800","SHARED_AUTH_STATUS_FILE":str(AUTH_STATUS)}
 auth=subprocess.run([sys.executable,"scripts/shared_browser_auth_probe.py"],env=env,check=False)
 if auth.returncode or not AUTH_STATUS.exists() or AUTH_STATUS.read_text().strip()!="ALL_THREE_TABS_AUTHENTICATED":
  print("DISCOVERY_BLOCKED=THREE_TAB_AUTH_NOT_CONFIRMED",flush=True); return 1
 try: bound=json.loads(TARGETS.read_text())
 except (OSError,json.JSONDecodeError): print("DISCOVERY_BLOCKED=TARGET_BINDINGS_MISSING",flush=True); return 1
 artifacts=[]
 for i,(key,url,filename) in enumerate(PAGES,1):
  print(f"DISCOVERY_PAGE_START={i}/3 key={key}",flush=True)
  try: data=capture(bound[url],key,url)
  except Exception as exc: data={"schema_version":1,"page_key":key,"requested_url":url,"captured_at_utc":now(),"page_access_classification":"CAPTURE_ERROR","errors":[{"type":type(exc).__name__,"message":str(exc)[:250]}],"evidence_confidence":"NONE"}
  (OUT/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
  artifacts.append(data); print(f"DISCOVERY_PAGE_SAVED={key} status={data['page_access_classification']}",flush=True); time.sleep(2)
 print("PROTECTED_PAGES_DOM_INVENTORY_COMPLETE=YES",flush=True)
 api=subprocess.run([sys.executable,"scripts/protected_pages_api_schema.py"],check=False)
 if api.returncode:
  print("API_SCHEMA_INSPECTION_FAILED=YES",flush=True)
  return api.returncode
 mapping=subprocess.run([sys.executable,"scripts/protected_pages_ui_mapping.py"],check=False)
 if mapping.returncode:
  print("API_UI_MAPPING_FAILED=YES",flush=True)
  return mapping.returncode
 lines=["# Protected pages discovery report","",f"Captured at UTC: {now()}","","Passive DOM/resource inventory plus sanitized schemas from naturally-issued same-origin GET JSON responses. Exchange captures all same-origin GET paths; Deals and Money Storage retain their explicit endpoint allowlist. No quote collectors, selector changes, form submissions, transactions, cookies, browser storage, authorization headers, or raw response bodies.",""]
 for a in artifacts:
  p=a.get("page",{})
  lines += [f"## {a['page_key']}",f"- Access classification: {a['page_access_classification']}",f"- Title: {p.get('title','unavailable')}",f"- Visible controls: {len(p.get('controls',[]))}",f"- Selects: {len(p.get('selects',[]))}",f"- Tables: {len(p.get('tables',[]))}",f"- Resource entries: {a.get('network_data_flow',{}).get('resource_count',0)}",f"- Currency candidates: {', '.join(p.get('currencyCodeCandidates',[])) or 'none detected'}",f"- Confidence: {a.get('evidence_confidence')}",""]
 lines += ["## Confirmed limitations","- DOM/resource metadata and sanitized GET response schemas are recorded; definitive UI-to-response mappings remain unproven unless independently correlated.","- No currency pairs or directions are assumed.","- A page load is not proof of account identity.","","## API schema inspection","See API_SCHEMA_INSPECTION_REPORT.md and the three per-page *-api-schema.json artifacts. These record GET response schemas only; UI mapping remains unproven unless independently correlated."]
 lines += ["", "## API-to-UI mapping", "See API_UI_MAPPING_REPORT.md and the three per-page *-api-ui-mapping.json artifacts. Currency-only matches are suggestive, not proof of complete dropdown catalogues; unresolved values remain explicitly reported."]
 (OUT/"PROTECTED_PAGES_DISCOVERY_REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
 print("PROTECTED_PAGES_DISCOVERY_ARTIFACTS=12",flush=True); print("PROTECTED_PAGES_DISCOVERY_COMPLETE=YES",flush=True)
 return 0
if __name__=="__main__": raise SystemExit(main())
