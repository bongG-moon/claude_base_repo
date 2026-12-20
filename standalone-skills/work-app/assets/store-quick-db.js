const store = (() => {
  // QUICK scopes this collection to the deployed app. Never read local storage here.
  let knownIds = null;
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  function identifier(row) {
    if (!object(row)) return null;
    if (row.id != null && row._id != null && String(row.id) !== String(row._id)) return null;
    const id = row.id ?? row._id;
    if (typeof id === 'string' && /^[A-Za-z0-9_-]+$/.test(id)) return id;
    return Number.isSafeInteger(id) && id >= 0 ? String(id) : null;
  }
  async function call(method, ...args) {
    const db = typeof quick !== 'undefined' && quick?.db;
    if (typeof db?.collection !== 'function') {
      throw new Error('QUICK 저장소에 연결되지 않았습니다. QUICK에서 앱을 열고 접속 권한을 확인하세요.');
    }
    try {
      return await db.collection('work_app_records')[method](...args);
    } catch {
      throw new Error(method === 'find'
        ? 'QUICK 목록을 읽지 못했습니다. 연결과 접근 권한을 확인하세요.'
        : 'QUICK 반영 여부를 확인하지 못했습니다. 재시도 전에 목록을 새로 고치세요.');
    }
  }
  async function list() {
    knownIds = null;
    const rows = await call('find');
    const invalid = 'QUICK 조회 결과의 항목 번호와 데이터 형식을 확인하세요. 저장을 중단했습니다.';
    if (!Array.isArray(rows)) throw new Error(invalid);
    const ids = new Set();
    const result = rows.map(row => {
      const id = identifier(row);
      if (id === null || ids.has(id) || !object(row.values) ||
          !Object.values(row.values).every(v => v === null || ['string', 'boolean'].includes(typeof v) || Number.isFinite(v))) {
        throw new Error(invalid);
      }
      ids.add(id);
      return {id, values: row.values};
    });
    knownIds = ids;
    return result;
  }
  async function write(method, id, values) {
    if (!knownIds || (method !== 'create' && !knownIds.has(id))) {
      throw new Error('먼저 QUICK 목록을 다시 확인하세요.');
    }
    const args = method === 'create' ? [{values}] : method === 'update' ? [id, {values}] : [id];
    const result = await call(method, ...args);
    // The guide only specifies awaited writes. Reject explicit failures or unknown replies.
    if (result !== undefined && result !== true && !(object(result) && !result.error &&
        result.ok !== false && result.success !== false &&
        (result.ok === true || result.success === true || identifier(result) !== null))) {
      throw new Error('QUICK 저장 결과를 확인할 수 없습니다. 재시도 전에 목록을 새로 고치세요.');
    }
    if (method === 'delete') knownIds?.delete(id);
  }
  return {
    list,
    add: values => write('create', null, values),
    update: (id, values) => write('update', id, values),
    remove: id => write('delete', id)
  };
})();
