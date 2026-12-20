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

function quickStore(collection) {
  return adapter('quick-db', {quick: {db: {collection(name) {
    assert.equal(name, 'work_app_records');
    return collection;
  }}}});
}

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
