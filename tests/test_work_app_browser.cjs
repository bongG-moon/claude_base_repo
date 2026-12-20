// Optional local integration smoke test. Requires an existing playwright-core, Chrome and Python.
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const {execFileSync, spawn} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
const {once} = require('node:events');
const root = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'work-app-'));
const executable = process.argv[2] || path.resolve(__dirname, '../standalone-skills/work-app/scripts/work_app.py');
const cli = (...args) => JSON.parse(execFileSync('python', ['-X','utf8','-B',executable,...args], {cwd:root, encoding:'utf8'}));

async function check(browser) {
  const p = await browser.newPage({viewport:{width:1366,height:940},serviceWorkers:'block'});
  const faults = [], external = [];
  p.setDefaultTimeout(4500);
  // Loading local files on managed Windows PCs can include a scan. Keep action timeouts separate.
  p.setDefaultNavigationTimeout(40000);
  p.on('pageerror', error=>faults.push(String(error)));
  p.on('dialog', dialog=>dialog.accept());
  p.on('console', msg=>{ if (msg.type()==='error' && msg.text().includes('Content Security Policy')) faults.push(msg.text()); });
  const records = [];
  let upload;
  await p.route('**/*', r=>{
    const url = new URL(r.request().url());
    if (url.href === 'https://quick.skhynix.com/reserved/quick.js') {
      return r.fulfill({contentType:'application/javascript',body:
        `window.audit=[];window.allow=false;
        window.rows=[{id:'s0',values:{used:'미사용',reason:'다른 사람의 응답'}}];
        window.quick={secrets:{readFile:async (app,f)=>{
          window.audit.push('owner:'+app+':'+f);if(!window.allow)throw {status:403};return 'work-app-owner-v1';
        }},db:{collection:k=>{
          if(k!=='work_app_records')throw Error('collection');
          return {find:async()=>{window.audit.push('find');return window.rows},
                  create:async row=>{window.audit.push('create');window.rows.push({id:'s1',...row})}};
        }}};`});
    }
    if (url.href === 'https://quick.skhynix.com/app/') return r.fulfill({contentType:'text/html',body:upload});
    if(url.protocol==='file:' || url.hostname==='127.0.0.1')return r.continue();
    external.push(url.hostname);return r.abort();
  });
  const count = n=>p.waitForFunction(n=>document.getElementById('total').textContent===String(n),n);
  const checkPage = async () => {
    assert(await p.evaluate(async () => {
      const loaded = await document.fonts.load('700 18px "Work App KR"', '업무');
      return loaded.length === 1 && loaded[0].status === 'loaded' &&
        document.documentElement.scrollWidth <= window.innerWidth;
    }), 'offline Korean font and responsive width');
  };
  for (const storage of ['browser','memory','sqlite']) {
    const name='case-'+storage, app=path.join(root,'work-app','outputs',name);
    fs.writeFileSync(path.join(root,'input.json'), JSON.stringify({name,storage,kind:'tasks',title:'업무 개선 과제'}));
    cli('build','input.json');
    let proc, url;
    if(storage==='sqlite'){
      proc=spawn('python',['-X','utf8','-B',path.join(app,'local_server.py'),'--no-browser'],{cwd:root,windowsHide:true});
    }
    try {
      if (proc) url=(await once(proc.stdout,'data'))[0].toString().split(/\r?\n/)[0];
      else url=pathToFileURL(path.join(app,'index.html')).href;
      await p.goto(url);await count(0);
      await checkPage();
      assert(await p.isVisible('#board'));
      assert.equal(await p.locator('.lane').count(),3);
      await p.click('#newTask');
      await p.fill('[name=title]','가상 과제 = 2');await p.selectOption('[name=status]','진행 중');
      await p.fill('[name=owner]','담당자');
      await p.fill('[name=due]','2001-01-01');
      await p.click('#save');await count(1);
      assert(await p.isVisible('.task-card .due.late'));
      await p.click('.task-card');await p.selectOption('[name=status]','완료');await p.click('#save');
      await p.waitForSelector('.lane.closed .task-card');
      assert.equal(await p.locator('.due.late').count(),0);
      assert.match(await p.locator('.owner-line').innerText(),/1 \/ 1/);
      await p.reload();await count(storage==='memory'?0:1);
      if(storage!=='memory'){
        await p.click('#showTable');
        await p.click('[data-action=edit]');await p.fill('[name=title]','=SUM(1,2)');await p.click('#save');
        await p.waitForFunction(()=>document.querySelector('tbody').innerText.includes('SUM'));
        const dl=p.waitForEvent('download');await p.click('#csv');
        assert.match(fs.readFileSync(await (await dl).path(),'utf8'), /'=SUM/);
        await p.fill('#search','다른 과제');assert.equal(await p.locator('tbody tr').count(),0);await p.fill('#search','');
        await p.click('[data-action=remove]');await count(0);await p.reload();await count(0);
      }
    } finally { if (proc) proc.kill(); }
    records.push(storage);
  }
  const inspect = {kind:'checklist',title:'설비 점검',storage:'memory',name:'case-check',fields:[
    {type:'text',id:'equipment',label:'설비',required:true},
    {type:'select',id:'result',label:'판정',required:true,options:['정상','이상']},
    {type:'textarea',id:'action',label:'조치',required:true,showIf:{field:'result',equals:'이상'}}]};
  fs.writeFileSync(path.join(root,'input.json'),JSON.stringify(inspect));
  await p.goto(pathToFileURL(cli('build','input.json').path).href);await count(0);
  await checkPage();
  assert(await p.evaluate(()=>document.querySelector('.records').offsetTop >=
    document.querySelector('.editor').getBoundingClientRect().bottom));
  await p.fill('[name=equipment]','설비 <A>');
  await p.click('button[data-value="이상"]');
  await p.click('#save');await count(0);
  await p.fill('[name=action]','분리 예정');
  await p.click('button[data-value="정상"]');
  await p.click('#save');await count(1);
  assert.match(await p.locator('#log').innerText(),/설비 <A>/);
  assert.doesNotMatch(await p.locator('#log').innerText(),/분리 예정/);
  await p.click('#meters .warn');
  assert.equal(await p.locator('.log-item').count(),0);
  await p.click('#meters .ok');
  assert.equal(await p.locator('.log-item').count(),1);
  await p.click('#showTable');assert(await p.isVisible('#rows'));
  await p.reload();await count(0);
  fs.writeFileSync(path.join(root,'input.json'),JSON.stringify({title:'자료 취합',storage:'memory',name:'case-list',kind:'collection'}));
  await p.goto(pathToFileURL(cli('build','input.json').path).href);await count(0);
  await p.fill('[name=title]','자료');await p.click('#save');await count(1);
  assert(await p.isVisible('#rows'));
  await checkPage();
  const scale = ['5 매우 만족','4 만족','3 보통','2 불만족','1 매우 불만족'];
  const survey = {kind:'survey',title:'활용 조사',storage:'memory',name:'case-scale',fields:[
    {type:'select',id:'rating',label:'만족도',options:scale,required:true},
    {type:'select',id:'other',label:'대상 과정',options:['A','B','C','D','E']}]};
  fs.writeFileSync(path.join(root,'input.json'),JSON.stringify(survey));
  await p.goto(pathToFileURL(cli('build','input.json').path).href);await count(0);
  assert.deepEqual(await p.locator('.rating button').allTextContents(),scale);
  assert.equal(await p.locator('.rating svg').count(),5);
  await p.click('button[data-value="4 만족"]');
  for (const width of [320,390,768,1366]) {
    await p.setViewportSize({width,height:820});
    await checkPage();
    assert(await p.evaluate(()=>document.querySelector('.editor').offsetTop >=
      document.querySelector('.cover').getBoundingClientRect().bottom));
  }
  await p.click('#save');await count(1);await p.click('#showResults');
  assert.match(await p.locator('#rows').innerText(),/4 만족/);
  const job = {kind:'survey',title:'교육 설문',storage:'browser',name:'case-survey',fields:[
    {type:'select',id:'used',label:'사용 경험',options:['사용','미사용'],required:true},
    {type:'textarea',id:'reason',label:'미사용 사유',showIf:{field:'used',equals:'미사용'},required:true}]};
  fs.writeFileSync(path.join(root,'input.json'),JSON.stringify(job));
  cli('build','input.json');
  const result=cli('share','work-app/outputs/case-survey','--team','시험팀','--ack-db-scope');
  upload=fs.readFileSync(path.join(path.dirname(result.path),'upload/index.html'),'utf8');
  await p.context().setOffline(true);
  await p.setViewportSize({width:390,height:844});
  await p.goto('https://quick.skhynix.com/app/');await p.locator('#save').waitFor();
  const noResults = async () => {
    assert.equal(await p.locator('#rows,#csv,#chart,#refresh,#total,#tools').count(),0);
    assert.doesNotMatch(await p.locator('body').innerText(),/다른 사람의 응답/);
  };
  await noResults();
  assert.deepEqual(await p.evaluate(()=>window.audit),[]);
  assert.equal(await p.isVisible('[name=reason]'),false);
  assert.equal(await p.locator('.progress-title b').innerText(),'0 / 1');
  await p.click('button[data-value="미사용"]');
  assert.equal(await p.locator('.progress-title b').innerText(),'1 / 2');
  await p.fill('[name=reason]','연습 중');
  assert.equal(await p.locator('.progress-title b').innerText(),'2 / 2');
  await p.click('#save');await p.getByText('응답을 제출했습니다.',{exact:true}).first().waitFor();
  await noResults();
  assert.deepEqual(await p.evaluate(()=>window.audit),['create']);
  assert.equal(await p.evaluate(()=>window.rows[1].values.reason),'연습 중');
  await p.click('#showResults');
  await p.waitForFunction(()=>document.querySelector('#notice').textContent.includes('로그인'));
  await noResults();
  const auth = 'owner:app:work-app-owner.txt';
  assert.deepEqual(await p.evaluate(()=>window.audit),['create',auth]);
  await p.evaluate(()=>window.allow=true);
  await p.click('#showResults');await count(2);
  assert(await p.isVisible('#chart'));
  assert.match(await p.locator('#rows').innerText(),/다른 사람의 응답/);
  assert.equal(await p.locator('#rows button').count(),0);
  assert(await p.evaluate(()=>document.body.scrollWidth<=390));
  const dl=p.waitForEvent('download');await p.click('#csv');
  const csv=fs.readFileSync(await (await dl).path(),'utf8');
  assert.match(csv,/연습 중/);assert.match(csv,/다른 사람의 응답/);
  await p.click('#showForm');await noResults();
  await p.click('#showResults');await count(2);
  await p.evaluate(()=>window.allow=false);
  await p.click('#refresh');
  await p.waitForFunction(()=>document.querySelector('#notice').textContent.includes('로그인'));
  await noResults();
  assert.deepEqual(await p.evaluate(()=>window.audit),['create',auth,auth,'find',auth,'find',auth]);
  // These apps intentionally share a list. They must use the same default DB
  // while keeping the owner check specific to survey results.
  for (const kind of ['tasks','collection','checklist']) {
    fs.writeFileSync(path.join(root,'input.json'),JSON.stringify({name:'quick-'+kind,kind,title:'공동 기록'}));
    const shared=cli('build','input.json','--team','시험팀','--shared-edit');
    assert.equal(shared.target,'quick-db');
    upload=fs.readFileSync(path.join(path.dirname(shared.path),'upload/index.html'),'utf8');
    await p.goto('https://quick.skhynix.com/app/');
    await count(1);
    if(kind==='tasks'){
      await p.click('#newTask');
      await p.selectOption('[name=status]','진행 중');
    }
    await p.fill('[name=title]','공동 시험');
    assert.deepEqual(await p.locator('#entry :invalid').evaluateAll(items=>items.map(el=>el.name)),[],kind);
    await p.click('#save');await count(2);
    assert.deepEqual(await p.evaluate(()=>window.audit),['find','create','find']);
    assert.equal(await p.evaluate(()=>window.rows[1].values.title),'공동 시험');
    records.push('quick-'+kind);
  }
  assert.deepEqual(faults,[]);assert.deepEqual(external,[]);
  console.log('Passed',records,'and intercepted Quick survey at 390px. No remote requests.');
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.WORKSPACE_BROWSER, headless:true});
  try {await check(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
