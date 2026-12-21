const store = (() => {
  // QUICK scopes this collection to the deployed app. Never read local storage here.
  const survey = CONFIG.kind === 'survey';
  let knownIds = null;
  let initialName;
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const multi = new Map((CONFIG.fields || []).filter(f => f.type === 'multiselect').map(f => [f.id, f]));
  function validValues(values) {
    if (!object(values)) return false;
    if (CONFIG.attachments && !store.validateAttachments(values)) return false;
    for (const [key, value] of Object.entries(values)) {
      if (CONFIG.attachments && key === 'attachments') continue;
      if (!multi.has(key) && value !== null && !['string', 'boolean'].includes(typeof value)
          && !Number.isFinite(value)) return false;
    }
    for (const [key, field] of multi) {
      const rule = field.showIf;
      if (rule && values[rule.field] !== rule.equals) {
        if (Object.hasOwn(values, key)) return false;
        continue;
      }
      const selected = values[key];
      if (!Array.isArray(selected) || (field.required && !selected.length)
          || selected.length > field.options.length || !selected.every(v => field.options.includes(v))
          || new Set(selected).size !== selected.length) return false;
    }
    return true;
  }
  function identifier(row) {
    if (!object(row)) return null;
    if (row.id != null && row._id != null && String(row.id) !== String(row._id)) return null;
    const id = row.id ?? row._id;
    if (typeof id === 'string' && /^[A-Za-z0-9_-]+$/.test(id)) return id;
    return Number.isSafeInteger(id) && id >= 0 ? String(id) : null;
  }
  function appName() {
    const here = globalThis.location;
    const name = here?.pathname?.split('/')[1];
    if (!['https://quick.skhynix.com', 'http://quick.skhynix.com'].includes(here?.origin) ||
        !/^[A-Za-z0-9_-]+$/.test(name || '') || name.toLowerCase() === 'reserved') {
      throw new Error('QUICK 저장소에 연결되지 않았습니다. 배포한 앱의 QUICK 주소로 열어 주세요.');
    }
    initialName ??= name;
    if (initialName !== name) throw new Error('QUICK 앱 주소가 변경되었습니다. 새로고침하세요.');
    return name;
  }
  // This gates this app's results UI. QUICK does not document a per-operation DB ACL.
  async function checkOwner() {
    const name = appName();
    if (typeof quick === 'undefined' || typeof quick?.secrets?.readFile !== 'function') {
      throw new Error('QUICK 소유자 확인 기능을 사용할 수 없습니다. QUICK에서 다시 열어 주세요.');
    }
    let marker;
    try {
      marker = await quick.secrets.readFile(name, 'work-app-owner.txt');
    } catch (error) {
      const code = Number(error?.status ?? error?.response?.status);
      if (code === 401 || code === 403) throw new Error('앱 소유자 계정으로 로그인한 뒤 다시 확인하세요.');
      if (code === 404) throw new Error('앱 소유자가 QUICK Secrets에 work-app-owner.txt를 등록해야 합니다.');
      throw new Error('소유자를 확인하지 못했습니다. 로그인, 확인 파일과 네트워크 연결을 점검하세요.');
    }
    if (typeof marker !== 'string' || marker.trim() !== 'work-app-owner-v1') {
      throw new Error('앱 소유자의 QUICK Secrets에서 work-app-owner.txt 등록 내용과 형식을 확인하세요.');
    }
    if (name !== appName()) throw new Error('QUICK 앱 주소가 변경되었습니다. 새로고침하세요.');
  }
  async function call(method, ...args) {
    appName();
    const db = typeof quick !== 'undefined' && quick?.db;
    if (typeof db?.collection !== 'function') {
      throw new Error('QUICK 저장소에 연결되지 않았습니다. QUICK에서 앱을 열고 접속 권한을 확인하세요.');
    }
    try {
      return await db.collection('work_app_records')[method](...args);
    } catch {
      if (survey && method === 'create') {
        throw new Error('응답이 제출됐는지 확인할 수 없습니다. 중복 제출을 막으려면 관리자에게 먼저 확인하세요.');
      }
      throw new Error(method === 'find'
        ? 'QUICK 목록을 읽지 못했습니다. 연결과 접근 권한을 확인하세요.'
        : 'QUICK 반영 여부를 확인하지 못했습니다. 재시도 전에 목록을 새로 고치세요.');
    }
  }
  async function list(current = () => true) {
    knownIds = null;
    if (survey) {
      await checkOwner();
      if (!current()) return [];
    }
    const rows = await call('find');
    appName();
    if (!current()) return [];
    const invalid = 'QUICK 조회 결과의 항목 번호와 데이터 형식을 확인하세요. 저장을 중단했습니다.';
    if (!Array.isArray(rows)) throw new Error(invalid);
    const ids = new Set();
    const result = rows.map(row => {
      const id = identifier(row);
      if (id === null || ids.has(id) || !validValues(row.values)) {
        throw new Error(invalid);
      }
      ids.add(id);
      return {id, values: row.values};
    });
    if (!survey) knownIds = ids;
    return result;
  }
  async function write(method, id, values) {
    if (!survey && (!knownIds || (method !== 'create' && !knownIds.has(id)))) {
      throw new Error('먼저 QUICK 목록을 다시 확인하세요.');
    }
    if (method !== 'delete' && !validValues(values)) throw new Error('저장할 응답 형식과 선택지를 확인하세요.');
    const args = method === 'create' ? [{values}] : method === 'update' ? [id, {values}] : [id];
    const result = await call(method, ...args);
    // The guide only specifies awaited writes. Reject explicit failures or unknown replies.
    if (result !== undefined && result !== true && !(object(result) && !result.error &&
        result.ok !== false && result.success !== false &&
        (result.ok === true || result.success === true || identifier(result) !== null))) {
      throw new Error(survey ? '응답이 제출됐는지 확인할 수 없습니다. 중복 제출을 막으려면 관리자에게 먼저 확인하세요.'
        : 'QUICK 저장 결과를 확인할 수 없습니다. 재시도 전에 목록을 새로 고치세요.');
    }
    if (method === 'delete') knownIds?.delete(id);
  }
  const add = values => write('create', null, values);
  if (survey) return {list, add, appName, checkOwner};
  return {
    list, add, appName,
    update: (id, values) => write('update', id, values),
    remove: id => write('delete', id)
  };
})();
