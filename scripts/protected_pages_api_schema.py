"""Sanitized schema capture for naturally-issued same-origin GET JSON responses."""
from __future__ import annotations
import json, re, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import websocket

DEBUG="http://127.0.0.1:9222"
TARGETS=Path("/tmp/shared-browser-targets.json")
OUT=Path("protected-pages-discovery")
PAGES=[
 ("sberkassa_exchange","https://sberkassa.site/exchange","sberkassa.site",{"/api/get_wallets"}),
 ("sberkassa_deals","https://sberkassa.site/deals#tab-3","sberkassa.site",{"/api/get_wallets","/api/get_deals","/public_deals/fetch"}),
 ("money_storage","https://storage.money/deals#tab-3","storage.money",{"/api/get_wallets","/api/get_deals","/public_deals/fetch"}),
]
SENSITIVE=re.compile(r"(?i)(email|phone|mobile|name|address|password|token|secret|cookie|auth|session|csrf|account|user.?id|ip|passport|wallet.?address)")
SAFE=re.compile(r"(?i)(currency|curr|symbol|code|rate|price|amount|sum|time|date|created|updated|status|direction|from|to|count|total|page|limit|offset|success|type|pair)$")

def now(): return datetime.now(timezone.utc).isoformat()

def schema(value,path="$",depth=0,out=None):
    if out is None: out={}
    if depth>12: return out
    typ=("null" if value is None else "boolean" if isinstance(value,bool) else "number" if isinstance(value,(int,float)) else "string" if isinstance(value,str) else "array" if isinstance(value,list) else "object" if isinstance(value,dict) else "other")
    e=out.setdefault(path,{"types":[],"occurrences":0,"sample":None})
    if typ not in e["types"]: e["types"].append(typ)
    e["occurrences"]+=1
    leaf=path.rsplit(".",1)[-1].replace("[]","")
    if e["sample"] is None and SAFE.search(leaf) and not SENSITIVE.search(leaf):
        if typ in ("number","boolean"): e["sample"]=value
        elif typ=="string" and len(value)<=48 and not re.search(r"@|\\d{7,}",value): e["sample"]=value
    if isinstance(value,dict):
        for k,v in value.items():
            if not SENSITIVE.search(str(k)): schema(v,path+"."+str(k),depth+1,out)
    elif isinstance(value,list):
        e["array_length"]=len(value)
        for v in value[:5]: schema(v,path+"[]",depth+1,out)
    return out

def send(ws,i,method,params=None):
    ws.send(json.dumps({"id":i,"method":method,"params":params or {}}))
    end=time.monotonic()+8
    while time.monotonic()<end:
        m=json.loads(ws.recv())
        if m.get("id")==i:
            if m.get("error"): raise RuntimeError("CDP command failed")
            return m.get("result",{})
    raise TimeoutError("CDP command timeout")

def inspect(key,url,host,allow,target_id):
    with urllib.request.urlopen(DEBUG+"/json/list",timeout=5) as r: targets=json.loads(r.read().decode())
    t=next((x for x in targets if x.get("id")==target_id and x.get("type")=="page"),None)
    if not t: raise RuntimeError("bound tab unavailable")
    ws=websocket.create_connection(t["webSocketDebuggerUrl"],timeout=15,suppress_origin=True)
    found=[]; errors=[]
    try:
        send(ws,1,"Network.enable",{"maxTotalBufferSize":2000000,"maxResourceBufferSize":500000})
        send(ws,2,"Page.enable"); send(ws,3,"Page.reload",{"ignoreCache":False})
        end=time.monotonic()+25; requests={}; command_id=10
        while time.monotonic()<end:
            try: m=json.loads(ws.recv())
            except websocket.WebSocketTimeoutException: continue
            method=m.get("method"); p=m.get("params",{})
            if method=="Network.requestWillBeSent":
                q=p.get("request",{}); u=urlsplit(q.get("url",""))
                if u.hostname==host and u.path in allow:
                    requests[p.get("requestId")]={"method":str(q.get("method","")).upper(),"path":u.path,"resource_type":p.get("type")}
            elif method=="Network.responseReceived":
                rid=p.get("requestId"); req=requests.get(rid)
                if not req or req["method"]!="GET": continue
                resp=p.get("response",{}); mime=str(resp.get("mimeType","")).lower(); status=int(resp.get("status",0) or 0)
                item={"method":"GET","path":req["path"],"resource_type":req["resource_type"],"status":status,"mime_type":mime,"body_status":"not_json_or_unavailable","schema":None}
                if "json" in mime and 200<=status<300:
                    try:
                        body=send(ws,command_id,"Network.getResponseBody",{"requestId":rid}); command_id+=1
                        raw=body.get("body","")
                        if body.get("base64Encoded"):
                            import base64
                            raw=base64.b64decode(raw).decode("utf-8","replace")
                        item["schema"]=schema(json.loads(raw)); item["body_status"]="SCHEMA_CAPTURED"
                    except Exception as exc:
                        item["body_status"]="BODY_UNAVAILABLE_OR_INVALID_JSON"
                        errors.append({"path":req["path"],"error_type":type(exc).__name__})
                found.append(item)
        grouped={}
        for item in found:
            k=(item["path"],item["status"],item["mime_type"])
            if k not in grouped: grouped[k]=item; item["observed_request_count"]=1
            else: grouped[k]["observed_request_count"]+=1
        return {"page_key":key,"requested_url":url,"captured_at_utc":now(),"request_inventory":list(grouped.values()),"errors":errors,
        "limitations":["Only naturally issued allowlisted same-origin GET requests are inspected.","One ordinary page reload is used to observe requests; no request is replayed.","Raw bodies are parsed in memory and discarded after schema extraction.","Sensitive-key branches and identifying string samples are omitted.","No UI-field mapping is asserted without independent evidence."]}
    finally: ws.close()

def main():
    targets=json.loads(TARGETS.read_text(encoding="utf-8")); OUT.mkdir(parents=True,exist_ok=True)
    print("API_SCHEMA_INSPECTION=STARTED",flush=True); results=[]
    for key,url,host,allow in PAGES:
        try: data=inspect(key,url,host,allow,targets[url])
        except Exception as exc: data={"page_key":key,"requested_url":url,"captured_at_utc":now(),"request_inventory":[],"errors":[{"error_type":type(exc).__name__}]}
        (OUT/(key+"-api-schema.json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        results.append(data); print("API_SCHEMA_PAGE=%s endpoints=%s errors=%s"%(key,len(data["request_inventory"]),len(data.get("errors",[]))),flush=True)
        time.sleep(2)
    lines=["# Sanitized API response schema inspection","", "Only page-originated GET responses from the explicit same-origin allowlist were inspected.","Raw bodies, headers, cookies, storage and identifying values were not persisted.",""]
    for data in results:
        lines += ["## "+data["page_key"],""]
        for x in data["request_inventory"]:
            lines.append("- GET %s: HTTP %s, MIME %s, %s, observations %s."%(x["path"],x["status"],x["mime_type"],x["body_status"],x.get("observed_request_count",1)))
            if x.get("schema"): lines.append("  - Schema paths: %s; detailed field/type inventory is in the JSON artifact."%len(x["schema"]))
        if not data["request_inventory"]: lines.append("No allowlisted JSON GET response schema was captured.")
        lines.append("")
    lines += ["## Interpretation limits","","- Endpoint presence does not prove it populates a specific UI component.","- No request was replayed and no UI control was changed.","- This is not a complete currency catalogue or a validated quote source."]
    (OUT/"API_SCHEMA_INSPECTION_REPORT.md").write_text("\\n".join(lines)+"\\n",encoding="utf-8")
    print("API_SCHEMA_INSPECTION_COMPLETE=YES",flush=True)
    return 0

if __name__=="__main__": raise SystemExit(main())
