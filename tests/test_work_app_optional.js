// node --test tests/test_work_app_optional.js. No browser, network or vendor packages.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,'../standalone-skills/work-app/assets/optional.js'),'utf8');
const data = [{values:{id:'00123',state:['A','B'],qty:-2,attachments:[{name:'x',data:'skip'}]}},
  {values:{id:'=2+2',state:['B'],qty:3}}];
const fields = [{id:'id',label:'설비 번호'},{id:'state',label:'상태',type:'multiselect'},{id:'qty',label:'수량'}];

function fixture({modules,kind='collection',lake={table:'demo.equipment',columns:['id','state']},sdk,chartReady}){
  const elements = {},events = [],sheets=[],messages=[],charts=[],listeners={};
  function node(tag,textContent) {
    return {tag,textContent,style:{},children:[],
      set id(v){elements[v]=this;},
      setAttribute(k,v){this[k]=v;},
      append(...items){this.children.push(...items);},
      replaceChildren(...items){this.children=items;},
      before(item){this.beforeNode=item;},after(item){this.afterNode=item;},
      click(){events.push(this.download);},
      querySelector(){return this;},closest(){return this;}};
  }
  const $ = id => elements[id];
  for (const id of ['app','csv','backup','tools','chart','dimension','listHeading','meters']) elements[id]=node('div');
  $('dimension').value='state';
  const store={appName:()=>'deployed-app', checkOwner:async()=>events.push('owner')};
  const libs={
    chart:{default:class {
      constructor(canvas,config){this.canvas=canvas;this.config=config;charts.push(this);}
      destroy(){this.destroyed=true;}
    }},
    xlsx:{
      utils:{book_new:()=>({}),aoa_to_sheet:values=>values,book_append_sheet:(_,sheet)=>sheets.push(sheet)},
      write:()=>new Uint8Array([1,2])
    },
    lake:sdk
  };
  const context={
    window:{addEventListener(k,callback){listeners[k]=callback;}},
    getComputedStyle:()=>({getPropertyValue:()=>'#3459d8'}),
    URL:{createObjectURL:()=>'blob:test'}, Blob, setTimeout(){},
    async mockImport(file){
      events.push(file);
      if (file==='/deployed-app/libs/chart.js') await chartReady;
      return libs[file.split('/').pop().split('.')[0]];
    }
  };
  // Only replace the language-level loader. Test the generated module URLs as passed.
  const install = vm.runInNewContext(source.replace('import(', 'mockImport(')+'\ninstallOptional',context);
  let authorized=true, busy=false, filtered=data;
  const api=install({$,node,fields,store,CONFIG:{modules,kind,lake,storage:'quick-db'},
    active:()=>()=>authorized, ready:()=>authorized && !busy,filteredRows:()=>filtered,
    lock(value){busy=value;api.sync(value);},invalidate(){authorized=false;events.push('invalidated');api.clear();},
    note(text){messages.push(text);},format:x=>Array.isArray(x)?x.join(', '):String(x??'')});
  api.sync(false);
  return {api, $,events,charts,store,sheets,messages,listeners,filter(rows){filtered=rows;}};
}

test('chart renders the complete aggregate and destroys the old instance, including on survey close', async()=>{
  const {api,$,charts,events}=fixture({modules:['chart'],kind:'survey'});
  assert.deepEqual(events,[]);
  assert(!$('xlsx') && !$('lakeQuery'));
  await api.render(data,new Map([['A',1],['B',2],['',0]]));
  assert.deepEqual(events,['/deployed-app/libs/chart.js']);
  assert.equal(charts[0].config.type,'bar');
  assert.equal(charts[0].config.data.datasets[0].data.join(','),'1,2,0');
  assert.equal(charts[0].config.data.labels.join(','),'A,B,미입력');
  assert.match($('chartCanvas')['aria-label'],/B 2건/);
  await api.render(data,new Map([['B',1]]));
  assert(charts[0].destroyed);
  api.clear();
  assert(charts[1].destroyed);
});

test('no pending dynamic import mounts a stale chart after results close', async()=>{
  let resolve;
  const chartReady = new Promise(done=>{resolve=done;});
  const {api,charts}=fixture({modules:['chart'],kind:'survey',chartReady});
  const pending = api.render(data,new Map([['B',1]]));
  api.clear();
  resolve();
  await pending;
  assert.equal(charts.length,0);
});

test('XLSX exports all filtered pages as typed cells, excluding attachments, and rechecks ownership', async()=>{
  const {$,events,store,sheets,filter,messages}=fixture({modules:['xlsx'],kind:'survey'});
  assert.deepEqual(events,[]);
  filter(Array.from({length:22},(_,i)=>data[i%2]));
  await $('xlsx').onclick();
  assert.deepEqual(events,['/deployed-app/libs/xlsx.js','owner','deployed-app.xlsx']);
  assert.equal(sheets[0].length,23);
  assert.equal(sheets[0][1].length,3);
  assert.equal(sheets[0][1][0].v,'00123');
  assert.equal(sheets[0][1][1].v,'A, B');
  assert.equal(sheets[0][1][2].t,'n');
  assert.equal(sheets[0][1][2].v,-2);
  assert.equal(sheets[0][2][0].t,'s');
  assert.equal(sheets[0][2][0].v,'=2+2');
  assert(!JSON.stringify(sheets).includes('skip'));
  store.checkOwner=async()=>{throw Error('sensitive error');};
  await $('xlsx').onclick();
  assert.equal(events.at(-1),'invalidated');
  assert.equal(sheets.length,1);
  assert.match(messages.at(-1),/소유자/);
  assert(!messages.at(-1).includes('sensitive'));
});

test('Lake uses only a fixed limited request on click, projects exactly the requested columns, and stays out of XLSX',async()=>{
  const calls=[];
  const sdk={async execute_result(sql,options){
    calls.push([sql,options]);
    return {columns:['state','other','id'],rows:Array(102).fill(['<script>','private','lake-id'])};
  }};
  const {$,events,listeners,sheets}=fixture({modules:['lake','xlsx'],sdk});
  assert.deepEqual(calls,[]);
  assert.deepEqual(events,[]);
  await $('lakeQuery').onclick();
  assert.deepEqual(events,['/deployed-app/libs/lake.js']);
  assert.equal(calls.length,1);
  assert.equal(calls[0][0],'SELECT id, state FROM demo.equipment LIMIT 100');
  assert.deepEqual({...calls[0][1]},{mode:'secret',app_name:'deployed-app',config:'lakehouse_config.json'});
  assert.equal($('lakeRows').children.length,100);
  assert.deepEqual($('lakeRows').children[0].children.map(c=>c.textContent),['lake-id','<script>']);
  await $('xlsx').onclick();
  assert(!JSON.stringify(sheets).includes('lake-id'));
  listeners.pagehide();
  assert.equal($('lakeRows').children.length,0);
});

test('Lake fails closed on missing or malformed replies without exposing raw SDK errors',async()=>{
  for (const sdk of [{},{execute_result:()=>[{id:1}]},{execute_result:()=>{throw Error('sensitive');}}]){
    const {$}=fixture({modules:['lake'],sdk});
    await $('lakeQuery').onclick();
    assert.match($('lakeStatus').textContent,/lakehouse_config/);
    assert(!String($('lakeStatus').textContent).includes('sensitive'));
    assert.equal($('lakeRows').children.length,0);
  }
  assert.throws(()=>fixture({modules:['lake'],lake:{table:'d.t; DROP',columns:['id']}}),/Lake/);
  assert.throws(()=>fixture({modules:['lake'],lake:{table:'d.t',columns:['*']}}),/Lake/);
  assert.equal(fixture({modules:['lake'],kind:'survey'}).$('lakeQuery'),undefined);
});
