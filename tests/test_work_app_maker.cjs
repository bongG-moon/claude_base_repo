// Build the offline maker and use its own download, without a server or external requests.
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');
const temp = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'work-app-maker-'));
const maker = process.argv[2] || path.join(temp, 'Work-App.html');
if (!process.argv[2]) {
  execFileSync('python',['-X','utf8','-B',path.resolve(__dirname,'../scripts/work_app_standalone/build.py'),'--out',maker]);
}

// Use separate, offline browser profiles for two participants and a third one for the owner.
// Only the in-process test double shares rows. No QUICK requests leave Chrome.
async function testSharedApp(browser, html) {
  const app = 'https://quick.skhynix.com/training/';
  const rows = [], audit = [];
  for (const actor of ['A','B','owner']) {
    const ctx = await browser.newContext({offline:true,serviceWorkers:'block',viewport:{width:390,height:900}});
    try {
      const p = await ctx.newPage();
      p.setDefaultTimeout(9500);
      await p.exposeFunction('dbMock',async (operation, data) => {
        audit.push(actor+' '+operation);
        if(operation==='owner')return actor==='owner'?'work-app-owner-v1':'';
        if(operation==='create') {
          const row={id:String(rows.length+1),values:data.values};
          rows.push(row);
          return row;
        }
        if(operation==='find')return rows;
        throw Error('Unexpected operation');
      });
      await ctx.route('**/*',r=>{
        if(r.request().url()===app)return r.fulfill({contentType:'text/html',body:html});
        if(r.request().url()==='https://quick.skhynix.com/reserved/quick.js')
          return r.fulfill({contentType:'application/javascript',body:`
            window.quick={secrets:{readFile:async(app,file)=>{
              if(app!=='training'||file!=='work-app-owner.txt')throw Error('invalid marker');
              return dbMock('owner');
            }},db:{collection:()=>({create:(row)=>dbMock('create',row),find:()=>dbMock('find')})}};`});
        audit.push('unexpected request');
        return r.abort();
      });
      await p.goto(app);
      await p.locator('#save').waitFor();
      const privateControls = p.locator('#rows,#csv,#total,#tools,#backup,#restore,#file');
      assert.equal(await privateControls.count(),0);
      if(actor==='owner') {
        await p.click('#showResults');
        await p.waitForSelector('#rows tr');
        assert.equal(await p.locator('#total').textContent(),'2');
        assert.equal(await p.locator('#rows tr').count(),2);
        for (const who of ['A','B']) assert((await p.locator('#rows').innerText()).includes('의견 '+who));
        await p.selectOption('#dimension','question1');
        assert.match(await p.locator('#chart .stat').first().textContent(),/50%/);
        assert(await p.isVisible('#tools'));
        assert.equal(await p.locator('#backup,#restore,#file').count(),3);
        await p.click('#showForm');
        assert.equal(await privateControls.count(),0);
      } else {
        await p.click('button[data-value="만족"]');
        const boxes = p.locator('[data-type=multiselect] input[type=checkbox]');
        if (actor==='A') await boxes.first().check();
        await boxes.last().check();
        await p.fill('[name=question2]','가상 조사');
        await p.fill('[name=comment]','의견 '+actor);
        await p.click('#save');
        await p.waitForFunction(()=>document.querySelector('#heading').textContent.includes('제출했습니다'));
        await p.click('#showResults');
        await p.waitForFunction(()=>document.querySelector('#notice').textContent.includes('확인하세요'));
        assert.equal(await privateControls.count(),0);
      }
    } finally { await ctx.close(); }
  }
  assert.deepEqual(audit,['A create','A owner','B create','B owner','owner owner','owner find']);
}

async function check(browser) {
  const context = await browser.newContext({offline:true,viewport:{width:1440,height:900}});
  const faults = [];
  context.on('request', req=>{if (/^https?:/.test(req.url())) faults.push(req.url())});
  context.on('page', p=>p.on('pageerror', e=>faults.push(String(e))));
  context.setDefaultTimeout(12000);
  context.setDefaultNavigationTimeout(40000);
  const p = await context.newPage();
  await p.goto(pathToFileURL(maker).href);
  const preview = p.frameLocator('#preview');
  const fit = async page => assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const count = n => p.waitForFunction(n=>document.getElementById('total').textContent===String(n),n);
  await preview.locator('#save').waitFor({state:'visible'});
  assert.equal(await p.inputValue('input[name=storage]:checked'),'quick-db');
  assert.equal(await preview.locator('#app').getAttribute('data-store'),'memory');
  assert.match(await preview.locator('#storage').innerText(),/시험용/);
  const active = p.locator('.question.active');
  const label = active.locator('.q-label'), type = active.locator('select'), options = active.locator('.q-option input');
  const size = () => p.locator('.q-open').count();
  assert.equal(await size(),3);
  for (const width of [1440,390,320]) {
    await p.setViewportSize({width,height:900});
    await fit(p);
  }
  await p.fill('#title','교육 의견 </script> & 과정별 조사');
  await p.click('#addQuestion');
  assert.equal(await size(),4);
  await label.fill('다음에 다룰 주제');
  await type.selectOption('multiselect');
  await active.locator('.require input').check();
  await options.nth(0).fill('실습');
  await options.nth(1).fill('실습 ');
  let downloads=0;
  p.on('download',()=>downloads++);
  await p.click('#download');
  assert.match(await p.innerText('#problem'),/중복/);
  assert.equal(downloads,0);
  await options.nth(1).fill('이론');
  await active.locator('.q-more').click();
  await options.last().fill('기타');
  await active.locator('.q-option button').last().click();
  await options.last().press('Enter');
  await options.last().fill('복습, 질의응답');
  await type.selectOption('text');
  assert.equal(await options.count(),0);
  await type.selectOption('multiselect');
  assert.equal(await options.last().inputValue(),'복습, 질의응답');
  await p.getByRole('button',{name:'문항 위로 이동'}).click();
  await p.getByRole('button',{name:'문항 위로 이동'}).click();
  await p.getByRole('button',{name:'문항 복제'}).click();
  assert.equal(await size(),5);
  await label.fill('교육 주제');
  await type.selectOption('text');
  await active.locator('.require input').uncheck();
  await p.locator('.q-open').nth(3).click();
  await p.getByRole('button',{name:'문항 삭제'}).click();
  assert.equal(await size(),4);
  await p.click('#undo');
  assert.equal(await size(),5);
  await p.getByRole('button',{name:'문항 삭제'}).click();
  for (const kind of ['collection','tasks','checklist','survey']) {
    await p.click('label:has([name=kind][value='+kind+'])');
    assert.equal(await p.isVisible('#questions'),kind==='survey');
  }
  await p.setViewportSize({width:1380,height:970});
  await preview.locator('[data-type=multiselect] input[value="실습"]').waitFor({state:'attached'});
  assert.equal(await preview.locator('#inputs .field').count(),4);
  await p.locator('.q-open').nth(1).click();
  assert.equal(await options.count(),3);
  const description=await p.inputValue('#description');
  await p.fill('#description','{"hosttype":"lake","accessKey":"EXAMPLE","secretKey":"EXAMPLE"}');
  await p.click('#download');
  assert.match(await p.innerText('#feedback'),/인증 정보/);
  assert(!await p.isVisible('#sharing'));
  await p.fill('#description',description);
  await p.click('#download');
  await p.locator('#sharing').waitFor();
  assert(await p.isVisible('#ownerSetup'));
  assert(!await p.isVisible('#noSecrets'));
  assert.equal(await p.inputValue('#scope'),'');
  await p.click('#saveQuick');
  assert.equal(downloads,0);
  await p.selectOption('#scope','allowed_teams');
  for (const width of [390,320,1380]) {
    await p.setViewportSize({width,height:900});
    assert(await p.locator('#sharing').evaluate(el=>el.scrollWidth<=el.clientWidth));
  }
  await p.fill('#allowNames','*');
  await p.check('#ackScope');
  await p.click('#saveQuick');
  assert(!await p.locator('#ownerIncluded').evaluate(e=>e.checkValidity()));
  assert.equal(downloads,0);
  await p.check('#ownerIncluded');
  await p.click('#saveQuick');
  assert(await p.isVisible('#shareError'));
  assert.equal(downloads,0);
  for (const value of ['테스트용','개인 테스트','가상 조직, 테스트용']) {
    await p.fill('#allowNames',value);
    assert(!await p.isChecked('#ownerIncluded'));
    assert(!await p.isChecked('#ackScope'));
    await p.check('#ownerIncluded');
    await p.check('#ackScope');
    await p.click('#saveQuick');
    assert.match(await p.innerText('#shareError'),/실제 조직명/);
    assert.equal(downloads,0);
  }
  await p.fill('#allowNames','시험 A팀, 시험 B팀');
  assert(!await p.isChecked('#ackScope'));
  await p.check('#ownerIncluded');
  await p.check('#ackScope');
  const [zip] = await Promise.all([p.waitForEvent('download'),p.click('#saveQuick')]);
  assert.equal(zip.suggestedFilename(),'upload.zip');
  const archive=path.join(temp,'upload.zip');
  await zip.saveAs(archive);
  const shared=execFileSync('python',['-X','utf8','-B','-c',`
import json,zipfile,sys
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert z.namelist()==['index.html','quick-access.json']
    assert json.loads(z.read('quick-access.json'))=={'login_required':True,'allowed_teams':['시험 A팀','시험 B팀']}
    page=z.read('index.html').decode()
    assert '/reserved/quick.js' in page and 'work-app-owner.txt' in page
    assert '시험 A팀' not in page and 'window.scrollBy' not in page
    cfg=json.loads(page.split('const CONFIG = ',1)[1].split(';',1)[0])
    assert cfg['storage']=='quick-db' and len(cfg['fields'])==4
    assert cfg['fields'][1]['type']=='multiselect'
    assert 'previewQuick' not in cfg
    sys.stdout.buffer.write(page.encode('utf-8'))
`,archive]);
  await testSharedApp(browser,shared);
  const [marker] = await Promise.all([p.waitForEvent('download'),p.click('#ownerMarker')]);
  assert.equal(marker.suggestedFilename(),'work-app-owner.txt');
  assert.equal(fs.readFileSync(await marker.path(),'utf8'),'work-app-owner-v1');
  await p.click('#closeShare');
  await p.click('label:has([name=kind][value=tasks])');
  await p.click('#download');
  assert(!await p.isVisible('#ownerSetup'));
  assert(await p.isVisible('#noSecrets'));
  await p.selectOption('#scope','allowed_users');
  await p.fill('#allowNames','000123');
  await p.check('#ownerIncluded');
  await p.check('#ackScope');
  await p.selectOption('#scope','login');
  assert.equal(await p.inputValue('#allowNames'),'');
  assert(!await p.isVisible('#ownerIncluded'));
  assert(!await p.isChecked('#ackScope'));
  await p.check('#ackScope');
  const [loginZip]=await Promise.all([p.waitForEvent('download'),p.click('#saveQuick')]);
  const loginPath=path.join(temp,'login.zip');
  await loginZip.saveAs(loginPath);
  execFileSync('python',['-X','utf8','-B','-c',`
import json,zipfile,sys
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert z.namelist()==['index.html','quick-access.json']
    assert json.loads(z.read('quick-access.json'))=={'login_required':True}
`,loginPath]);
  await p.click('#closeShare');
  await p.click('label:has([name=kind][value=survey])');
  await p.click('label:has([name=storage][value=browser])');
  const [download] = await Promise.all([p.waitForEvent('download'),p.click('#download')]);
  const output=path.join(temp,'survey.html');
  await download.saveAs(output);
  const raw=fs.readFileSync(output,'utf8');
  assert.equal(raw.match(/<\/script>/g).length,1);
  assert(!raw.includes('window.scrollBy'));
  assert.equal(downloads,4);
  await p.goto(pathToFileURL(output).href);
  assert.equal(await p.title(),'교육 의견 </script> & 과정별 조사');
  await p.setViewportSize({width:390,height:900});
  await fit(p);
  const boxes = p.locator('[data-type=multiselect] input[type=checkbox]');
  await p.click('button[data-value="만족"]');
  await p.click('#save');
  await count(0);
  await boxes.first().check();
  await boxes.last().check();
  await p.fill('[name=question2]','수요 조사');
  await p.fill('[name=comment]','도움이 됐습니다.');
  await p.click('#save');
  await count(1);
  await p.reload();
  await count(1);
  await p.click('#showResults');
  await p.selectOption('#dimension','question1');
  assert.equal(await p.locator('#chart .stat').count(),3);
  assert.match(await p.locator('#chart .stat').first().textContent(),/100%/);
  assert.match(await p.locator('#chart .stat').last().textContent(),/100%/);
  await p.click('[data-action=edit]');
  assert(await boxes.first().isChecked() && await boxes.last().isChecked());
  await boxes.first().uncheck();
  await p.click('#save');
  await p.click('#showResults');
  await p.selectOption('#dimension','question1');
  assert.match(await p.locator('#chart .stat').first().textContent(),/0%/);
  await fit(p);
  assert.deepEqual(faults,[]);
  console.log('Offline survey editor, QUICK ZIP with two isolated respondents and owner, local editing and aggregation passed.');
}
(async()=>{
  const b=await chromium.launch({executablePath:process.env.WORKSPACE_BROWSER,headless:true});
  try { await check(b); } finally { await b.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
