// Test logic frontend (không cần trình duyệt). Chạy: node tests/frontend/test_api_logic.js
// fixtures.json là phản hồi thật của backend V3.2 (70k đạt, 20k không đạt, lỗi 422/400).
const fs=require('fs'); const assert=require('assert');
const store={}; global.window={location:{protocol:'http:',pathname:'/app/',origin:'http://x'},NUTRIBUDGET_V3_DISHES:[]};
global.localStorage={getItem:k=>store[k]||null,setItem:(k,v)=>store[k]=v,removeItem:k=>delete store[k]};
const path=require('path'); const dir=path.join(__dirname,'..','..','nutribudget-chatbot','js');
eval(fs.readFileSync(dir+'/config.js','utf8')); global.window.NBConfig=window.NBConfig;
eval(fs.readFileSync(dir+'/api.js','utf8'));
const api=window.NutriBudgetAPI; const fx=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures.json'),'utf8'));
// 1 feasible card
let r=fx.ok; let p=api.mealCardToMenuPlan(r.meal_card,'balanced',{engineResult:r.engine_result,commitGuard:r.commit_guard});
assert.strictEqual(p.feasible,true,'ok card should be feasible'); console.log('PASS feasible card ->',p.feasible);
// 2 low budget card must NOT be feasible
r=fx.low; p=api.mealCardToMenuPlan(r.meal_card,'balanced',{engineResult:r.engine_result,commitGuard:r.commit_guard});
assert.strictEqual(p.feasible,false); console.log('PASS low-budget card ->',p.feasible,'|',p.statusReasons.join(' '));
// also without context (multiday tab path)
assert.strictEqual(api.mealCardToMenuPlan(r.meal_card).feasible,false); console.log('PASS low-budget card without context -> false');
// 3 tier3-like: engine feasible true but over budget
const t3=JSON.parse(JSON.stringify(fx.ok.meal_card)); t3.summary.total_cost=95000; t3.summary.budget=70000;
assert.strictEqual(api.mealCardToMenuPlan(t3,'balanced',{engineResult:{feasible:true,extra_budget:25000},commitGuard:{verified:true,checked_items:3}}).feasible,false);
console.log('PASS tier3 over-budget with feasible=true -> false');
// 4 commit guard mismatch
assert.strictEqual(api.mealCardToMenuPlan(fx.ok.meal_card,'b',{engineResult:fx.ok.engine_result,commitGuard:{verified:false,checked_items:3,mismatches:['x']}}).feasible,false); console.log('PASS commit guard mismatch -> false');
// 5 errors
const m422=api.formatApiError(422,fx.e422); assert(!m422.includes('[object')); assert(m422.includes('không được để trống')); console.log('PASS 422 ->',m422);
const m400=api.formatApiError(400,fx.e400); assert(m400.includes('Món ăn')); console.log('PASS 400 ->',m400);
console.log('PASS 422 budget ->',api.formatApiError(422,{detail:[{type:'greater_than',loc:['body','budget'],ctx:{gt:0}}]}));
// 6 session id required
assert.rejects(()=>api.requestChat({sessionId:'',message:'hi',profile:{}})).then(()=>console.log('PASS empty session_id rejected'));
assert.rejects(()=>api.requestChat({sessionId:'default_session',message:'hi',profile:{}})).then(()=>console.log('PASS default_session rejected'));
// 7 engine V3.3: candidate_validation.verified=false -> không đạt
assert.strictEqual(api.mealCardToMenuPlan(fx.ok.meal_card,'b',{engineResult:{...fx.ok.engine_result,candidate_validation:{verified:false,reasons:['all_pass','energy_pass']}},commitGuard:fx.ok.commit_guard}).feasible,false);
console.log('PASS V3.3 candidate_validation rejected -> false');
// 8 lịch nhiều ngày: ngày đạt -> đạt; đổi bữa bị từ chối giữ lịch cũ -> vẫn đạt; lịch bị từ chối / vượt tiền / thiếu kiểm định -> không đạt
const day={day:1,meals:fx.ok.meal_card.meals,summary:{total_cost:65000,budget:70000}}; const cg={verified:true,checked_items:28};
const md=(er,g=cg,d=day)=>api.assessMultidayCard(d,{engineResult:er,commitGuard:g}).feasible;
assert.strictEqual(md({action:'multiday',feasible:true,candidate_validation:{verified:true}}),true);
assert.strictEqual(md({action:'mutate',feasible:false,candidate_validation:{verified:false}}),true);
assert.strictEqual(md({action:'multiday',feasible:false,candidate_validation:{verified:false,reasons:[]}}),false);
assert.strictEqual(md({action:'multiday',feasible:true},cg,{...day,summary:{total_cost:75000,budget:70000}}),false);
assert.strictEqual(md({action:'multiday',feasible:true},{verified:false,checked_items:28}),false);
assert.strictEqual(md(null,null),false);
console.log('PASS multiday day status');
// 9 tài khoản mới không có bữa ăn mẫu; dữ liệu cũ thì bỏ đúng bữa mẫu, giữ bữa người dùng tự ghi hoặc đã sửa
const appSrc=fs.readFileSync(dir+'/app.js','utf8');
const block=appSrc.slice(appSrc.indexOf('function defaultAccountData('),appSrc.indexOf('function persistAccountData('));
const dish={id:'F1',name:'Bánh mỳ pate',price:15000,kcal:300};
const load=new Function('ALL_DISHES','DISHES_BY_ID','cfg','localStorage',block+'; return loadAccountData;')([dish,dish],{F1:dish},{STORAGE_KEYS:{ACCOUNT_PREFIX:'acc_'}},global.localStorage);
assert.deepStrictEqual(load('guest_demo','Khách').diary,[]); assert.deepStrictEqual(load('user_moi','Mới').diary,[]);
const sample={id:'dl_init_1',foodId:'F1',servings:1,cost:15000,kcal:300}; const own={...sample,id:'dl_1700000000000'};
const loadWith=diary=>{store.acc_cu=JSON.stringify({diary}); return load('cu','Cũ').diary;};
assert.deepStrictEqual(loadWith([own,sample]),[own]);
assert.deepStrictEqual(loadWith([{...sample,cost:20000}]),[{...sample,cost:20000}]);
console.log('PASS no sample meal in diary');
