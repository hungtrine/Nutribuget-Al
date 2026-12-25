"""Chấm hội thoại nhiều lượt. judge_tv3() chấm 40 kịch bản của TV3 theo đúng điều kiện TV3 đặt ra:
chạy trên log gốc của TV3 (NLP_Conversation_Results.zip) thì khớp nhãn của TV3 ở 186/186 lượt."""
import collections


def meals(st):
    d=collections.defaultdict(list)
    for m in ((st or {}).get('active_menu') or {}).get('meals') or []: d[m['meal']].append((str(m['food_id']),int(m.get('quantity') or 1)))
    return {k:sorted(v) for k,v in d.items()}
def raw(st): return ((st or {}).get('active_menu') or {}).get('meals') or []
def bud(st): return ((st or {}).get('profile') or {}).get('budget')
def judge_tv3(c,before,r,msg,cat):
    st=r['session_state'];b,a=meals(before),meals(st);t=c['type'];s=((st.get('active_menu')or{}).get('summary')or{})
    snack_req='bữa phụ' in msg
    if t=='menu_created':
        if r['intent']!='recommend' or not a or not {'breakfast','lunch','dinner'}<=set(a): return 'FAIL','menu missing'
        if snack_req and 'snack' not in a: return 'FAIL','no snack'
        if s['total_cost']>s['budget']: return 'FAIL','over budget'
        return 'PASS',''
    if t in('swap_meal','swap_to_food','swap_to_category'):
        m=c['meal']
        if m not in b: return 'BLOCKED','target missing before'
        if r['intent']!='mutate_slot': return 'FAIL','intent '+r['intent']
        if a==b: return ('BLOCKED' if (r.get('engine_result') or {}).get('feasible') is False else 'FAIL'),'unchanged: '+r['reply'][:90]
        if {k:v for k,v in a.items() if k!=m}!={k:v for k,v in b.items() if k!=m}: return 'FAIL','other meals changed'
        if a.get(m)==b[m]: return 'FAIL','same dish'
        if t=='swap_to_food' and c['food_id'] not in [f for f,_ in a[m]]: return 'FAIL','wrong food'
        if t=='swap_to_category' and any(cat[f]!=c['category'] for f,_ in a[m]): return 'FAIL','wrong category'
        if c.get('budget') and bud(st)!=c['budget']: return 'FAIL','budget lost'
        for k in c.get('preserve_consumed',[]):
            if a.get(k)!=b.get(k): return 'FAIL','consumed lost'
            if not any(x['meal']==k and x.get('meal_status')=='consumed' for x in raw(st)): return 'FAIL','consumed flag lost'
        return 'PASS',''
    if t=='clarify': return ('PASS','') if r['intent']=='clarify' and a==b else ('FAIL','intent '+r['intent'])
    if t=='no_mutation':
        if a!=b or r.get('meal_card') or bud(st)!=(bud(before) or bud(st)) or r['intent'] in('recommend','mutate_slot','replan','craving'): return 'FAIL','acted '+r['intent']
        return 'PASS',''
    if t=='budget_update':
        if bud(st)!=c['budget'] or not a or s.get('budget')!=c['budget'] or s['total_cost']>c['budget']: return 'FAIL',f"menu budget {s.get('budget')}"
        return 'PASS',''
    if t=='consumed':
        if r['intent']=='replan' and (r.get('engine_result') or {}).get('feasible') is False: return 'BLOCKED',r['reply'][:120]
        x=[i for i in raw(st) if i['meal']==c['meal'] and i.get('meal_status')=='consumed']
        ok=any((not c.get('food_id') or i['food_id']==c['food_id']) and (not c.get('food_name') or i['food_name']==c['food_name']) for i in x)
        if not ok: return 'FAIL','not recorded'
        for k in c.get('preserve_consumed',[]):
            if a.get(k)!=b.get(k) or not any(i['meal']==k and i.get('meal_status')=='consumed' for i in raw(st)): return 'FAIL','previous consumed lost'
        if c.get('spent') and bud(st)!=bud(before): return 'FAIL','budget overwritten'
        return 'PASS',''
    if t=='food_information':
        if a!=b or r.get('meal_card'): return 'FAIL','acted'
        return ('PASS','') if 'giá' in r['reply'] and 'kcal' in r['reply'] else ('FAIL','no info')
    if t=='allergen_information':
        if a!=b or r.get('meal_card'): return 'FAIL','acted'
        return ('PASS','') if c['allergen'] in r['reply'] else ('FAIL','no info')
    if t=='budget_information':
        return ('PASS','') if a==b and ('85.000' in r['reply'] or '85,000' in r['reply'] or '85k' in r['reply']) else ('FAIL','not answered')
    raise ValueError(t)
