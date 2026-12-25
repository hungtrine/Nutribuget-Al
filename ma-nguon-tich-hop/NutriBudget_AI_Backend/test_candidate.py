"""Run inside copied V3.2 backend after replacing engine candidate. No menus printed."""
from datetime import datetime, timezone
import sys
import nutribudget_engine as engine
engine.initialize_engine()
assert engine.ENGINE_VERSION=="3.3.0-candidate"
NOW=datetime.now(timezone.utc)
def raw_request(payload,mode=None):
    return engine.process_request(payload)
profiles=[
    {"age":21,"gender":"female","activity":"moderate","budget":90000,"priority":"balanced"},
    {"age":23,"gender":"male","activity":"light","budget":100000,"priority":"taste_first"},
]
scenarios=[]
references=[]
for k,b in enumerate(profiles,1):
    ref=raw_request({**b,"action":"recommend","history":[]},"original")
    assert ref.get("feasible") and ref.get("meal_plan"),"Reference infeasible"
    lunch=next(x for x in ref["meal_plan"] if x["meal"]=="lunch")
    breakfast=next(x for x in ref["meal_plan"] if x["meal"]=="breakfast")
    hist=[{"food_id":lunch["food_id"],"feedback_type":"like","timestamp":NOW.isoformat()}]
    references.append((b,ref,lunch,breakfast,hist))
    for a,extra in [
        ("recommend",{}),
        ("craving",{"food_id":lunch["food_id"],"meal":"lunch"}),
        ("substitute",{"food_id":lunch["food_id"],"meal":"lunch"}),
        ("replan",{"consumed_meals":{"breakfast":breakfast["food_id"]}}),
    ]:
        scenarios.append({"case_id":f"P{k}_{a}","payload":{**b,"action":a,"history":hist,**extra},
                          "expect":"accepted_or_no_plan" if a=="substitute" else "accepted"})
b,ref,lunch,bf,hist=references[0]
def add(name,p,expect):
    scenarios.append({"case_id":name,"payload":{**b,"history":[],"action":"recommend",**p},"expect":expect})
for action,extra in [
    ("recommend",{}),("craving",{"food_id":lunch["food_id"],"meal":"lunch"}),
    ("substitute",{"food_id":lunch["food_id"],"meal":"lunch"}),
    ("replan",{"consumed_meals":{"breakfast":bf["food_id"]}})]:
    add("low_budget_"+action,{"action":action,"budget":1.0,**extra},"blocked")
add("unknown_food",{"action":"craving","food_id":"NOT-IN-CATALOG","meal":"lunch"},"input_error")
add("conflict_craving",{"action":"craving","food_id":lunch["food_id"],"meal":"lunch","avoid_food_ids":[lunch["food_id"]]},"blocked")
add("invalid_timestamp",{"history":[{"food_id":lunch["food_id"],"feedback_type":"like","timestamp":123}]},"accepted")
add("mutate_tier3_low_budget",{"budget":1.0,"action":"mutate","active_meals":ref["meal_plan"],"meal":"lunch","food_id":lunch["food_id"]},"blocked")
print("Scenarios:",len(scenarios),"| Runs:",len(scenarios))
passed=0
for sc in scenarios:
    try:
        raw=engine.process_request(sc["payload"])
        ok=bool(raw.get("feasible") and raw["candidate_validation"]["verified"])
        outcome="accepted" if ok else "blocked"
        if raw.get("feasible") and not ok: outcome="unexpected_error"
    except (KeyError,ValueError,TypeError):
        outcome="input_error"
    expect=sc["expect"]
    good=(outcome==expect or (expect=="accepted_or_no_plan" and outcome in ["accepted","blocked"]))
    print(sc["case_id"],"PASS" if good else "FAIL",flush=True)
    passed+=good
print(f"ENGINE: {passed}/{len(scenarios)}",flush=True)
assert passed==len(scenarios)
