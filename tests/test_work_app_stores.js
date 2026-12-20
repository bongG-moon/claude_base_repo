// node --test tests/test_work_app_stores.js — no browser, server or network.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function adapter(name, globals = {}) {
  const filename = path.join(__dirname, '..', 'standalone-skills', 'work-app', 'assets', 'store-' + name + '.js');
  return vm.runInNewContext(fs.readFileSync(filename, 'utf8') + '\nstore', {
    CONFIG: {name: 'team-a'}, ...globals
  }, {filename});
}

test('temporary records do not leak between instances or reappear after deletion', async () => {
  const store = adapter('memory');
  await store.add({title: '첫 기록'});
  const [row] = await store.list();
  row.values.title = 'unsaved';
  assert.equal((await store.list())[0].values.title, '첫 기록');
  await store.update(row.id, {title: '수정'});
  assert.equal((await store.list())[0].values.title, '수정');
  assert.equal((await adapter('memory').list()).length, 0);
  await store.remove(row.id);
  await assert.rejects(store.update(row.id, {}), /없습니다/);
  assert.equal((await store.list()).length, 0);
});

test('browser storage denial never becomes a successful temporary save', async () => {
  let database;
  const store = adapter('browser', {location: {pathname: '/demo/index.html'}, indexedDB: {
    open(name) { database = name; throw new Error('sensitive'); }
  }});
  await assert.rejects(store.add({}), /저장 권한/);
  assert.equal(database, 'work-app:team-a:/demo/index.html');
});

test('SQLite adapter sends JSON only to the same loopback origin', async () => {
  const id = 'a'.repeat(32);
  const location = {origin: 'http://127.0.0.1:12345'};
  const calls = [];
  const store = adapter('sqlite', {location, fetch: async (url, init) => {
    assert.equal(init.mode, 'same-origin');
    assert.equal(init.redirect, 'error');
    const values = init.body ? JSON.parse(init.body).values : undefined;
    calls.push([init.method, url, values?.title]);
    const response = {GET: [{id, values: {}}], POST: {id, values}, PUT: {id, values}, DELETE: {ok: true}};
    return {ok: true, json: async () => response[init.method]};
  }});
  await store.add({title: '입력'});
  const [row] = await store.list();
  await store.update(row.id, {title: '변경'});
  await store.remove(id);
  await assert.rejects(store.remove('../bad'), /잘못된/);
  location.origin = 'null';
  await assert.rejects(store.add({}), /로컬 실행기/);
  assert.deepEqual(calls, [['POST', '/api/records', '입력'], ['GET', '/api/records', undefined],
    ['PUT', '/api/records/' + id, '변경'], ['DELETE', '/api/records/' + id, undefined]]);
});

function quickStore(collection, fields = []) {
  return adapter('quick-db', {location:{origin:'https://quick.skhynix.com',pathname:'/team-a/'},
    CONFIG: {name:'team-a', fields}, quick: {db: {collection(name) {
    assert.equal(name, 'work_app_records');
    return collection;
  }}}});
}

function surveyStore(readFile, location={origin:'http://quick.skhynix.com',pathname:'/published-name/index.html'}) {
  const calls = [], records = [];
  const db = {collection(name) {
    assert.equal(name, 'work_app_records');
    return {
      async create(record) {
        calls.push('create');
        records.push({id: records.length+1, ...record});
      },
      async find() { calls.push('find'); return records.slice(); }
    };
  }};
  const store = adapter('quick-db', {location, CONFIG:{kind:'survey', name:'original'},
    quick:{db,secrets:{readFile}}});
  return {calls,store};
}

test('QUICK survey submits without reading anyone else and rechecks the owner on each results request', async () => {
  let owner=true;
  const {store,calls} = surveyStore(async (app,file) => {
    calls.push([app,file]);
    if (!owner) throw {status:403};
    return 'work-app-owner-v1\r\n';
  });
  await store.add({comment:'참여'});
  assert.deepEqual(calls,['create']);
  assert.equal(store.update,undefined);
  assert.equal(store.remove,undefined);
  const marker = ['published-name','work-app-owner.txt'];
  assert.equal((await store.list())[0].values.comment,'참여');
  assert.deepEqual(calls,['create',marker,'find']);
  await store.list(()=>false);
  owner=false;
  await assert.rejects(store.list(),/소유자 계정/);
  await store.add({comment:'다른 응답'});
  assert.deepEqual(calls,['create',marker,'find',marker,marker,'create']);
});

test('QUICK survey fails closed on missing SDK, wrong host, unreadable or invalid owner marker', async () => {
  for (const read of [undefined, ()=>false, ()=>'not-owner', () => ({ok:true}), ()=>{throw {status:404}},
    ()=>{throw Error('private')}, ()=>{throw {response:{status:403}}}]) {
    const {store,calls}=surveyStore(read);
    await assert.rejects(store.list(),err=>!err.message.includes('private'));
    assert.deepEqual(calls,[]);
  }
  for (const url of ['file:///tmp/index.html','https://quick.skhynix.com.example/app/',
    'https://quick.skhynix.com/reserved/','https://quick.skhynix.com/%2Fapp/', 'http://quick.skhynix.com/']) {
    const {store,calls} = surveyStore(()=>assert.fail('must not ask for an owner marker'),new URL(url));
    await assert.rejects(store.add({}),/연결되지/);
    await assert.rejects(store.list(),/연결되지/);
    assert.deepEqual(calls,[]);
  }
  const store = adapter('quick-db',{CONFIG:{kind:'survey'},
    location:{origin:'http://quick.skhynix.com', pathname:'/test/'}});
  await assert.rejects(store.add({}),/연결되지/);
  await assert.rejects(store.list(),/소유자 확인 기능/);
});

test('QUICK survey never reads a different app after an owner check or retries an uncertain submission', async () => {
  const location = new URL('https://quick.skhynix.com/team-a/');
  const {store, calls} = surveyStore(async () => {
    location.pathname = '/team-b/';
    return 'work-app-owner-v1';
  }, location);
  await assert.rejects(store.list(), /주소가 변경/);
  assert.deepEqual(calls, []);

  let submits = 0;
  const usingDb = adapter('quick-db', {location, CONFIG:{kind:'survey'}, quick:{db:{
    collection() {
      return {
        create() {
          if (++submits === 1) throw Error('private');
          return {ok:false, error:'private'};
        },
        find() { assert.fail('respondents must never read existing records'); }
      };
    }
  }}});
  for (const attempt of [1, 2]) {
    await assert.rejects(usingDb.add({}), err=>err.message.includes('중복 제출') && !err.message.includes('private'));
    assert.equal(submits, attempt);
  }
});

test('QUICK only accepts arrays for configured multiple choice questions', async () => {
  const fields = [
    {id:'used', type:'checkbox'},
    {id:'usage', type:'multiselect', options:['A, B','C','D'], required:true,
      showIf:{field:'used', equals:true}},
    {id:'next', type:'multiselect', options:['A','B']}
  ];
  let rows = [];
  const store = quickStore({
    find: () => rows.slice(),
    create(body) { rows.push({id:'s1', ...body}); },
    update(id, body) { rows[0] = {id, ...body}; }
  }, fields);
  await store.list();
  const values = {used:true, usage:['A, B','D'], next:[]};
  await store.add(values);
  assert.deepEqual((await store.list())[0].values, values);
  const hidden = {used:false, next:['B']};
  await store.update('s1', hidden);
  assert.deepEqual((await store.list())[0].values, hidden);
  for (const bad of [{...values, usage:[]}, {...values, usage:['D','D']}, {...values, usage:'C'},
    {...values, usage:[{}]}, {...values, usage:['other']}, {...values, unknown:['C']},
    {...values, used:false}, {...values, next:null}, {used:true, next:[]}]) {
    await assert.rejects(store.update('s1', bad), /형식/);
    assert.deepEqual(rows[0].values, hidden);
    const saved = rows;
    rows = [{id:'s1', values:bad}];
    await assert.rejects(store.list(), /형식/);
    rows = saved;
    await store.list();
  }
});

test('QUICK adapter accepts unambiguous record ids and handles one record at a time', async () => {
  const records = [];
  const store = quickStore({
    find: () => records.slice(),
    create(body) { records.push({_id: 'item-1', ...body}); },
    update(id, body) { records[0] = {id, ...body}; return {ok: true}; },
    delete(id) { return records.pop().id === id; }
  });
  await store.list();
  await store.add({title: '기록'});
  const [row] = await store.list();
  assert.equal(row.id, 'item-1');
  await store.update(row.id, {title: '수정'});
  assert.equal((await store.list())[0].values.title, '수정');
  await store.remove(row.id);
  await assert.rejects(store.remove(row.id), /다시 확인/);
  assert.equal(records.length, 0);
});

test('QUICK rejects ambiguous data, failed writes, and missing SDK without leaking errors', async () => {
  await assert.rejects(adapter('quick-db').list(), /연결되지/);
  const collection = {find: () => [{id: 1, values: {}}]};
  const store = quickStore(collection);
  await store.list();
  collection.create = () => ({ok: false, error: 'private'});
  await assert.rejects(store.add({}), err => !err.message.includes('private'));
  collection.create = () => { throw Error('private'); };
  await assert.rejects(store.add({}), err => !err.message.includes('private'));
  for (const invalid of [null, {}, [{}], [{id: 1, _id: 2, values: {}}],
    [{id: 1, values: {}}, {id: '1', values: {}}], [{id: 1, values: {title: {}}}]]) {
    collection.find = () => invalid;
    await assert.rejects(store.list(), /형식/);
    await assert.rejects(store.remove('1'), /먼저/);
  }
});
