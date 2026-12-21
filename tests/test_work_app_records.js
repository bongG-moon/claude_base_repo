// node --test tests/test_work_app_records.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assets = path.join(__dirname,'../standalone-skills/work-app/assets');
const {parseBackup,csvData} = vm.runInNewContext(
  fs.readFileSync(path.join(assets,'record-tools.js'),'utf8') + '\n({parseBackup,csvData})');

const fields = [
  {id:'day',type:'date',label:'점검일',required:true},
  {id:'check',type:'checkbox',label:'점검 여부'},
  {id:'loc',type:'select',options:['A','B'],label:'구역',required:true},
  {id:'issues',type:'multiselect',options:['온도','진동'],label:'이상 항목',required:true,
    showIf:{field:'check',equals:true}},
  {id:'amt',type:'number',label:'측정값'},
  {id:'memo',type:'text',label:'확인',required:true}
];
const first={day:'2024-02-29',check:true,loc:'B',issues:['온도','진동'],amt:-2,memo:'정상'};
const next={day:'2026-01-31',check:false,loc:'A',amt:'',memo:'점검 예정'};
const backup = records=>JSON.stringify({name:'line',fields,records});
const read = text=>parseBackup(text,'line',fields);

test('backup tolerates a BOM and field property order, not schema drift or other apps',()=>{
  const reversed = fields.map(f=>Object.fromEntries(Object.entries(f).reverse()));
  const data = {name:'line',fields:reversed,records:[first,next]};
  assert.equal(JSON.stringify(read('\uFEFF'+JSON.stringify(data))),JSON.stringify(data.records));
  for(const invalid of ['{', 'null', backup([]), backup([null]), backup({}),JSON.stringify({...data,name:'other'}),
      JSON.stringify({...data,fields:reversed.reverse()}),backup([first]).replace('이상 항목','기타')])
    assert.throws(()=>read(invalid));
});

test('all records are checked, including hidden questions, dates and multiselect integrity',()=>{
  for (const changed of [{day:'2026-02-29'},{day:'0000-01-01'},{day:'2026-04-31'},{day:2},
      {check:1},{check:false},{issues:[]},{issues:['진동','진동']},{issues:['기타']},{issues:undefined},
      {amt:'-2'},{amt:null},{loc:'C'},{memo:'   '},{memo:42},{extra:'x'}]) {
    assert.throws(()=>read(backup([next,{...first,...changed}])),/2번째/);
  }
  assert.throws(()=>read(backup([first]).replace(':-2',':1e999')),/측정값/);
});

test('CSV protects text, preserves numeric negatives, and quotes separators and newlines',()=>{
  const data = csvData(fields,[{values:{...first,memo:'  =1+2'}},{values:{...first,memo:'문장,\n"확인"'}}]);
  assert.equal(data.charCodeAt(0),0xfeff);
  assert(data.includes('"온도, 진동","-2","\'  =1+2"'));
  assert(data.includes('"문장,\n""확인"""'));
});

test('changing the deployed app path invalidates a pending read and cached ids',async()=>{
  const location = new URL('https://quick.skhynix.com/app-one/');
  let written=0;
  const collection={find(){location.pathname='/app-two/';return [{id:1,values:{}}];},create(){written++;}};
  const store=vm.runInNewContext(fs.readFileSync(path.join(assets,'store-quick-db.js'),'utf8') + '\nstore',
    {location,CONFIG:{kind:'tasks'},quick:{db:{collection:()=>collection}}});
  await assert.rejects(store.list(),/주소가 변경/);
  await assert.rejects(store.add({}),/다시 확인/);
  assert.equal(written,0);
});
