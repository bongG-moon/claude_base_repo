// Invoked by test_work_app_browser.cjs. Host ACL and quick.js here are test doubles,
// not evidence of server-side authorization. Each participant has an offline context.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

const base = 'https://quick.skhynix.com';
const sdk = `
window.quick={
  db:{collection(key){
    if(key!=='work_app_records')throw Error('collection');
    return Object.fromEntries(['find','create','update','delete'].map(method=>
      [method,(...args)=>window.mockQuick(method,...args)]));
  }},
  secrets:{async readFile(app,file){
    if(!await window.mockQuick('owner',app,file))throw {status:403};
    return 'work-app-owner-v1';
  }}
};`;

function deployment(result, slug) {
  assert.equal(result.status,'handoff_ready',JSON.stringify(result));
  assert.equal(result.target,'quick-db');
  const file = name=>fs.readFileSync(path.join(path.dirname(result.path),'upload',name),'utf8');
  return {html:file('index.html'),access:JSON.parse(file('quick-access.json')),url:base+'/'+slug+'/',slug,
          rows:[],audit:[],next:1};
}

async function participant(browser, db, who, faults) {
  const ctx = await browser.newContext({offline:true,serviceWorkers:'block',viewport:{width:390,height:844}});
  const p = await ctx.newPage();
  p.setDefaultTimeout(8500);
  p.on('pageerror',error=>faults.push(String(error)));
  p.on('console',msg=>{if(msg.type()==='error' && msg.text().includes('Content Security Policy'))faults.push(msg.text());});
  await p.exposeFunction('mockQuick',(method,...args)=>{
    db.audit.push(method);
    if(method==='owner')return !!who?.owner && args[0]===db.slug && args[1]==='work-app-owner.txt';
    if(method==='find')return db.rows;
    if(method==='create'){
      if(db.rows.length===db.failAt)throw Error('synthetic save failure');
      assert.deepEqual(Object.keys(args[0]),['values']);
      const row={id:'s'+db.next++,values:args[0].values};
      db.rows.push(row);
      return row;
    }
    if(method==='update'){
      const row=db.rows.find(row=>row.id===args[0]);
      row.values=args[1].values;
      return row;
    }
    if(method==='delete'){
      const i=db.rows.findIndex(row=>row.id===args[0]);
      assert(i>=0);
      db.rows.splice(i,1);
      return true;
    }
    throw Error('unexpected '+method);
  });
  await ctx.route('**/*',r=>{
    const url=r.request().url();
    if(url===base+'/reserved/login')return r.fulfill({body:'mock login'});
    if(url===base+'/reserved/quick.js')return r.fulfill({contentType:'application/javascript',body:sdk});
    if(url!==db.url){ faults.push(url);return r.abort(); }
    // The browser follows a real HTTP redirect outside of Playwright routing. Keep this
    // simulated sign-in redirect inside the offline mock by using a new navigation.
    if(db.access.login_required && !who)return r.fulfill({contentType:'text/html',
      body:'<meta http-equiv="refresh" content="0;url=/reserved/login">'});
    if(db.access.allowed_teams && !db.access.allowed_teams.includes(who.team)){
      return r.fulfill({status:403,json:{detail:'Forbidden : Not allowed user. (edit quick-access.json)'}});
    }
    return r.fulfill({contentType:'text/html',body:db.html});
  });
  return p;
}

const count = (p,n)=>p.waitForFunction(n=>document.getElementById('total')?.textContent===String(n)
  && document.getElementById('refresh')?.disabled===false,n);
const rejection = async p=>{
  await p.locator('#notice.error').waitFor();
  return p.locator('#notice').innerText();
};
async function menu(p){
  if(!await p.locator('#tools').evaluate(el=>el.open))await p.click('#tools > summary');
}
async function download(p,selector) {
  if(selector==='#backup')await menu(p);
  const [file]=await Promise.all([p.waitForEvent('download'),p.click(selector)]);
  const raw=fs.readFileSync(await file.path(),'utf8');
  if(selector==='#csv'){
    assert(raw.startsWith('\ufeff'));
    return raw.slice(1).trimEnd().split(/\r?\n/);
  }
  assert.match(file.suggestedFilename(),/\d{4}.*\d{2}.*\d{2}.*\d{2}.*\d{2}.*\.json$/);
  return JSON.parse(raw.replace(/^\ufeff/,''));
}
async function restore(p,data,db,{reject=false,atConfirm,invalid=false}={}) {
  await menu(p);
  const [picker]=await Promise.all([p.waitForEvent('filechooser'),p.click('#restore')]);
  let message='';
  const onDialog=async dialog=>{
    message=dialog.message();
    atConfirm?.();
    await (invalid?dialog.dismiss():dialog.accept());
  };
  p.on('dialog',onDialog);
  try {
    await picker.setFiles({name:'backup.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});
    let error;
    if(reject||invalid)error=await rejection(p);
    else await count(p,data.records.length);
    if(invalid)assert.equal(message,'','invalid records must fail before confirmation');
    else {
      assert(message.includes(db.slug),message);
      assert(message.includes(String(data.records.length)),message);
    }
    return error;
  } finally { p.off('dialog',onDialog); }
}

async function sharedRecords(browser,db,faults) {
  assert.deepEqual(db.access,{login_required:true});
  const guest=await participant(browser,db,null,faults);
  await guest.goto(db.url);await guest.waitForURL(base+'/reserved/login');
  await guest.context().close();
  const a=await participant(browser,db,{team:'생산'},faults);
  const b=await participant(browser,db,{team:'품질'},faults);
  await a.goto(db.url);await count(a,0);
  await a.fill('[name=title]','설비 1');await a.click('#save');await count(a,1);
  await b.goto(db.url);await count(b,1);
  await b.click('[data-action=edit]');await b.fill('[name=title]','=설비 수정');
  await b.click('#save');await b.waitForSelector('#rows :text("=설비 수정")');
  await b.fill('[name=title]','설비 2');await b.click('#save');await count(b,2);
  await a.reload();await count(a,2);
  assert.match(await a.locator('#rows').innerText(),/=설비 수정/);
  await a.fill('#search','수정');
  const csv=await download(a,'#csv');
  assert.equal(csv.length,2);
  assert.match(csv[1],/'=설비 수정/);
  assert.doesNotMatch(csv[1],/설비 2/);

  // B changes the hidden record after A's last refresh. A must fetch fresh rows for backup.
  await b.locator('[data-action=edit]').last().click();
  await b.fill('[name=memo]','타 사용자 수정');await b.click('#save');
  await b.waitForSelector('#rows :text("타 사용자 수정")');
  const backup=await download(a,'#backup');
  assert.equal(backup.name,db.slug);
  assert.deepEqual(backup.records,db.rows.map(r=>r.values));
  assert.equal(backup.records[1].memo,'타 사용자 수정');
  assert.equal(db.audit.at(-1),'find');
  const previous=db.rows;
  const empty=async()=>{ db.rows=[];await a.reload();await count(a,0); };
  await empty();
  for(const bad of [{name:'different'}, {fields:backup.fields.slice(1)},
                    ...[{count:'1'},{title:' '},{extra:0}].map(v=>({records:[backup.records[0],{...backup.records[1],...v}]}))]){
    if(await a.locator('#notice.error').count()){await a.reload();await count(a,0);}
    await restore(a,{...backup,...bad},db,{invalid:true});
    assert.equal(db.rows.length,0);
  }
  // The target was empty during review. A concurrent insert before confirmation must survive.
  await empty();
  await restore(a,backup,db,{reject:true,atConfirm:()=>db.rows.push(previous[0])});
  assert.deepEqual(db.rows,[previous[0]]);
  await empty();
  db.failAt=1;
  const from=db.audit.length;
  const error=await restore(a,backup,db,{reject:true});
  assert.match(error,/1/);assert.match(error,/새로|다시|재조회/);
  assert.equal(db.rows.length,1);
  assert.equal(db.audit.slice(from).filter(m=>m==='create').length,2);
  delete db.failAt;
  await empty();
  await restore(a,backup,db);
  assert.deepEqual(db.rows.map(r=>r.values),backup.records);
  assert(db.rows.every(r=>!previous.some(old=>old.id===r.id)));
  // Include an additional page in a filtered CSV; every record is in the full JSON.
  for(let i=0;i<16;i++)db.rows.push({id:'p'+i,values:{title:'추가 '+i,count:i,memo:''}});
  await a.reload();await count(a,18);await a.fill('#search','추가');
  assert(await a.isVisible('#next'));
  assert.equal((await download(a,'#csv')).length,17);
  assert.equal((await download(a,'#backup')).records.length,18);
  a.once('dialog',dialog=>dialog.accept());
  await a.locator('[data-action=remove]').first().click();await count(a,17);
  await b.reload();await count(b,17);
  assert(!db.rows.some(r=>r.values.title==='추가 0'));
  await a.context().close();await b.context().close();
}

async function survey(browser,db,faults) {
  assert.deepEqual(db.access,{login_required:true,allowed_teams:['품질팀']});
  const other=await participant(browser,db,{team:'생산팀',owner:true},faults);
  const denied=await other.goto(db.url);
  assert.equal(denied.status(),403);assert.match(await denied.text(),/quick-access\.json/);
  assert.deepEqual(db.audit,[]);
  await other.context().close();
  db.rows.push({id:'s0',values:{used:'미사용',reason:'다른 사람의 응답'}});
  const actor={team:'품질팀',owner:false};
  const p=await participant(browser,db,actor,faults);
  let downloads=0;
  p.on('download',()=>downloads++);
  const noResults = async () => {
    assert.equal(await p.locator('#rows,#csv,#chart,#refresh,#total,#tools,#backup,#restore,#file').count(),0);
    assert.doesNotMatch(await p.locator('body').innerText(),/다른 사람의 응답/);
  };
  const asOwner=async n=>{
    actor.owner=true;
    await p.click('#showResults');await count(p,n);
    assert(await p.isVisible('#tools'));
  };
  await p.goto(db.url);await p.locator('#save').waitFor();
  await noResults();
  assert.deepEqual(db.audit,[]);
  assert.equal(await p.isVisible('[name=reason]'),false);
  assert.equal(await p.locator('.progress-title b').innerText(),'0 / 1');
  await p.click('button[data-value="미사용"]');
  assert.equal(await p.locator('.progress-title b').innerText(),'1 / 2');
  await p.fill('[name=reason]','연습 중');
  assert.equal(await p.locator('.progress-title b').innerText(),'2 / 2');
  await p.click('#save');await p.getByText('응답을 제출했습니다.',{exact:true}).first().waitFor();
  await noResults();
  assert.deepEqual(db.audit,['create']);
  assert.equal(db.rows[1].values.reason,'연습 중');
  await p.click('#showResults');
  assert.match(await rejection(p),/로그인/);await noResults();
  assert.deepEqual(db.audit,['create','owner']);
  await asOwner(2);
  assert(await p.isVisible('#chart'));
  assert.match(await p.locator('#rows').innerText(),/다른 사람의 응답/);
  assert.equal(await p.locator('#rows button').count(),0);
  assert(await p.evaluate(()=>document.body.scrollWidth<=390));
  const csv=await download(p,'#csv');
  assert.match(csv.join(''),/연습 중/);assert.match(csv.join(''),/다른 사람의 응답/);
  await p.fill('#search','연습');
  const data=await download(p,'#backup');
  assert.equal(data.name,db.slug);
  assert.deepEqual(data.records,db.rows.map(r=>r.values));
  assert.deepEqual(db.audit.slice(-2),['owner','find']);
  await p.click('#showForm');await noResults();
  // Losing access must immediately detach existing results and all data controls.
  for(const selector of ['#refresh','#backup','#csv']){
    await asOwner(2);actor.owner=false;
    const from=db.audit.length;
    if(selector==='#backup')await menu(p);
    await p.click(selector);await rejection(p);await noResults();
    assert.deepEqual(db.audit.slice(from),['owner']);
    assert.equal(downloads,2);
  }
  db.rows=[];
  await asOwner(0);
  const invalidChoice={...data,records:[data.records[0],{...data.records[1],used:'선택지에 없음'}]};
  await restore(p,invalidChoice,db,{invalid:true});
  assert.equal(db.rows.length,0);
  await p.click('#showForm');await asOwner(0);
  const from=db.audit.length;
  await restore(p,data,db,{reject:true,atConfirm:()=>{actor.owner=false;}});
  await noResults();assert.equal(db.rows.length,0);
  assert.equal(db.audit.slice(from).at(-1),'owner');
  await asOwner(0);
  await restore(p,data,db);
  assert.deepEqual(db.rows.map(row=>row.values),data.records);
  await p.click('#showForm');await noResults();
  await p.context().close();
}

module.exports=async function checkQuick({browser,cli,root}){
  const faults=[];
  const job={kind:'survey',title:'교육 설문',storage:'browser',name:'case-survey',fields:[
    {type:'select',id:'used',label:'사용 경험',options:['사용','미사용'],required:true},
    {type:'textarea',id:'reason',label:'미사용 사유',showIf:{field:'used',equals:'미사용'},required:true}]};
  const input = values=>fs.writeFileSync(path.join(root,'input.json'),JSON.stringify(values));
  input(job);cli('build','input.json');
  const share=cli('share','work-app/outputs/case-survey','--team','품질팀','--ack-db-scope','--owner-included');
  await survey(browser,deployment(share,'app'),faults);
  // A reviewed custom stylesheet keeps all survey permissions and the same controls.
  const view=path.join(root,'work-app/outputs/case-survey/.work');
  fs.appendFileSync(path.join(view,'ui.css'),'\nh1{font-weight:700}');
  const {storage,...online}=job;
  input({...online,name:'styled-survey'});
  const styled=cli('build','input.json','--view',view,'--team','품질팀','--ack-db-scope','--owner-included','--reviewed-ui');
  await survey(browser,deployment(styled,'styled'),faults);
  for(const kind of ['collection','tasks','checklist']){
    input({name:'quick-'+kind,kind,title:'공동 기록'});
    const db=deployment(cli('build','input.json','--access','login','--shared-edit'),'shared-'+kind);
    if(kind==='collection'){await sharedRecords(browser,db,faults);continue;}
    const p=await participant(browser,db,{team:'품질팀'},faults);
    await p.goto(db.url);await count(p,0);
    if(kind==='tasks'){
      await p.click('#newTask');
      await p.selectOption('[name=status]','진행 중');
    }
    await p.fill('[name=title]','공동 시험');
    assert.deepEqual(await p.locator('#entry :invalid').evaluateAll(items=>items.map(el=>el.name)),[],kind);
    await p.click('#save');await count(p,1);
    assert.deepEqual(db.audit,['find','create','find']);
    assert.equal(db.rows[0].values.title,'공동 시험');
    const data=await download(p,'#backup');
    assert.equal(data.name,db.slug);
    db.rows=[];await p.reload();await count(p,0);
    await restore(p,data,db);
    assert.deepEqual(db.rows.map(r=>r.values),data.records);
    await p.context().close();
  }
  // Independently authored screens get scoped controls. Use the same predicate as their table.
  input({kind:'collection',name:'equipment',title:'설비 이상'});
  fs.writeFileSync(path.join(view,'ui.js'),"window.workAppMatches = v => v.count > 0;");
  const custom=cli('build','input.json','--view',view,'--access','login','--shared-edit','--reviewed-ui');
  const db=deployment(custom,'custom-equipment');
  db.rows=[{id:'a',values:{title:'정상',count:0,memo:''}},{id:'b',values:{title:'확인',count:1,memo:''}}];
  const p=await participant(browser,db,{team:'품질팀'},faults);
  await p.goto(db.url);
  await p.waitForSelector('#tools');
  await menu(p);
  const lines=await download(p,'#csv');
  assert.equal(lines.length,2);
  assert.match(lines[1],/확인/);
  const backup=await download(p,'#backup');
  assert.deepEqual(backup.records,db.rows.map(r=>r.values));
  db.rows=[];
  await menu(p);
  p.once('dialog',d=>d.accept());
  await p.click('#restore');
  await p.setInputFiles('#file',{name:'saved.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(backup))});
  await p.getByText('2건을 복원했습니다.',{exact:false}).waitFor();
  assert.deepEqual(db.rows.map(r=>r.values),backup.records);
  await p.context().close();
  assert.deepEqual(faults,[]);
  console.log('Offline QUICK mock passed: ACL, two users, survey owner checks, CSV, JSON, empty-only restore and partial failure.');
};
