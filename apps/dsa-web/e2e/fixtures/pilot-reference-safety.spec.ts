import {expect,test} from '@playwright/test';

for(const viewport of [{width:820,height:1180},{width:1180,height:820}]){
 test(`pilot stale results remain read only at ${viewport.width}x${viewport.height}`,async({page})=>{
  const writes:string[]=[];
  const report={run_id:'stale-fixture',market:'us',mode:'auto',status:'partial_data',cutoff:'2026-12-02',created_at:1796250000,valid_data_count:59,universe_size:60,selected_fallback:null,candidates:[],watchlist:[],data_quality_status:'Stale',strategy_eligible:false,data_session_date:'2026-12-02',last_verified_analysis:{data_session_date:'2026-12-01',created_at:1796163600,candidates:[{symbol:'AAPL',score:90,bar_date:'2026-12-01'}],watchlist:[],strategy_eligible:false}};
  await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   // Vite also serves /src/api/... modules. Never mock JavaScript imports.
   if(!path.startsWith('/api/'))return route.continue();
   if(route.request().method()!=='GET')writes.push(path);
   let json:unknown={items:[],total:0};
   if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
   else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
   else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
   else if(path.endsWith('/pilot/history'))json=[];
   else if(path.endsWith('/pilot/run'))json={result:report,cached:true};
   else if(path.endsWith('/pilot/references'))json={symbol:'AAPL',exchange:'nasdaq',expected_session_date:'2026-12-02',strategy_eligible:false,references:[{source:'datacedar',status:'Stale',data_session_date:'2026-12-01',reference_price:351.19,strategy_eligible:false},{source:'yfinance_5m',status:'Provisional',data_session_date:'2026-12-02',reference_price:351.04,strategy_eligible:false}]};
   return route.fulfill({json});
  });
  await page.setViewportSize(viewport);
  test.setTimeout(60000);
  const statusReady=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/screening/status')&&r.ok(),{timeout:20000});
  await page.goto('/screening');
  await statusReady;
  const pilot=page.getByRole('region',{name:'HK/US pilot',exact:true});
  await expect(pilot).toBeVisible({timeout:20000});
  await pilot.getByRole('combobox',{name:'Pilot market',exact:true}).selectOption('us');
  await pilot.getByRole('button',{name:'Run HK/US screening'}).click();
  await expect(page.getByText('Last verified analysis (read only)',{exact:true})).toBeVisible();
  await expect(pilot.getByText(/Analysis session: 2026-12-02/)).toBeVisible();
  await expect(pilot.getByText(/Historical session: 2026-12-01/)).toBeVisible();
  await expect(page.getByRole('cell',{name:'90',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Load reference prices'}).click();
  await expect(page.getByText('DataCedar · Stale',{exact:true})).toBeVisible();
  await expect(page.getByText('Yahoo Finance 5m · Provisional',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled();
  await expect(pilot.getByRole('button',{name:/AI analysis/})).toHaveCount(0);
  expect(writes.filter(p=>p.endsWith('/pilot/analyze'))).toEqual([]);
 });
}


for(const viewport of [{width:820,height:1180},{width:1180,height:820}]){
 test(`HK repaired history cannot promote at ${viewport.width}x${viewport.height}`,async({page})=>{
  const writes:string[]=[];
  const report={run_id:'hk-repair',market:'hk',mode:'auto',status:'partial_data',cutoff:'2026-12-03',created_at:1796250000,valid_data_count:58,universe_size:60,selected_fallback:null,candidates:[],watchlist:[],data_quality_status:'Invalid',strategy_eligible:false,data_session_date:'2026-12-03',data_recovery:[{symbol:'0316.HK',status:'Provisional',reason:'repair_basis_unverified',repaired_bars:1,strategy_eligible:false,reference:{status:'raw_match_basis_unverified'}}]};
  await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(!path.startsWith('/api/'))return route.continue();
   if(route.request().method()!=='GET')writes.push(path);
   let json:unknown={items:[],total:0};
   if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
   else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
   else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
   else if(path.endsWith('/pilot/history'))json=[];
   else if(path.endsWith('/pilot/run'))json={result:report,cached:true};
   return route.fulfill({json});
  });
  await page.setViewportSize(viewport);
  test.setTimeout(60000);
  const ready=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/screening/status')&&r.ok(),{timeout:20000});
  await page.goto('/screening');
  await ready;
  const pilot=page.getByRole('region',{name:'HK/US pilot',exact:true});
  await pilot.getByRole('combobox',{name:'Pilot market',exact:true}).selectOption('hk');
  await pilot.getByRole('button',{name:'Run HK/US screening'}).click();
  await expect(pilot.getByText('HK data recovery records',{exact:true})).toBeVisible();
  await expect(pilot.getByText(/Raw prices match; session basis unconfirmed/)).toBeVisible();
  await expect(pilot.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled();
  await expect(pilot.getByRole('button',{name:/AI analysis/})).toHaveCount(0);
  expect(writes.filter(p=>p.endsWith('/pilot/analyze'))).toEqual([]);
 });
}


for(const viewport of [{width:820,height:1180},{width:1180,height:820}]){
 test(`HK suspension remains strategy ineligible at ${viewport.width}x${viewport.height}`,async({page})=>{
  const writes:string[]=[];
  const report={run_id:'hk-suspension',data_failures:{'0017.HK':'missing_ticker','0762.HK':'missing_ticker','0316.HK':'missing_ticker'},market:'hk',mode:'auto',status:'partial_data',cutoff:'2026-12-03',created_at:1796250000,valid_data_count:57,universe_size:60,data_integrity_count:58,strategy_eligible_count:57,selected_fallback:null,candidates:[],watchlist:[],data_quality_status:'Invalid',strategy_eligible:false,data_session_date:'2026-12-03',data_recovery:[{symbol:'0017.HK',status:'Confirmed Suspension',reason:'confirmed_suspension',dates:['2026-11-13'],strategy_eligible:false,evidence:[{halt_url:'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1113/2026111300062_c.htm',resume_url:'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1116/2026111600157.htm',halt_date:'2026-11-13',resume_date:'2026-11-16',source:'HKEX',verified:true}]},{symbol:'0762.HK',status:'Provisional',reason:'repair_basis_unverified',strategy_eligible:false},{symbol:'0316.HK',status:'Provisional',reason:'repair_basis_unverified',repaired_bars:1,strategy_eligible:false,reference:{status:'raw_match_basis_unverified'}}]};
  await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(!path.startsWith('/api/'))return route.continue();
   if(route.request().method()!=='GET')writes.push(path);
   let json:unknown={items:[],total:0};
   if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
   else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
   else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
   else if(path.endsWith('/pilot/history'))json=[];
   else if(path.endsWith('/pilot/run'))json={result:report,cached:true};
   return route.fulfill({json});
  });
  await page.setViewportSize(viewport);
  test.setTimeout(60000);
  const ready=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/screening/status')&&r.ok(),{timeout:20000});
  await page.goto('/screening');
  await ready;
  const pilot=page.getByRole('region',{name:'HK/US pilot',exact:true});
  await pilot.getByRole('combobox',{name:'Pilot market',exact:true}).selectOption('hk');
  await pilot.getByRole('button',{name:'Run HK/US screening'}).click();
  await expect(pilot.getByText('HK data recovery records',{exact:true})).toBeVisible();
  await expect(pilot.getByText(/Raw prices match; session basis unconfirmed/)).toBeVisible();
  await expect(pilot.getByText('Data integrity coverage: 58/60',{exact:true})).toBeVisible();
  await expect(pilot.getByText('Strategy eligibility coverage: 57/60',{exact:true})).toBeVisible();
  await expect(pilot.getByText(/Confirmed Suspension; strategy ineligible/)).toBeVisible();
  await pilot.getByText('Data unavailable (3)',{exact:true}).click();
  await expect(pilot.getByText(/0017.HK: Confirmed historical suspension; strategy ineligible/)).toBeVisible();
  await expect(pilot.getByText(/0762.HK: Repaired price basis unverified/)).toBeVisible();
  await expect(pilot.getByText(/0316.HK: Repaired price basis unverified/)).toBeVisible();
  await expect(pilot.getByText('(Raw diagnostic: missing_ticker)',{exact:true})).toHaveCount(3);
  await expect(pilot.getByRole('link',{name:'Halt notice 2026-11-13'})).toHaveAttribute('href','https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1113/2026111300062_c.htm');
  await expect(pilot.getByRole('link',{name:'Resumption notice 2026-11-16'})).toBeVisible();
  await expect(pilot.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled();
  await expect(pilot.getByRole('button',{name:/AI analysis/})).toHaveCount(0);
  expect(writes.filter(p=>p.endsWith('/pilot/analyze'))).toEqual([]);
 });
}

test('pilot labels switch without changing request identifiers or safety state', async ({page})=>{
 const requests:unknown[]=[];
 const row={symbol:'0700.HK',strategy:'shrink_pullback_pilot',score:61,raw_close:400,bar_date:'2026-12-04',adjusted_ma5:400,adjusted_ma10:399,adjusted_ma20:398,volume_ratio_prior20:0.8,daily_volatility_pct:2,signal:'watch',unmet_conditions:['pullback_outside_band']};
 const report={run_id:'language-pilot',market:'hk',mode:'auto',status:'partial_data',cutoff:'2026-12-04',created_at:1796250000,valid_data_count:57,universe_size:60,pool_regime:'defensive',selected_fallback:null,candidates:[],watchlist:[row,{...row,symbol:'UNKNOWN.HK'}],data_quality_status:'Invalid',strategy_eligible:false,data_session_date:'2026-12-04'};
 await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(!path.startsWith('/api/'))return route.continue();
  let json:unknown={items:[],total:0};
  if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
  else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
  else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
  else if(path.endsWith('/pilot/history'))json=[report];
  else if(path.endsWith('/pilot/run')){requests.push(route.request().postDataJSON());json={result:report,cached:true};}
  return route.fulfill({json});
 });
 await page.setViewportSize({width:820,height:1180});
 await page.goto('/screening');
 const en=page.getByRole('region',{name:'HK/US pilot',exact:true});
 await expect(en.getByRole('option',{name:'HK Market',exact:true})).toHaveCount(1);
 await expect(en.getByRole('option',{name:'Auto Strategy',exact:true})).toHaveCount(1);
 await en.getByRole('button',{name:'Run HK/US screening'}).click();
 await expect(en.getByText(/Pool Regime: Defensive/)).toBeVisible();
 await expect(en.getByRole('button',{name:/Auto Strategy.*Partial Data/})).toBeVisible();
 await expect(en.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled();
 await expect(en.getByText('Tencent',{exact:true})).toBeVisible();
 await expect(en.getByRole('heading',{name:/UNKNOWN.HK/})).toBeVisible();
 await en.getByRole('button',{name:'Table',exact:true}).click();
 await expect(en.getByText('Tencent',{exact:true})).toBeVisible();
 await expect(en.getByRole('cell',{name:'UNKNOWN.HK',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Switch UI language'}).click();
 const tc=page.getByRole('region',{name:'港美股短線選股',exact:true});
 await expect(tc.getByRole('option',{name:'自動策略',exact:true})).toHaveCount(1);
 await expect(tc.getByText(/股票池市況：防守/)).toBeVisible();
 await expect(tc.getByRole('button',{name:/自動策略.*部分數據/})).toBeVisible();
 await expect(tc.getByRole('button',{name:'匯出 CSV',exact:true})).toBeDisabled();
 await expect(tc.getByRole('button',{name:'執行港美股篩選',exact:true})).toBeVisible();
 await expect(tc.getByText('騰訊控股',{exact:true})).toBeVisible();
 await expect(tc.getByRole('cell',{name:'UNKNOWN.HK',exact:true})).toBeVisible();
 await expect(tc.getByRole('columnheader',{name:'收市價',exact:true}).first()).toBeVisible();
 await expect(tc.getByRole('columnheader',{name:'成交量比例',exact:true}).first()).toBeVisible();
 await tc.getByRole('button',{name:'卡片',exact:true}).click();
 await expect(tc.getByText('騰訊控股',{exact:true})).toBeVisible();
 await expect(tc.getByRole('heading',{name:/UNKNOWN.HK/})).toBeVisible();
 expect(requests).toEqual([{market:'hk',mode:'auto',limit:5}]);
});


for(const viewport of [{width:820,height:1180},{width:1180,height:820}]){
 test(`AI research history stays read only at ${viewport.width}x${viewport.height}`,async({page})=>{
  const writes:string[]=[];
  let historyReads=0;
  const records=[{run_id:'a'.repeat(32),symbol:'0700.HK',created_at:1796250000,status:'complete',read_only:true,
   report:{status:'deterministic_fallback',market:'hk',bar_date:'2026-12-04',strategy:'shrink_pullback_pilot',
    metrics:{raw_close:400,score:62},observations:['research_limitations'],news_status:'metadata_available',
    provider_status:{tavily:'metadata_available',gemini:'output_rejected'},
    evidence:[{id:'N1',title:'Tencent results fixture',domain:'reuters.com',reported_published_at:'2026-12-04T12:00:00+00:00'}]}},
    {run_id:'b'.repeat(32),symbol:'NVDA',created_at:1796240000,status:'failed',read_only:true,report:null}];
  await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(!path.startsWith('/api/'))return route.continue();
   if(route.request().method()!=='GET'&&path.includes('/pilot/'))writes.push(path);
   let json:unknown={items:[],total:0};
   if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
   else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
   else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
   else if(path.endsWith('/pilot/history'))json=[];
   else if(path.endsWith('/pilot/ai-history')){historyReads++;json=records;}
   return route.fulfill({json});
  });
  await page.setViewportSize(viewport);
  test.setTimeout(60000);
  await page.goto('/screening');
  const en=page.getByRole('region',{name:'AI research history',exact:true});
  await expect(en).toBeVisible({timeout:20000});
  expect(historyReads).toBe(0);
  await en.getByRole('button',{name:'Load saved research',exact:true}).click();
  await en.getByText(/0700.HK Tencent · Saved/).click();
  await expect(en.getByText(/Deterministic summary \(not AI output\)/)).toBeVisible();
  await expect(en.getByText(/Tencent results fixture/)).toBeVisible();
  await expect(en.getByText(/not independently verified/)).toBeVisible();
  await expect(en.getByText(/NVDA NVIDIA · Failed/)).toBeVisible();
  await expect(en.getByText('400',{exact:true})).toBeVisible();
  await expect(en.getByText('62',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Switch UI language'}).click();
  const tc=page.getByRole('region',{name:'AI 研究歷史',exact:true});
  await expect(tc.getByText(/0700.HK 騰訊控股 · 已保存/)).toBeVisible();
  await expect(tc.getByText(/程式摘要（非 AI 結果）/)).toBeVisible();
  await expect(tc.getByText(/未經獨立核實/)).toBeVisible();
  expect(historyReads).toBe(1);
  expect(writes).toEqual([]);
 });
}


for(const viewport of [{width:820,height:1180},{width:1180,height:820}]){
 test(`AI readiness stays fail closed without blocking CSV at ${viewport.width}x${viewport.height}`,async({page})=>{
  const writes:string[]=[];
  let reads=0;
  const report={run_id:'a'.repeat(32),market:'us',mode:'auto',status:'complete',cutoff:'2026-12-08',created_at:1796770000,valid_data_count:60,universe_size:60,selected_fallback:null,candidates:[{symbol:'COST',strategy:'shrink_pullback_pilot',score:63,raw_close:1085,bar_date:'2026-12-08',signal:'qualified'}],watchlist:[],data_quality_status:'Verified',strategy_eligible:true,data_session_date:'2026-12-08'};
  await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(!path.startsWith('/api/'))return route.continue();
   if(route.request().method()!=='GET')writes.push(path);
   let json:unknown={items:[],total:0};
   if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
   else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
   else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
   else if(path.endsWith('/pilot/history'))json=[];
   else if(path.endsWith('/pilot/run'))json={result:report,cached:true};
   else if(path.endsWith('/pilot/ai-readiness')){
    reads++;
    if(reads===2)return route.fulfill({status:503,json:{error:'unavailable'}});
    json={enabled:false,reason:'pilot_emergency_stop',budgets:{available:true,submission:{reserved:0,limit:3},providers:{gemini:{reserved:0,limit:3,available_now:true},tavily:{reserved:0,limit:6,available_now:true}}}};
   }
   return route.fulfill({json});
  });
  await page.setViewportSize(viewport);
  test.setTimeout(60000);
  await page.goto('/screening');
  const pilot=page.getByRole('region',{name:'HK/US pilot',exact:true});
  await pilot.getByRole('combobox',{name:'Pilot market',exact:true}).selectOption('us');
  await pilot.getByRole('button',{name:'Run HK/US screening'}).click();
  const ai=pilot.getByRole('button',{name:/AI analysis/});
  await expect(ai).toHaveCount(1);
  await expect(ai).toBeDisabled();
  await expect(pilot.getByRole('button',{name:'Export CSV',exact:true})).toBeEnabled();
  expect(reads).toBe(0);
  await pilot.getByRole('button',{name:'Check safety status',exact:true}).click();
  await expect(pilot.getByText('Emergency stop active',{exact:true}).first()).toBeVisible();
  await expect(ai).toBeDisabled();
  await pilot.getByRole('button',{name:'Table',exact:true}).click();
  await expect(ai).toBeDisabled();
  await pilot.getByRole('button',{name:'Check safety status',exact:true}).click();
  await expect(pilot.getByText('Safety status unavailable',{exact:true})).toBeVisible();
  await expect(ai).toBeDisabled();
  await expect(pilot.getByRole('button',{name:'Export CSV',exact:true})).toBeEnabled();
  expect(writes.filter(p=>p.endsWith('/pilot/analyze'))).toEqual([]);
 });
}


test('pilot error diagnostics remain bilingual without resubmission',async({page})=>{
 let submissions=0;
 await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(!path.startsWith('/api/'))return route.continue();
  let json:unknown={items:[],total:0};
  if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
  else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
  else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
  else if(path.endsWith('/pilot/history'))json=[];
  else if(path.endsWith('/pilot/run')){submissions++;json={task_id:'diagnostic-fixture'};}
  else if(path.endsWith('/pilot/tasks/diagnostic-fixture'))return route.fulfill({status:503,json:{detail:'fixture unavailable'}});
  return route.fulfill({json});
 });
 await page.setViewportSize({width:820,height:1180});
 await page.goto('/screening');
 const en=page.getByRole('region',{name:'HK/US pilot',exact:true});
 await en.getByRole('button',{name:'Run HK/US screening'}).click();
 await expect(en.getByText('Task status unavailable. Check history later.',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Switch UI language'}).click();
 const tc=page.getByRole('region',{name:'港美股短線選股',exact:true});
 await expect(tc.getByText('未能確認任務狀態，請稍後查看歷史紀錄。',{exact:true})).toBeVisible();
 await tc.getByText('原始診斷',{exact:true}).click();
 await expect(tc.getByText('Task status unavailable. Check history later.',{exact:true})).toBeVisible();
 await page.setViewportSize({width:1180,height:820});
 await expect(tc.getByText('未能確認任務狀態，請稍後查看歷史紀錄。',{exact:true})).toBeVisible();
 expect(submissions).toBe(1);
});


test('AI remains blocked for malformed, exhausted or unverified readiness',async({page})=>{
 const writes:string[]=[];
 const report={run_id:'a'.repeat(32),market:'us',mode:'auto',status:'complete',cutoff:'2026-12-08',created_at:1796770000,valid_data_count:60,universe_size:60,selected_fallback:null,candidates:[{symbol:'COST',strategy:'shrink_pullback_pilot',score:63,raw_close:1085,bar_date:'2026-12-08',signal:'qualified'}],watchlist:[],data_quality_status:'Verified',strategy_eligible:true,data_session_date:'2026-12-08'};
 const ready=()=>({enabled:true,reason:'fixture',billing_verified:true,budgets:{available:true,submission:{reserved:0,limit:3,available_now:true},providers:{gemini:{reserved:0,limit:3,available_now:true},tavily:{reserved:0,limit:6,available_now:true}}}});
 let response:unknown=null;
 await page.addInitScript(()=>localStorage.setItem('dsa.uiLanguage','en'));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(!path.startsWith('/api/'))return route.continue();
  if(route.request().method()!=='GET')writes.push(path);
  let json:unknown={items:[],total:0};
  if(path.endsWith('/auth/status'))json={authEnabled:false,loggedIn:true,setupState:'no_password'};
  else if(path.endsWith('/screening/status'))json={enabled:true,available:true};
  else if(path.endsWith('/screening/strategies'))json={enabled:true,strategies:[]};
  else if(path.endsWith('/pilot/history'))json=[];
  else if(path.endsWith('/pilot/run'))json={result:report,cached:true};
  else if(path.endsWith('/pilot/ai-readiness'))json=response;
  return route.fulfill({json});
 });
 test.setTimeout(90000);
 await page.setViewportSize({width:820,height:1180});
 await page.goto('/screening');
 const pilot=page.getByRole('region',{name:'HK/US pilot',exact:true});
 await pilot.getByRole('combobox',{name:'Pilot market',exact:true}).selectOption('us');
 await pilot.getByRole('button',{name:'Run HK/US screening'}).click();
 const ai=pilot.getByRole('button',{name:/AI analysis/});
 const check=pilot.getByRole('button',{name:'Check safety status',exact:true});
 await expect(ai).toBeDisabled();
 // Positive control: only mocked readiness can enable the button; never click it.
 response=ready();
 const initial=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/pilot/ai-readiness'));
 await check.click();await initial;await expect(ai).toBeEnabled();
 for(const [name,mutate] of [
  ['billing unverified',(r:ReturnType<typeof ready>)=>{r.billing_verified=false;}],
  ['cooldown',(r:ReturnType<typeof ready>)=>{r.budgets.submission.available_now=false;}],
  ['exhausted',(r:ReturnType<typeof ready>)=>{r.budgets.submission.reserved=3;}],
  ['negative count',(r:ReturnType<typeof ready>)=>{r.budgets.submission.reserved=-1;}],
  ['fractional count',(r:ReturnType<typeof ready>)=>{r.budgets.submission.reserved=0.5;}],
  ['invalid limit',(r:ReturnType<typeof ready>)=>{r.budgets.submission.limit=0;}],
  ['Gemini blocked',(r:ReturnType<typeof ready>)=>{r.budgets.providers.gemini.available_now=false;}],
  ['Tavily blocked',(r:ReturnType<typeof ready>)=>{r.budgets.providers.tavily.available_now=false;}],
 ] as const){
  await test.step(name,async()=>{
   const fixture=ready();mutate(fixture);response=fixture;
   const loaded=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/pilot/ai-readiness'));
   await check.click();await loaded;await expect(check).toBeEnabled();
   await expect(ai).toBeDisabled();
   await expect(pilot.getByRole('button',{name:'Export CSV',exact:true})).toBeEnabled();
   await expect(ai).toHaveAttribute('aria-describedby','pilot-ai-blocked-reason');
  });
 }
 await expect(pilot.locator('#pilot-ai-blocked-reason')).toHaveCount(1);
 await page.setViewportSize({width:1180,height:820});
 await expect(ai).toBeDisabled();
 expect(writes.filter(p=>p.endsWith('/pilot/analyze'))).toEqual([]);
});
