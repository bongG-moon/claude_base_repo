function parseBackup(text, target, fields, attachments) {
  // Compare keys by name, but keep field and option ordering significant.
  function same(a, b) {
    if (a === b) return true;
    return a && b && typeof a === 'object' && typeof b === 'object' &&
      Array.isArray(a) === Array.isArray(b) && Object.keys(a).length === Object.keys(b).length &&
      Object.keys(a).every(k => Object.hasOwn(b,k) && same(a[k], b[k]));
  }
  let data;
  try { data = JSON.parse(text.replace(/^\uFEFF/, '')); }
  catch { throw Error('JSON 파일을 읽을 수 없습니다. 원본 백업을 확인하세요.'); }
  if (data?.name !== target || !same(fields, data.fields) || !Array.isArray(data.records))
    throw Error('앱 이름과 입력 양식이 모두 같은 JSON 백업만 복원할 수 있습니다.');
  if (!data.records.length) throw Error('백업에 복원할 기록이 없습니다.');
  const keys = new Set(fields.map(f => f.id));
  if (attachments) keys.add('attachments');
  function valid(f, row) {
    const present = Object.hasOwn(row, f.id), v = row[f.id];
    if (f.showIf && row[f.showIf.field] !== f.showIf.equals) return !present;
    if (!present) return false;
    if (f.type === 'checkbox') return typeof v === 'boolean' && (!f.required || v);
    if (f.type === 'multiselect') return Array.isArray(v) && (!f.required || v.length > 0)
      && v.length <= f.options.length && new Set(v).size === v.length && v.every(x => f.options.includes(x));
    if (v === '') return !f.required;
    if (f.type === 'number') return Number.isFinite(v);
    if (typeof v !== 'string' || (f.required && !v.trim())) return false;
    if (f.type === 'select') return f.options.includes(v);
    if (f.type === 'date') return /^\d{4}-\d\d-\d\d$/.test(v) && !v.startsWith('0000') &&
      Number.isFinite(Date.parse(v)) && new Date(v).toISOString().slice(0,10) === v;
    return f.type === 'text' || f.type === 'textarea';
  }
  data.records.forEach((row,i) => {
    if (!row || typeof row !== 'object' || Array.isArray(row) || Object.keys(row).some(k => !keys.has(k)))
      throw Error((i+1) + '번째 기록에 잘못된 항목이 있습니다. 저장하지 않았습니다.');
    const bad = fields.find(f => !valid(f,row));
    if (attachments && !attachments.validate(row)) throw Error((i+1) + '번째 첨부의 이름, 원본, 크기 또는 S3 경로를 확인하세요.');
    if (bad) throw Error((i+1) + '번째 기록의 ‘' + bad.label + '’ 값을 확인하세요. 저장하지 않았습니다.');
  });
  attachments?.checkTotal(data.records);
  return data.records;
}

function csvData(fields, rows) {
  function cell(v) {
    const text = Array.isArray(v) ? v.join(', ') : v === true ? '예' : v === false ? '아니요' : String(v ?? '');
    const guard = (typeof v === 'string' || Array.isArray(v)) && /^[\s\uFEFF]*[=+\-@＝＋－＠]/.test(text);
    return '"' + (guard ? "'" : '') + text.replaceAll('"', '""') + '"';
  }
  const lines = [fields.map(f => f.label), ...rows.map(row => fields.map(f => row.values[f.id]))];
  return '\uFEFF' + lines.map(line => line.map(cell).join(',')).join('\r\n');
}

// All views use the same import protocol. Never trust the visible page or cached count for backups or writes.
function connectRecordTools({$, ready, lock, active, filteredRows, refreshRows, invalidate, note, attachments}) {
  const {name, fields, storage} = CONFIG;
  const shared = storage === 'quick-db';
  const app = () => shared ? store.appName() : name;
  function download(text, file, type) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], {type}));
    link.download = file;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  async function manage(action) {
    if (!ready()) return;
    const current = active();
    if (!current()) return;
    $('tools').open = false;
    lock(true);
    note('');
    let checking = true, saving = false, done = 0, total = 0;
    try {
      const target = app();
      checking = false;
      const valid = () => {
        if (!current()) return false;
        checking = true;
        if (app() !== target) throw Error('앱 이름이 바뀌었습니다. 새로고침하세요.');
        checking = false;
        return true;
      };
      const read = async () => {
        checking = true;
        const rows = await store.list(current);
        checking = false;
        return rows;
      };
      if (action === 'csv') {
        checking = true;
        if (store.checkOwner) await store.checkOwner();
        if (!valid()) return;
        const rows = await filteredRows();
        if (valid() && rows.length) download(csvData(fields,rows), target + '.csv', 'text/csv;charset=utf-8');
        return;
      }
      if (action === 'backup') {
        const rows = await read();
        if (!valid()) return;
        const stamp = new Date().toISOString().replace(/[-:.]/g,'').replace('T','_');
        download(JSON.stringify({name:target, fields, records:rows.map(r => r.values)}),
          target + '_' + stamp + '.json', 'application/json');
        note('전체 ' + rows.length + '건의 백업을 내려받습니다. 자동 보관되지 않습니다.');
        return;
      }
      const records = parseBackup(await action.text(), target, fields, attachments);
      total = records.length;
      if (!valid() || !confirm(target + '에 ' + total + '건을 복원할까요?\n다른 입력을 중지하세요. 빈 저장소에 새 ID로 순서대로 저장하며, 중단되면 일부만 남을 수 있습니다.')) return;
      if (!valid()) return;
      note('저장소가 비어 있는지 확인합니다.');
      const before = await read();
      if (!valid()) return;
      if (before.length) {
        refreshRows(before);
        throw Error('비어 있는 저장소에서만 복원할 수 있습니다. 기존 기록을 그대로 두었습니다.');
      }
      saving = true;
      for (const values of records) {
        if (!valid()) return;
        if (done % 25 === 0) note('복원 중입니다. ' + done + ' / ' + total + '건 저장 확인', false, true);
        await store.add(values);
        done++;
      }
      const after = await read();
      if (!valid()) return;
      refreshRows(after);
      if (after.length !== total) throw Error('저장소 건수가 백업과 다릅니다.');
      note(total + '건을 복원했습니다.');
    } catch (e) {
      if (!current()) return;
      if (saving || checking) invalidate();
      note(saving ? total + '건 중 ' + done + '건 저장 확인. ' +
        '추가 반영이 있을 수 있습니다. 다시 복원하지 말고 새로고침 후 실제 기록을 확인하세요. ' + e.message : e.message, true);
    } finally {
      lock(false);
    }
  }
  $('csv').onclick = () => manage('csv');
  $('backup').onclick = () => manage('backup');
  $('restore').onclick = () => {
    if (!ready()) return;
    $('tools').open = false;
    const current = active();
    $('file').onchange = e => {
      const file = e.target.files[0];
      e.target.value = '';
      if (file && current()) manage(file);
    };
    $('file').click();
  };
}
