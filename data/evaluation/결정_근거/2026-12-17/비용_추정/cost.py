"""Recompute stored synthetic evaluation usage only; no model or database calls."""
from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(sys.argv[1])
HERE = Path(__file__).resolve().parent
REF = "ad2958df"
BASE = "data/evaluation/agent_compare/2026-12-16-150/"
FIELDS = ("prompt_tokens", "cached_tokens", "completion_tokens")
MODEL = "gpt-6-luna"
manifest = []


def read(path, ref=REF):
    raw = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{ref}:{path}"])
    manifest.append(dict(commit=ref, path=path, sha256=sha256(raw).hexdigest()))
    return raw


def parsed(path, ref=REF):
    return json.loads(read(path, ref))


def costs(p, c, o, n=1, units=1):
    return [format(((p-c)*D(rate)+c*D("0.01")+o*D("0.50"))*units/D(1000000)/n, ".12f")
            for rate in ("0.10", "0.125")]


def summary(calls, n):
    totals = Counter()
    missing = []
    for call in calls:
        assert call["requested_model"] == MODEL
        u = call["usage"]
        if u:
            assert call["returned_model"] == MODEL
            assert u["prompt_tokens"]+u["completion_tokens"] == u["total_tokens"]
            assert 0 <= u["cached_tokens"] <= u["prompt_tokens"]
            totals.update({k: u[k] for k in FIELDS})
        else:
            assert call["rejected"] and call["error_class"]
            missing.append(dict(role=call["role"], error_class=call["error_class"]))
    p, c, o = (totals[k] for k in FIELDS)
    return dict(n=n, calls=len(calls), **{k: totals[k] for k in FIELDS},
                by_role=dict(sorted(Counter(x["role"] for x in calls).items())),
                missing_usage=missing, max_prompt_tokens=max((x["usage"]["prompt_tokens"] for x in calls if x["usage"]), default=0),
                cached_input_percent=format(D(c)*100/p, ".4f") if p else "0",
                usd_per_unit=costs(p,c,o,n), usd_per_unit_without_cache=costs(p,0,o,n))


def check_score(g, score):
    for k in ("n", "calls", *FIELDS):
        assert g[k] == score[k], (k, g[k], score[k])


def project(g):
    p,c,o = (g[k] for k in FIELDS)
    return dict(per_class_day=costs(p,c,o,g["n"]), per_school_day=costs(p,c,o,g["n"],3),
                per_class_month=costs(p,c,o,g["n"],22), per_school_month=costs(p,c,o,g["n"],66),
                per_school_month_without_cache=costs(p,0,o,g["n"],66))


def main():
    rate = json.loads((HERE/"aws_rate.json").read_text())["rows"][0]
    assert rate["Instance Type"] == "t3.large" and rate["Operating System"] == "Linux"
    assert rate["Tenancy"] == "Shared" and D(rate["PricePerUnit"]) == D("0.104")
    pricing = (HERE/"openai_pricing.md").read_text()
    assert "gpt-6-luna" in pricing and "$0.125" in pricing
    cases = {v["id"]:v for v in parsed(BASE+"cases.json")}
    result = dict(code_commit=REF, model=MODEL, checked_date="2026-12-17",
                  scenario=dict(schools=1,classes=3,children_per_class=20,school_days_per_month=22,
                                server_hours_per_day=24,server_hours_per_month=730),
                  rates_usd_per_million=dict(input="0.10",cached_input="0.01",write_30m="0.125",output="0.50"),
                  production_usage_measured=False,new_model_calls=0,product_api_calls=0,own_real={}, comparison={},current_comparison={})
    own_scores=parsed(BASE+"own-real/scores.json")
    for slot, label in enumerate(("A","legacy")):
        rows = [json.loads(line) for line in read(BASE+f"own-real/raw/live-{'A' if slot==0 else 'B'}-real.jsonl").splitlines()]
        rows = [row for row in rows if row["case_id"] not in ("science", "meal")]
        calls=[c for row in rows for step in row["steps"] for c in step.get("calls",[])]
        overall=summary(calls,len(rows));check_score(overall,own_scores["overall"][slot])
        out=dict(overall=overall)
        for prefix,category in (("N","알림장"),("Q","문의·민원")):
            selected=[];excluded=[];selected_calls=[];excluded_calls=[];all_calls=[];forty=[];n02=[]
            subset=[r for r in rows if r["case_id"].startswith(prefix)]
            for row in subset:
                events={e["id"]:e for e in cases[row["case_id"]]["event"]}
                for step in row["steps"]:
                    event=events[step["event_id"]]; cc=step["calls"];all_calls.extend(cc)
                    yes=(event.get("triggers")==["daily_note"] and "daily_note" not in step["unavailable"]) if prefix=="N" else event.get("request_types")==["inquiry"]
                    entry=dict(case=row["case_id"],rep=row["rep"],event=step["event_id"],
                               triggers=event.get("triggers",[]),request_types=event.get("request_types",[]),
                               unavailable=step["unavailable"],**summary(cc,1))
                    if yes:
                        assert not step["unavailable"]
                        if prefix=="N":
                            assert len(step["cards"])+step.get("batch_siblings",0)==20
                            if len(cc)==40: forty.append(cc)
                            if row["case_id"]=="N02":
                                assert Counter(c["role"] for c in cc)=={"DOCUMENT":20,"CHECKER":20}
                                n02.append(cc)
                        selected.append(entry);selected_calls.extend(cc)
                    else:
                        excluded.append(entry);excluded_calls.extend(cc)
            g=summary(selected_calls,len(selected));whole=summary(all_calls,len(subset))
            check_score(whole,own_scores["categories"][category][slot])
            assert whole["calls"]==g["calls"]+len(excluded_calls)
            out[prefix]=dict(category=whole,unit=g,selected_steps=selected,excluded_steps=excluded,
                             excluded_call_count=len(excluded_calls))
            if prefix=="N":
                out[prefix]["forty_calls"]=summary([c for cc in forty for c in cc],len(forty))
                out[prefix]["N02"]=summary([c for cc in n02 for c in cc],len(n02))
                out[prefix]["N02_runs"]=[summary(cc,1) for cc in n02]
        result["own_real"][label]=out
    # The shared-backend A/B comparison is separate from actual A/legacy product runs.
    top=parsed(BASE+"scores.json")
    for ref in ("3bb2032f","cd69b8bb"):
        assert read(BASE+"scores.json",ref)==read(BASE+"scores.json")
    shared={"A":[],"B":[]}
    for i in range(1,5):
        raw=read(BASE+f"raw/live-AB-chunk-{i}-of-4.jsonl")
        for line in raw.splitlines():
            row=json.loads(line)
            if row["case_id"] in ("science", "meal"):
                continue
            shared[row["design"]].append(row)
    for slot,label in enumerate(("A","B")):
        rows=shared[label]; cc=[c for row in rows for s in row["steps"] for c in s.get("calls",[])]
        g=summary(cc,len(rows));check_score(g,top["overall"][slot])
        result["comparison"][label]=g
    current_scores=parsed(BASE+"own-fixed/scores.json")
    current={"A":[],"B":[]}
    for i in range(1,5):
        for line in read(BASE+f"own-fixed/raw/live-AB-chunk-{i}-of-4.jsonl").splitlines():
            row=json.loads(line)
            if row["case_id"] not in ("science","meal"):
                current[row["design"]].append(row)
    for slot,label in enumerate(("A","B")):
        rows=current[label];cc=[c for row in rows for s in row["steps"] for c in s.get("calls",[])]
        g=summary(cc,len(rows));check_score(g,current_scores["overall"][slot])
        result["current_comparison"][label]=g
    a=result["own_real"]["A"]
    result["projection"]={k:project(g) for k,g in (("sample",a["N"]["unit"]),("N02",a["N"]["N02"]),("full_four",a["N"]["forty_calls"]))}
    fixed=D(rate["PricePerUnit"])*730
    result["server"]=dict(hour_usd=str(D(rate["PricePerUnit"])),day_usd=str(D(rate["PricePerUnit"])*24),month_usd=str(fixed))
    result["subtotal_month_N02"]=[format(fixed+D(x),".12f") for x in result["projection"]["N02"]["per_school_month"]]
    result["subtotal_day_N02"]=[format(D(result["server"]["day_usd"])+D(x),".12f") for x in result["projection"]["N02"]["per_school_day"]]
    result["full_four_vs_sample_ratio"]=[format(D(x)/D(y),".6f") for x,y in zip(a["N"]["forty_calls"]["usd_per_unit"],a["N"]["unit"]["usd_per_unit"])]
    result["subtotal_month_full_four"]=[format(fixed+D(x),".12f") for x in result["projection"]["full_four"]["per_school_month"]]
    result["subtotal_day_full_four"]=[format(D(result["server"]["day_usd"])+D(x),".12f") for x in result["projection"]["full_four"]["per_school_day"]]
    result["primary_projection"]="full_four"
    result["full_four_steps"]=[s for s in a["N"]["selected_steps"] if s["calls"]==40]
    assert sorted((s["case"],s["rep"]) for s in result["full_four_steps"])==[("N02",1),("N02",2),("N03",1),("N03",2)]
    same_files = ["agents/graphs/daily_note.py", "agents/graphs/answer.py", "agents/llm.py",
                  "apps/api/app/modules/documents/reply_service.py", "apps/api/app/modules/requests/runner.py"]
    result["same_files_since_product_commit"] = {path: read(path, "9216abb4")==read(path) for path in same_files}
    assert all(result["same_files_since_product_commit"].values())
    result["ancestry_to_baseline"] = {ref: subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", ref, REF]).returncode==0
                                      for ref in ("9216abb4", "39c6210e", "878dff4f", "a44ea965", "3bb2032f", "cd69b8bb")}
    result["source_manifest"]=manifest
    (HERE/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print("[TEST] Stored raw usage matches both score sets; 3 classes x 22 days recomputed; new model calls=0")


if __name__=="__main__":
    main()
