// node --test tests/test_work_app_attachments.js
// Shared attachment logic with an in-memory store and SDK. No live storage or network.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const fs = require('node:fs');
const source = fs.readFileSync(path.join(__dirname,'../standalone-skills/work-app/assets/attachments.js'),'utf8');
const s3 = {origin:'https://storage.example.test',prefix:'dept/demo',config:'s3-config.json'};
function file(size,name='점검.jpg') {
  const data = new Blob([new Uint8Array(size).fill(42)]);
  data.name = name;
  return data;
}

function fixture({enabled=true, presign, failUpload=false, readSize}={}) {
  const elements = {}, calls = [], notes = [], uploads = new Map();
  let cached = [], fresh = [], editing = null, blob;
  const $ = id=>elements[id];
  const node = (tag,text,cls)=>({
    tag,textContent:text,className:cls,children:[],classList:{add(){},remove(){}},
    set id(k){elements[k]=this;},
    add(el){this.children.push(el);},
    append(...children){this.children.push(...children);},
    replaceChildren(...children){this.children=children;},
    setAttribute(){}, addEventListener(){},click(){}
  });
  node('div').id='inputs';
  const urlFor = method=>async(key,opts)=>{
    calls.push(method);
    assert.equal(opts.config,s3.config);
    if(presign)return presign(key,method);
    return {method,key,url:s3.origin+'/'+key+'?private=signed',expires_in:60};
  };
  const fetch = async(url,opts)=>{
    calls.push('transfer');
    assert.equal(opts.redirect,'error');
    assert.equal(opts.credentials,'omit');
    assert.equal(opts.referrerPolicy,'no-referrer');
    const key = new URL(url).pathname;
    if (opts.method==='PUT'){
      if (failUpload)throw Error('private error '+url);
      uploads.set(key,opts.body);
      return new Response(null,{status:200});
    }
    return new Response(readSize ? file(readSize) : uploads.get(key),{status:200});
  };
  class DownloadURL extends URL {
    static createObjectURL(data){blob=data;return 'blob:test';}
    static revokeObjectURL(){}
  }
  const install = vm.runInNewContext(source+'\ninstallAttachments', {
    Option:function(text,value){this.text=text;this.value=value;}, URL:DownloadURL, TextEncoder, Blob,
    btoa, atob, crypto:require('node:crypto').webcrypto, fetch, setTimeout(){},
    quick:{s3:{putUrl:urlFor('PUT'),getUrl:urlFor('GET')}}
  });
  const store={list:async()=>{calls.push('list');return fresh;}};
  const api=install({$,node,store,
    CONFIG:{attachments:true,s3:enabled?s3:null},note:message=>notes.push(message),
    getEditId:()=>editing,getRows:()=>cached,getValues:()=>({title:'점검'})});
  api.begin();
  const choose=(files,where='db')=>{
    $('attachmentTarget').value=where;
    $('attachmentFiles').files=files;
    $('attachmentFiles').onchange();
  };
  return {
    $,api,choose,calls,notes,uploads,store,
    set(rows){fresh=rows;}, load(rows,row){cached=fresh=rows;editing=row?.id??null;api.begin(row);},
    async download(values,i=0){
      const cell=node('td');
      api.render(cell,values);
      blob=null;
      await cell.children[0].children[i].onclick();
      return blob;
    }
  };
}

test('selection checks file, raw bytes and encoded DB budget, edit replaces exactly one row',async()=>{
  const {api,choose,$,calls,load}=fixture({enabled:false});
  assert.equal($('attachmentTarget').children[1].disabled,true);
  for (const bad of [file(1000001),file(1,'demo.html'),file(3,'../x.pdf'),file(0)]) {
    choose([bad]);
    assert($('attachmentError').textContent);
    assert.equal(api.dirty(),false);
  }
  choose(Array.from({length:7},()=>file(1000000)));
  assert.equal($('attachmentList').children.length,7);
  const estimate=$('attachmentUsage').textContent;
  choose([file(200000)]);
  assert.match($('attachmentError').textContent,/9,500,000/);
  assert.equal($('attachmentList').children.length,7);
  assert.equal(calls.length,0);
  const values = await api.prepare({title:'점검'});
  const bytes=Buffer.byteLength(JSON.stringify({values})) + 256;
  assert(estimate.includes(bytes.toLocaleString('ko-KR')),estimate);
  assert.equal(values.attachments[0].base64.length,4*Math.ceil(1000000/3));
  assert.deepEqual(calls,['list']);
  api.checkTotal([values]);
  assert.throws(()=>api.checkTotal([values,{title:'가'.repeat(100000)}]),/한도/);
  assert.throws(()=>api.checkTotal([values,values]),/한도/);
  const row={id:'12',values};
  load([row],row);
  assert.equal(api.dirty(),false);
  assert.equal((await api.prepare({title:'수정'})).attachments.length,7);
  load([row]);
  choose([file(200000)]);
  assert.match($('attachmentError').textContent,/한도/);
});

test('pre-write DB refresh detects concurrent records, changed targets and excess UTF-8 field bytes',async()=>{
  const {api,choose,set,load}=fixture();
  choose([file(1000000)]);
  const bulky={id:'new',values:{memo:'한'.repeat(2800000)}};
  set([bulky]);
  await assert.rejects(api.prepare({title:'점검'}),/한도/);
  load([bulky],bulky);
  set([]);
  await assert.rejects(api.prepare({title:'점검'}),/수정 대상/);
  api.checkTotal([{text:'a'.repeat(9500000-256-Buffer.byteLength('{"values":{"text":""}}'))}]);
  assert.throws(()=>api.checkTotal([{text:'a'.repeat(9500001-256-Buffer.byteLength('{"values":{"text":""}}'))}]),/한도/);
});

test('legacy Base64 and data URLs download as inert byte-for-byte files; malformed backups rejected',async()=>{
  const {api,download}=fixture();
  const data=Buffer.from([0,1,245,255]);
  const base={name:'기록.xlsx',size:data.length,base64:data.toString('base64')};
  assert(api.validate({}));
  for (const f of [base,{name:'보고.ppt',size:4,data:'data:application/octet-stream;base64,'+base.base64},
    {name:'기타.PDF',size:4,dataUrl:'data:;base64,'+base.base64}]) {
    const values={attachments:[f]};
    assert(api.validate(values));
    const blob=await download(values);
    assert.equal(blob.type,'application/octet-stream');
    assert.deepEqual(Buffer.from(await blob.arrayBuffer()),data);
  }
  for (const bad of [null,{},'x',[null],[{...base,size:5}],[{...base,base64:'!!--'}],
    [{...base,name:'a.exe'}],[{...base,size:1e6+1}],[{...base,data:base.base64}],
    [{...base,url:'https://storage.example.test/signed'}]]) {
    assert.equal(api.validate({attachments:bad}),false);
  }
});

test('mixed DB and S3 attachments preserve original locations and never serialize a signed URL',async()=>{
  const {api,choose,uploads,calls,download,load}=fixture();
  choose([file(4,'진동.JPEG')]);
  choose([file(6,'보고서.pptx')],'s3');
  assert.equal(calls.length,0);
  const values = await api.prepare({title:'점검'});
  assert.deepEqual(calls,['PUT','transfer','list']);
  assert.equal(values.attachments[0].storage,'db');
  const remote=values.attachments[1];
  assert.deepEqual(Object.keys(remote).sort(),['key','name','size','storage']);
  assert.match(remote.key,/^dept\/demo\/[a-f0-9]{32}\.pptx$/);
  assert(!JSON.stringify(values).includes('private'));
  assert.equal(uploads.size,1);
  const blob = await download(values,1);
  assert.deepEqual(Buffer.from(await blob.arrayBuffer()),Buffer.alloc(6,42));
  const row={id:1,values};
  load([row],row);
  await api.prepare({title:'수정'});
  assert.equal(calls.filter(t=>t==='PUT').length,1);
  for(const v of [{key:'outside/file.pdf'},{key:'dept/demo/../other.pdf'},{url:'signed'}]){
    assert.equal(api.validate({attachments:[{...remote,...v}]}),false);
  }
});

test('origin, protocol, object and method mismatches stop before PUT. Uncertain PUT is never retried',async()=>{
  for (const invalid of ['https://storage.example.test.bad/file','http://storage.example.test/file',
    'https://user@storage.example.test/file',{url:s3.origin,key:'other'},{url:s3.origin,method:'GET'}]) {
    const {api,choose,calls}=fixture({presign:()=>invalid});
    choose([file(8)],'s3');
    await assert.rejects(api.prepare({}),/S3/);
    assert.deepEqual(calls,['PUT']);
  }
  const {api,choose,calls}=fixture({failUpload:true});
  choose([file(8)],'s3');
  await assert.rejects(api.prepare({}),err=>err.keepEditing && !err.message.includes('private'));
  await assert.rejects(api.prepare({}),/다시 선택/);
  assert.deepEqual(calls,['PUT','transfer']);
});

test('download rejects S3 objects larger or smaller than metadata without exposing URLs',async()=>{
  for(const readSize of [2,5]){
    const {api,choose,download,notes}=fixture({readSize});
    choose([file(4)],'s3');
    const result=await api.prepare({});
    assert.equal(await download(result), null);
    assert.match(notes[0],/다운로드/);
    assert(!notes[0].includes('private'));
  }
});

test('disconnected S3 keeps stored references and DB originals, disables import and remote transfers',async()=>{
  const {api,store,calls,load,download}=fixture({enabled:false});
  const values={attachments:[{name:'현장.jpg',size:1,storage:'db',base64:'YQ=='},
    {name:'확인.pdf',size:12,storage:'s3',key:'dept/demo/test.pdf'}]};
  assert(store.validateAttachments(values));
  assert(!store.validateAttachments({attachments:[null]}));
  assert(!store.validateAttachments({attachments:'bad'}));
  assert(!api.validate(values));
  assert.throws(()=>api.checkTotal([values]),/S3/);
  const row={id:'edit',values};
  load([row],row);
  assert.equal((await download(values)).size,1);
  assert.equal((await api.prepare({})).attachments[1].key,'dept/demo/test.pdf');
  assert.deepEqual(calls,['list']);
});
