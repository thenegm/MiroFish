"""Run one MiroFish simulation from start to finish through the local backend.

    backend/.venv/Scripts/python.exe my-simulations/run_simulation.py my-simulations/<name> [--rounds 24] [--report]

<name>/ holds question.txt (what to predict) and sources/ (.txt, .md or .pdf files).
Progress is kept in <name>/state.json: run the same command again to resume.
"""
import argparse, httpx, json, sys, time, os
ap=argparse.ArgumentParser(); ap.add_argument("folder"); ap.add_argument("--rounds",type=int,default=24); ap.add_argument("--report",action="store_true"); ap.add_argument("--url",default="http://127.0.0.1:5001")
args=ap.parse_args(); D=os.path.abspath(args.folder); BACKEND=os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","backend")
sys.stdout.reconfigure(encoding="utf-8",errors="replace")
P=os.path.join(D,"state.json"); st=json.load(open(P)) if os.path.exists(P) else {}
c=httpx.Client(base_url=args.url,timeout=300,headers={"Accept-Language":"en"})
T0=time.time()
def log(*a): print(f"[{time.time()-T0:5.0f}s]",*a,flush=True)
def save(**k): st.update(k); json.dump(st,open(P,"w"))
def call(m,u,**k):
    r=c.request(m,u,**k)
    try: j=r.json()
    except Exception: log("BAD",u,r.status_code,r.text[:300]); sys.exit(1)
    if not j.get("success"): log("FAILED",u,r.status_code,json.dumps(j,ensure_ascii=False)[:1200]); sys.exit(1)
    return j["data"]
def poll(f,limit):
    last=None; end=time.time()+limit
    while time.time()<end:
        s,msg,d=f()
        if (s,msg)!=last: log("  ",s,str(msg)[:160]); last=(s,msg)
        if s in("completed","ready"): return d
        if s in("failed","stopped","error"): log("STAGE FAILED",json.dumps(d,ensure_ascii=False)[:1500]); sys.exit(1)
        time.sleep(4)
    log("TIMED OUT"); sys.exit(1)
if "project" not in st:
    log("1 ontology")
    question=open(os.path.join(D,"question.txt"),encoding="utf-8").read().strip(); S=os.path.join(D,"sources")
    files=[("files",(n,open(os.path.join(S,n),"rb"))) for n in sorted(os.listdir(S)) if n.lower().endswith((".txt",".md",".pdf"))]
    if not question or not files: sys.exit("question.txt or sources/ is empty")
    d=call("POST","/api/graph/ontology/generate",files=files,data={"project_name":os.path.basename(D),"simulation_requirement":question})
    save(project=d["project_id"]); log("types",[e["name"] for e in d["ontology"]["entity_types"]])
if "graph" not in st:
    log("2 graph"); t=call("POST","/api/graph/build",json={"project_id":st["project"]})["task_id"]
    def f(): d=call("GET",f"/api/graph/task/{t}"); return d["status"],f'{d.get("progress")}% {d.get("message")}',d
    poll(f,900); g=call("GET",f'/api/graph/project/{st["project"]}')["graph_id"]
    d=call("GET",f"/api/graph/data/{g}"); log("nodes",len(d["nodes"]),"edges",len(d["edges"])); save(graph=g)
if "sim" not in st: save(sim=call("POST","/api/simulation/create",json={"project_id":st["project"],"graph_id":st["graph"],"enable_twitter":True,"enable_reddit":True})["simulation_id"])
if "prepared" not in st:
    log("3 people",st["sim"]); d=call("POST","/api/simulation/prepare",json={"simulation_id":st["sim"],"use_llm_for_profiles":True,"parallel_profile_count":2,"force_regenerate":True})
    if not d.get("already_prepared"):
        t=d["task_id"]
        def f(): d=call("POST","/api/simulation/prepare/status",json={"task_id":t,"simulation_id":st["sim"]}); return d["status"],f'{d.get("progress")}% {d.get("message")}',d
        poll(f,1200)
    save(prepared=True)
if "ran" not in st:
    N=args.rounds; SD=os.path.join(BACKEND,"uploads","simulations",st["sim"])
    def acts():
        n=[]
        for p in("twitter","reddit"):
            f=os.path.join(SD,p,"actions.jsonl")
            if os.path.exists(f):
                for l in open(f,encoding="utf-8"):
                    try: x=json.loads(l)
                    except ValueError: continue
                    if x.get("action_type") and x.get("round",0)>0: n.append((p,x["round"],x.get("agent_name"),x["action_type"],str((x.get("action_args") or {}).get("content",""))[:110]))
        return n
    log(f"4 simulate, {N} rounds"); call("POST","/api/simulation/start",json={"simulation_id":st["sim"],"platform":"parallel","max_rounds":N,"enable_graph_memory_update":True,"force":True})
    def f():
        d=call("GET",f'/api/simulation/{st["sim"]}/run-status'); s=d["runner_status"]
        done=d.get("twitter_completed") and d.get("reddit_completed") and d.get("twitter_current_round")==N and d.get("reddit_current_round")==N
        return ("completed" if done else s if s in("failed","stopped") else "running"),f'tw round {d.get("twitter_current_round")} rd round {d.get("reddit_current_round")} agent-chosen actions {len(acts())}',d
    poll(f,5400); A=acts(); log("AGENT-CHOSEN ACTIONS",len(A))
    for x in A: print("    ",x,flush=True)
    log("close",call("POST","/api/simulation/close-env",json={"simulation_id":st["sim"]}).get("success"))
    def g(): d=call("GET",f'/api/simulation/{st["sim"]}/run-status'); return d["runner_status"],"closing",d
    poll(g,240)
    if not A: log("STAGE FAILED: no agent-chosen actions"); sys.exit(1)
    save(ran=True)
if args.report and "report" not in st:
    log("5 report"); d=call("POST","/api/report/generate",json={"simulation_id":st["sim"],"force_regenerate":True}); t=d["task_id"]; save(report_pending=d.get("report_id"))
    def f(): d=call("POST","/api/report/generate/status",json={"task_id":t,"simulation_id":st["sim"]}); return d["status"],f'{d.get("progress")}% {d.get("message")}',d
    d=poll(f,1800); save(report=(d.get("result") or {}).get("report_id") or d.get("report_id") or st["report_pending"])
log("ALL DONE",st)
