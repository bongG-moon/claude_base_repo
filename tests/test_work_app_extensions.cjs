// Offline integration. Run with the existing Chrome, playwright-core and Python 3.11+.
// node tests/test_work_app_extensions.cjs [installed/source/skills/work-app/scripts/work_app.py]
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const {execFileSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');

const executable = path.resolve(process.argv[2] || path.join(__dirname,'../standalone-skills/work-app/scripts/work_app.py'));
const temp = fs.realpathSync(os.tmpdir());
const root = fs.mkdtempSync(path.join(temp,'quick-extensions-'));
const site = 'https://quick.skhynix.com', s3 = 'https://offline-store.skhynix.com';
const fields = [{id:'title',label:'설비',type:'text',required:true},
  {id:'status',label:'상태',type:'select',options:['대기','완료'],required:true}];
const python = (...args) => execFileSync('python',['-X','utf8','-B',...args],{cwd:root,encoding:'utf-8'});

// Only the temporary skill copy has this Lake fixture. Do not read any secrets or use live Lake.
function fixtureSkill() {
  const source = path.resolve(path.dirname(executable),'..');
  const dest = path.join(root,'test-skill');
  for(const part of ['assets','scripts'])fs.cpSync(path.join(source,part),path.join(dest,part),{recursive:true});
  const dir = path.join(dest,'assets/modules');
  const manifest = path.join(dir,'manifest.json');
  const info = JSON.parse(fs.readFileSync(manifest,'utf8'));
  const sdk = [
    'window.lakeLoaded=true;',
    'export async function execute_result(sql,options) {',
    '  window.lakeCalls.push({sql,options});',
    "  return [{name:'LAKE-TEST',status:'<b>외부 자료</b>'}];",
    '}'
  ].join('\n');
  fs.writeFileSync(path.join(dir,'lake.js'),sdk);
  Object.assign(info.lake,{source:'offline-test-fixture',sha256:createHash('sha256').update(sdk).digest('hex')});
  fs.writeFileSync(manifest,JSON.stringify(info));
  return path.join(dest,'scripts/work_app.py');
}

function build(name, args, libraries=[], {program=executable,kind='collection',schema=fields,share=false}={}) {
  const job={name,kind,title:'시험 설비',fields:schema};
  if(share)job.storage='memory';
  fs.writeFileSync(path.join(root,'job.json'),JSON.stringify(job));
  let command=['build','job.json'];
  if(share){
    const local=JSON.parse(python(program,...command));
    assert.equal(local.status,'local_built');
    command=['share',path.dirname(local.path)];
  }
  const result = JSON.parse(python(program,...command,...args));
  assert.equal(result.status,'handoff_ready',JSON.stringify(result));
  const dir = path.dirname(result.path);
  const names = ['index.html','quick-access.json',...libraries.map(n=>'libs/'+n+'.js')];
  python('-c',String.raw`
from pathlib import Path
from zipfile import ZipFile
import sys
archive = Path(sys.argv[1])
with ZipFile(archive) as z:
    assert z.testzip() is None
    assert sorted(z.namelist()) == sorted(sys.argv[2:]), z.namelist()
    for name in z.namelist():
        assert z.read(name) == (archive.parent / 'upload' / name).read_bytes()
`,result.path,...names);
  return {dir, url:site+'/'+name+'/', files:new Map(names.map(n=>[n,fs.readFileSync(path.join(dir,'upload',n))]))};
}

// Parse the emitted XLSX independently. Do not use the same library for writing and testing.
function sheet(file) {
  return JSON.parse(python('-c',String.raw`
from zipfile import ZipFile
import sys, json, xml.etree.ElementTree as ET
with ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    def all_text(cell):
        return ''.join(t.text or '' for t in cell.findall('.//{*}t'))
    strings = []
    if 'xl/sharedStrings.xml' in z.namelist():
        strings = [all_text(el) for el in ET.fromstring(z.read('xl/sharedStrings.xml'))]
    def value(c):
        v = c.findtext('{*}v')
        return strings[int(v)] if c.get('t')=='s' else (v or all_text(c))
    tab = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    assert tab.find('.//{*}f') is None, 'untrusted cell was written as an Excel formula'
    print(json.dumps([[value(c) for c in row.findall('{*}c')] for row in tab.findall('.//{*}row')]))
`,file));
}

// Hold large rows inside the browser, away from CDP and stdout.
const sdk = `
window.records=[];
window.lakeCalls=[];
window.owner=true;
window.storageCalls=[];
window.transferOptions=[];
const realFetch=window.fetch.bind(window);
window.fetch=(url,options={})=>{
  transferOptions.push([options.redirect,options.credentials]);
  return realFetch(url,options);
};
window.quick={
  db:{collection(key){
    if(key!=='work_app_records')throw Error('unexpected collection');
    return {
      async create({values}){const row={id:records.length+1,values:structuredClone(values)};records.push(row);return row;},
      async update(id,{values}){const row=records.find(r=>String(r.id)===id); row.values=structuredClone(values);return row;},
      async find(){return structuredClone(records);}
    };
  }},
  secrets:{async readFile(app,file){
    if(!window.owner||file!=='work-app-owner.txt')throw {status:403};
    return 'work-app-owner-v1';
  }},
  s3:{
    putUrl:(key,options)=>presign('PUT',key,options),
    getUrl:(key,options)=>presign('GET',key,options)
  }
};
function presign(method,key,options){
  storageCalls.push({method,key,options});
  const origin=window.badOrigin?'https://offline-store.skhynix.com.invalid':'${s3}';
  return {method,key,expires_in:30,url:origin+'/'+key+'?ephemeral-example=only'};
}
`;

async function openApp(browser,app,faults) {
  const context=await browser.newContext({offline:true,serviceWorkers:'block'});
  const p=await context.newPage();
  p.setDefaultTimeout(10000);
  p.on('pageerror',err=>faults.push(String(err)));
  p.on('console',msg=>{if(msg.type()==='error'&&msg.text().includes('Content Security Policy'))faults.push(msg.text());});
  const objects=new Map(), calls=[];
  await context.route('**/*',route=>{
    const request=route.request(), url=request.url();
    if(url===site+'/reserved/quick.js')return route.fulfill({contentType:'application/javascript',body:sdk});
    if(url.startsWith(app.url)){
      const file=url.slice(app.url.length)||'index.html';
      if(app.files.has(file))return route.fulfill({contentType:file==='index.html'?'text/html':'application/javascript',
        body:app.files.get(file)});
    }
    if(url.startsWith(s3+'/')){
      const headers={'access-control-allow-origin':site,'access-control-allow-methods':'PUT, GET, OPTIONS',
        'access-control-allow-headers':'content-type'};
      if(request.method()==='OPTIONS')return route.fulfill({status:204,headers});
      const key=new URL(url).pathname;
      calls.push(request.method());
      if(request.method()==='PUT'){
        objects.set(key,request.postDataBuffer());
        return route.fulfill({status:200,headers,body:''});
      }
      if(request.method()==='GET'&&objects.has(key))return route.fulfill({headers,body:objects.get(key)});
    }
    faults.push('unexpected request: '+new URL(url).origin);return route.abort();
  });
  await p.goto(app.url);
  await p.locator('#save').waitFor({state:'attached'});
  return {p,calls,objects};
}

async function count(p,n){
  await p.waitForFunction(n=>document.querySelector('#total')?.textContent===String(n)
    && !document.querySelector('#refresh').disabled,n);
}
async function menu(p){
  if(!await p.locator('#tools').evaluate(el=>el.open))await p.click('#tools > summary');
}
async function download(p,selector){
  if(['#xlsx','#backup'].includes(selector))await menu(p);
  const [file]=await Promise.all([p.waitForEvent('download'),p.locator(selector).first().click()]);
  return file.path();
}
async function restore(p,file,successCount){
  let confirmed=false;
  const respond=async dialog=>{confirmed=true;await (successCount ? dialog.accept() : dialog.dismiss());};
  p.on('dialog',respond);
  try {
    await menu(p);
    const [picker]=await Promise.all([p.waitForEvent('filechooser'),p.click('#restore')]);
    await picker.setFiles(file);
    if(successCount)await count(p,successCount);
    else await p.locator('#notice.error').waitFor();
    assert.equal(confirmed,!!successCount);
  } finally { p.off('dialog',respond); }
}
async function enter(p,title,status='대기'){
  await p.fill('[name=title]',title);
  await p.selectOption('[name=status]',status);
}
const attachment=(name,size,n=17)=>({name,mimeType:'image/jpeg',buffer:Buffer.alloc(size,n)});

async function dbQuota(browser,faults){
  const app=build('db-check',['--access','login','--shared-edit','--attachments']);
  const {p}=await openApp(browser,app,faults);
  await count(p,0);
  assert.equal(await p.inputValue('#attachmentTarget'),'db');
  assert(await p.locator('#attachmentTarget option[value=s3]').isDisabled());
  await enter(p,'A');
  await p.setInputFiles('#attachmentFiles',attachment('large.jpg',1_000_001));
  assert.match(await p.innerText('#attachmentError'),/1 MB/);
  assert.equal(await p.locator('#attachmentList li').count(),0);
  const seven=Array.from({length:7},(_,i)=>attachment(i+'.jpg',1_000_000,i+1));
  await p.setInputFiles('#attachmentFiles',seven);
  assert.equal(await p.locator('#attachmentList li').count(),7);
  assert.match(await p.innerText('#attachmentUsage'),/9,3\d\d,\d{3}/);
  await p.click('#save');await count(p,1);
  const downloaded=await download(p,'#rows .file-download');
  assert(seven[0].buffer.equals(fs.readFileSync(downloaded)),'database download differs');
  // Editing a near-capacity record must account for replacement, not duplicate it.
  await p.click('[data-action=edit]');
  await p.fill('[name=title]','편집됨');await p.click('#save');
  await p.locator('#rows').getByText('편집됨').first().waitFor();
  await p.setInputFiles('#attachmentFiles',attachment('extra.jpg',200_000));
  assert.match(await p.innerText('#attachmentError'),/9,500,000/);
  assert.equal(await p.locator('#attachmentList li').count(),0);
  // Another row appeared after the local meter had been computed.
  await enter(p,'제출 전 재확인');
  await p.evaluate(()=>records.push({id:2,values:{title:'가'.repeat(60_000),status:'대기'}}));
  await p.click('#save');
  await p.locator('#notice.error').waitFor();
  assert.match(await p.innerText('#notice'),/9,500,000/);
  assert.equal(await p.evaluate(()=>records.length),2);
  await p.evaluate(()=>records.pop());
  const backup=await download(p,'#backup');
  const data=JSON.parse(fs.readFileSync(backup,'utf8'));
  assert.equal(data.records.length,1);
  assert.equal(data.records[0].attachments.length,7);
  data.records.push({title:'가'.repeat(60_000),status:'대기'});
  const over=path.join(root,'over.json');
  fs.writeFileSync(over,JSON.stringify(data));
  await p.evaluate(()=>{records.length=0;});
  await p.reload();await count(p,0);
  await restore(p,over,0);
  assert.match(await p.innerText('#notice'),/9,500,000/);
  assert.equal(await p.evaluate(()=>records.length),0);
  await restore(p,backup,1);
  assert(seven[0].buffer.equals(fs.readFileSync(await download(p,'#rows .file-download'))),'restored database file differs');
  await p.evaluate(()=>{records[0].values.attachments=[{
    name:'legacy.jpg',size:3,dataUrl:'data:image/jpeg;base64,AQID'
  }];});
  await p.click('#refresh');
  await p.locator('#rows .file-download').filter({hasText:'legacy.jpg'}).waitFor();
  assert(Buffer.from([1,2,3]).equals(fs.readFileSync(await download(p,'#rows .file-download'))));
  await p.context().close();
  console.log('Passed DB per-file cap, seven 1 MB files, replacement, selection, pre-write and restore budget checks.');
}

async function extensions(browser,faults){
  const args=['--access','restricted','--team','품질팀','--owner-included','--shared-edit',
    '--module','chart','--module','xlsx','--module','lake','--lake-table','demo.equipment','--lake-columns','name,status',
    '--attachments','--s3-origin',s3,'--s3-prefix','qa/demo','--s3-config','s3-config.json'];
  const app=build('extensions',args,['chart','xlsx','lake'],{program:fixtureSkill()});
  assert.deepEqual(JSON.parse(app.files.get('quick-access.json')),{login_required:true,allowed_teams:['품질팀']});
  const form=JSON.parse(fs.readFileSync(path.join(app.dir,'lakehouse_config.example.json'),'utf8'));
  assert.equal(form.user_id,'');assert.equal(form.token,'');
  const bucket=JSON.parse(fs.readFileSync(path.join(app.dir,'s3-config.example.json'),'utf8'));
  assert.equal(bucket.endpoint,s3);assert.equal(bucket.accessKey,'');assert.equal(bucket.secretKey,'');
  const {p,objects,calls}=await openApp(browser,app,faults);
  await count(p,0);
  const dbFile=attachment('local.jpg',431), remote=attachment('remote.jpg',973,99);
  await enter(p,'=1+1');
  await p.setInputFiles('#attachmentFiles',dbFile);
  await p.selectOption('#attachmentTarget','s3');
  await p.setInputFiles('#attachmentFiles',remote);
  await p.selectOption('#attachmentTarget','db');
  assert.equal(await p.locator('#attachmentList li').count(),2);
  await p.click('#save');await count(p,1);
  assert.deepEqual(calls,['PUT']);
  assert(remote.buffer.equals([...objects.values()][0]),'S3 upload differs');
  assert(remote.buffer.equals(fs.readFileSync(await download(p,'#rows .file-download:text("remote.jpg")'))),'S3 download differs');
  assert.deepEqual(calls,['PUT','GET']);
  assert.deepEqual(await p.evaluate(()=>transferOptions),[['error','omit'],['error','omit']]);
  const requests=await p.evaluate(()=>storageCalls);
  assert(requests.every(r=>r.options.config==='s3-config.json' && r.key.startsWith('qa/demo/')));
  assert.equal(requests[0].key,requests[1].key);
  await enter(p,'다른 설비','완료');await p.click('#save');await count(p,2);
  await p.fill('#search','=1+1');
  await p.locator('#chartCanvas').waitFor();
  await p.waitForFunction(()=>document.querySelector('#chartCanvas')?.getAttribute('aria-label')?.includes('2건'));
  const chart=await p.evaluate(async()=>{
    const node=document.getElementById('chartCanvas');
    const mod=await import(new URL('./libs/chart.js',location.href));
    const Chart=mod.default??mod.Chart??globalThis.Chart;
    const pixels=node.getContext('2d').getImageData(0,0,node.width,node.height).data;
    return {values:Chart.getChart(node).data.datasets[0].data,ink:pixels.some(channel=>channel>0)};
  });
  assert.deepEqual(chart,{values:[1,1],ink:true});
  assert.equal(await p.evaluate(()=>window.lakeLoaded),undefined);
  await p.click('#lakeQuery');
  await p.locator('#lakeRows td').first().waitFor();
  assert.deepEqual(await p.locator('#lakeRows td').allTextContents(),['LAKE-TEST','<b>외부 자료</b>']);
  assert.equal(await p.locator('#lakeRows b').count(),0);
  assert.deepEqual(await p.evaluate(()=>lakeCalls),[{
    sql:'SELECT name, status FROM demo.equipment LIMIT 100',
    options:{mode:'secret',app_name:'extensions',config:'lakehouse_config.json'}
  }]);
  const workbook=await download(p,'#xlsx');
  assert.deepEqual(sheet(workbook),[['설비','상태'],['=1+1','대기']]);
  const backup=await download(p,'#backup');
  const raw=fs.readFileSync(backup,'utf8');
  assert(!raw.includes('ephemeral-example')&&!raw.includes('LAKE-TEST')&&!raw.includes(remote.buffer.toString('base64')));
  const data=JSON.parse(raw);
  assert.equal(data.records.length,2);
  const [embedded,link]=data.records[0].attachments;
  assert.equal(embedded.base64,dbFile.buffer.toString('base64'));
  assert.deepEqual(link,{name:remote.name,size:remote.buffer.length,storage:'s3',key:requests[0].key});
  await p.evaluate(()=>{records.length=0;});
  await p.click('#refresh');await count(p,0);
  await restore(p,backup,2);
  assert.deepEqual(calls,['PUT','GET'],'restoring metadata must not copy the S3 object');
  assert.deepEqual(await p.evaluate(()=>records.map(r=>r.values)),data.records);
  // Reject a bad pre-signed origin before any request, even if it resembles the allowed host.
  await p.evaluate(()=>{window.badOrigin=true;});
  await enter(p,'거부 대상');
  await p.selectOption('#attachmentTarget','s3');await p.setInputFiles('#attachmentFiles',remote);
  await p.click('#save');await p.locator('#notice.error').waitFor();
  assert.match(await p.innerText('#notice'),/S3/);
  assert.doesNotMatch(await p.innerText('#notice'),/ephemeral-example/);
  assert.deepEqual(calls,['PUT','GET']);
  assert.equal(await p.evaluate(()=>transferOptions.length),2,'bad origins must be blocked before fetch');
  assert.equal(await p.evaluate(()=>records.length),2);
  await p.evaluate(()=>{
    for(let i=0;i<16;i++)records.push({id:i+3,values:{title:'추가 '+i,status:'완료'}});
  });
  await p.click('#refresh');await count(p,18);
  await p.fill('#search','추가');
  assert.equal(await p.locator('#rows tr').count(),15);
  assert.equal(sheet(await download(p,'#xlsx')).length,17,'all matching pages and one header row');
  await p.context().close();
  console.log('Passed real chart rendering, filtered XLSX contents, mock Lake selection, mixed storage, mock S3 transfer and wrong-origin denial.');
}

async function survey(browser,faults){
  const app=build('survey-check',['--access','login','--ack-db-scope','--module','chart','--module','xlsx'],
    ['chart','xlsx'],{kind:'survey',schema:[fields[1]]});
  const {p}=await openApp(browser,app,faults);
  let downloads=0;
  p.on('download',()=>downloads++);
  assert.equal(await p.locator('#chartCanvas,#xlsx').count(),0);
  await p.evaluate(()=>records.push({id:1,values:{status:'대기'}}));
  await p.click('#showResults');await count(p,1);
  await p.locator('#chartCanvas').waitFor();
  await menu(p);await p.evaluate(()=>{window.owner=false;});
  await p.click('#xlsx');await p.locator('#notice.error').waitFor();
  assert.equal(await p.locator('#chartCanvas,#xlsx,#tools,#rows').count(),0);
  assert.equal(downloads,0);
  await p.context().close();
  console.log('Passed survey owner recheck and chart/Excel removal on revocation.');
}

async function layouts(browser,faults) {
  for(const kind of ['tasks','checklist']){
    const app=build(kind,['--access','login','--shared-edit','--attachments','--module','chart'],['chart'],{kind,share:true});
    const {p}=await openApp(browser,app,faults);
    await count(p,0);
    if(kind==='tasks'){
      await p.click('#newTask');
      await enter(p,kind);
    } else {
      await p.fill('[name=title]',kind);
      await p.click('[data-value="대기"]');
    }
    const file=attachment(kind+'.jpg',777);
    await p.setInputFiles('#attachmentFiles',file);
    await p.click('#save');await count(p,1);
    await p.locator('#chartCanvas').waitFor();
    if(!await p.locator('.file-download:visible').count())await p.click('#showTable');
    assert(file.buffer.equals(fs.readFileSync(await download(p,'.file-download:visible'))));
    await p.context().close();
  }
  console.log('Passed local share with chart and attachment controls for task and inspection layouts.');
}

(async()=>{
  let browser;
  try {
    browser=await chromium.launch({headless:true,executablePath:process.env.WORKSPACE_BROWSER});
    const faults=[];
    await dbQuota(browser,faults);
    await extensions(browser,faults);
    await survey(browser,faults);
    await layouts(browser,faults);
    assert.deepEqual(faults,[]);
  } finally {
    await browser?.close();
    assert.equal(path.dirname(fs.realpathSync(root)),temp);
    assert.match(path.basename(root),/^quick-extensions-/);
    fs.rmSync(root,{recursive:true,force:true});
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
