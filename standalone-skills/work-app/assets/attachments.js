// Only included in shared, non-survey apps that explicitly support attachments.
function installAttachments({$, node, store, note, CONFIG, getEditId, getRows, getValues}) {
  const MAX_FILE = 1_000_000, RAW_LIMIT = 10_000_000, BUDGET = 9_500_000;
  const extensions = ['.xls','.xlsx','.ppt','.pptx','.pdf','.jpg','.jpeg','.png'];
  const s3 = CONFIG.s3, prefix = s3 && s3.prefix.replace(/\/+$/, '') + '/';
  const utf8 = new TextEncoder();
  const bytes = obj => utf8.encode(JSON.stringify(obj)).length;
  const format = n => n.toLocaleString('ko-KR') + ' B';
  const isDb = file => ['db','quick-db',undefined].includes(file.storage);
  const rawLength = values => (values.attachments || []).reduce((n,f) => n + (isDb(f) ? f.size : 0), 0);
  const encodedLength = size => 4 * Math.ceil(size / 3);
  const acceptableName = name => typeof name === 'string' && name.length <= 255 &&
    !/[\x00-\x1f\x7f/\\:\u202a-\u202e\u2066-\u2069]/.test(name) &&
    extensions.some(ext => name.toLowerCase().endsWith(ext));
  // Older DB records can contain a raw payload or a FileReader data URL.
  function payload(file) {
    const data = file.base64 ?? file.data ?? file.dataUrl ?? file.dataURL;
    return typeof data === 'string' ? data.replace(/^data:[\w.+/-]*;base64,/i, '') : null;
  }
  // Preserve references if S3 is later disconnected. Never request a URL for an old or foreign prefix.
  const inScope = file => isDb(file) || (!!prefix && file.key.startsWith(prefix) &&
    /^[A-Za-z0-9._-]+$/.test(file.key.slice(prefix.length)));
  function validFile(file) {
    if (!file || !acceptableName(file.name) || !Number.isSafeInteger(file.size) ||
        file.size < 1 || file.size > MAX_FILE) return false;
    if (file.storage === 's3') {
      return Object.keys(file).every(k => ['storage','name','size','key'].includes(k)) &&
        typeof file.key === 'string' && file.key.length <= 1024 && !/[\\?#%:\x00-\x1f]/.test(file.key) &&
        file.key.split('/').every(part => part && part !== '.' && part !== '..');
    }
    if (!isDb(file) || Object.keys(file).some(k => !['storage','name','size','base64','type','mime','data','dataUrl','dataURL'].includes(k))
        || ['base64','data','dataUrl','dataURL'].filter(k => Object.hasOwn(file,k)).length !== 1
        || [file.type,file.mime].some(t => t !== undefined && (typeof t !== 'string' || !/^[\w.+/-]*$/.test(t)))) return false;
    const text = payload(file), pad = (3 - file.size % 3) % 3;
    return text !== null && text.length === encodedLength(file.size) && text.endsWith('='.repeat(pad)) &&
      !/[^A-Za-z0-9+/]/.test(text.slice(0,text.length - pad));
  }
  function validStored(values) {
    return !!values && (!Object.hasOwn(values,'attachments') ||
      (Array.isArray(values.attachments) && values.attachments.every(validFile)));
  }
  store.validateAttachments = validStored;
  function validate(values) {
    return validStored(values) && (!values.attachments || values.attachments.every(inScope));
  }
  function editableError(message) {
    return Object.assign(new Error(message), {keepEditing:true});
  }
  function guard({raw, used}) {
    if (raw >= RAW_LIMIT || used > BUDGET) throw editableError(
      '예상 DB 용량이 안전 한도(9,500,000 B)를 넘거나 첨부 원본이 10 MB 이상입니다. 첨부를 줄이고 다시 확인하세요.');
  }
  function tally(records) {
    let raw = 0, used = 0;
    for (const values of records) {
      if (!validStored(values)) throw editableError('첨부의 저장 위치, 원본 크기와 형식을 확인하세요.');
      raw += rawLength(values);
      used += bytes({values}) + 256;
    }
    return {raw, used};
  }
  function checkTotal(records) {
    guard(tally(records));
    if (records.some(v => v.attachments && !v.attachments.every(inScope)))
      throw editableError('복원할 S3 첨부의 원래 저장 경로와 설정을 확인하세요.');
  }

  const box = node('fieldset', undefined, 'attachment-box');
  const target = node('select'), picker = node('input'), usage = node('p'), list = node('ul'), error = node('p');
  target.id = 'attachmentTarget';
  target.setAttribute('aria-label','새 첨부 저장 위치');
  target.add(new Option('QUICK DB','db'));
  const remote = new Option(s3 ? 'S3' : 'S3 미설정','s3');
  remote.disabled = !s3;
  target.add(remote);
  picker.id = 'attachmentFiles';
  picker.type = 'file';
  picker.multiple = true;
  picker.accept = extensions.join(',');
  picker.setAttribute('aria-label','첨부할 파일 선택');
  picker.setAttribute('aria-describedby','attachmentHint attachmentUsage attachmentError');
  usage.id = 'attachmentUsage';
  error.id = 'attachmentError';
  error.setAttribute('role','alert');
  list.id = 'attachmentList';
  const help = node('p','Excel, PPT, PDF, JPG, PNG 파일당 1 MB까지 가능합니다. 확장자만 확인하므로 민감한 파일이나 출처가 불분명한 파일은 올리지 마세요.');
  help.id = 'attachmentHint';
  const pick = node('div', undefined, 'attachment-pick');
  pick.append(target,picker);
  box.append(node('legend','파일 첨부'),pick,help,usage,error,list);
  if (s3) box.append(node('p','저장 위치는 다음 파일부터 적용됩니다. S3 원본은 JSON에 포함되지 않고 기록을 삭제해도 남습니다.'));
  $('inputs').append(box);

  let items = [], changed = false, cachedRows, cachedId, baseline;
  function otherRows(rows) {
    const id = getEditId();
    if (rows !== cachedRows || id !== cachedId) {
      baseline = tally(rows.filter(r => r.id !== id).map(r => r.values));
      cachedRows = rows;
      cachedId = id;
    }
    return baseline;
  }
  // Count only metadata and encoded lengths for queued files. No Base64 allocation on selection or typing.
  function estimate(proposal) {
    const {raw,used} = otherRows(getRows());
    const proposed = {...getValues(), attachments:[]};
    return {
      raw:raw + rawLength({attachments:proposal.map(i => i.meta)}),
      used:used + bytes({values:proposed}) + 256 + Math.max(0,proposal.length - 1) +
        proposal.reduce((n,i) => n + i.bytes, 0)
    };
  }
  function meter() {
    try {
      const total = estimate(items);
      usage.textContent = 'DB 예상 ' + format(total.used) + ' / 안전 한도 ' + format(BUDGET) +
        ' (여유 ' + format(Math.max(0,BUDGET-total.used)) + ')';
      guard(total);
      usage.classList.remove('over');
    } catch (e) {
      usage.classList.add('over');
      usage.textContent = e.message;
    }
  }
  $('inputs').addEventListener('input', meter);
  function queued(file) {
    if (!acceptableName(file.name) || file.size < 1 || file.size > MAX_FILE)
      throw editableError('지원하는 확장자와 크기를 확인하세요. 파일당 최대 1 MB(1,000,000 B)입니다.');
    const meta = {storage:target.value, name:file.name, size:file.size};
    if (meta.storage === 's3' && s3) {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2,'0')).join('');
      meta.key = prefix + id + file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
    } else if (meta.storage === 'db') meta.base64 = '';
    else throw editableError('S3 설정이 필요합니다.');
    return {file, meta, bytes:bytes(meta) + (isDb(meta) ? encodedLength(meta.size) : 0)};
  }
  picker.onchange = () => {
    const selected = Array.from(picker.files);
    picker.value = '';
    if (!selected.length || box.disabled) return;
    try {
      const proposal = items.concat(selected.map(queued));
      guard(estimate(proposal));
      items = proposal;
      changed = true;
      update();
    } catch (e) {
      error.textContent = e.keepEditing ? e.message : '선택한 파일을 확인하지 못했습니다.';
    }
  };

  // Never return a signed URL to the UI, record, or log. The browser may only access the approved origin.
  async function transfer(meta, file) {
    const method = file ? 'PUT' : 'GET';
    try {
      if (!s3 || !validFile(meta) || meta.storage !== 's3' || !inScope(meta)) throw Error();
      const result = await quick.s3[file ? 'putUrl' : 'getUrl'](meta.key, {config:s3.config});
      if ((result?.method && result.method !== method) || (result?.key && result.key !== meta.key)) throw Error();
      const url = new URL(typeof result === 'string' ? result : result.url);
      if (url.origin !== s3.origin || url.protocol !== 'https:' || url.username || url.password || url.hash) throw Error();
      const reply = await fetch(url.href, {method,body:file?.slice(),credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',cache:'no-store'});
      if (!reply.ok) throw Error();
      if (file) return;
      const reader = reply.body.getReader();
      const chunks = [];
      let size = 0;
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        size += chunk.value.byteLength;
        if (size > meta.size) { await reader.cancel(); throw Error(); }
        chunks.push(chunk.value);
      }
      if (size !== meta.size) throw Error();
      return new Blob(chunks, {type:'application/octet-stream'});
    } catch {
      throw editableError(file
        ? 'S3 저장 여부를 확인할 수 없습니다. 원본이 남을 수 있습니다. 저장소를 확인한 뒤 해당 첨부를 제거하고 다시 선택하세요.'
        : 'S3 다운로드에 실패했습니다. 설정, 권한, 파일 크기와 연결을 확인하세요.');
    }
  }
  function downloadButton(meta) {
    if (!inScope(meta)) return node('small',meta.name + ' (기존 S3 설정 필요)');
    const button = node('button',meta.name,'file-download');
    button.type = 'button';
    button.title = (isDb(meta) ? 'QUICK DB' : 'S3') + '에서 내려받기 (' + format(meta.size) + ')';
    button.onclick = async () => {
      button.disabled = true;
      try {
        if (!validFile(meta)) throw Error();
        const blob = isDb(meta)
          ? new Blob([Uint8Array.from(atob(payload(meta)),c=>c.charCodeAt(0))], {type:'application/octet-stream'})
          : await transfer(meta);
        const a = node('a');
        a.href = URL.createObjectURL(blob);
        a.download = meta.name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href),30000);
      } catch (e) {
        note(e.keepEditing ? e.message : '첨부 형식이나 저장소 설정을 확인하세요.',true);
      } finally {
        button.disabled = false;
      }
    };
    return button;
  }
  function render(container, values) {
    if (!validStored(values)) { container.append(node('small','첨부 확인 필요')); return; }
    if (!values.attachments?.length) return;
    const links = node('div',undefined,'attachment-links');
    for (const file of values.attachments) links.append(downloadButton(file));
    container.append(links);
  }
  function update() {
    error.textContent = '';
    list.replaceChildren();
    for (const item of items) {
      const row = node('li'), meta = item.meta;
      const remove = node('button','제거','file-remove');
      remove.type = 'button';
      remove.setAttribute('aria-label',meta.name + ' 첨부 제거');
      remove.onclick = () => {
        items.splice(items.indexOf(item),1);
        changed = true;
        update();
      };
      row.append(item.file ? node('span',meta.name) : downloadButton(meta),
        node('small',(isDb(meta) ? 'DB ' : 'S3 ') + format(meta.size)),remove);
      list.append(row);
    }
    meter();
  }
  async function encode(file) {
    const data = new Uint8Array(await file.arrayBuffer());
    if (data.length !== file.size) throw Error();
    let binary = '';
    for (let i=0; i<data.length; i+=32768) binary += String.fromCharCode(...data.subarray(i,i+32768));
    return btoa(binary);
  }
  async function prepare(values) {
    if (items.some(i=>i.uncertain)) throw editableError('저장 여부를 확인한 후 실패한 S3 첨부를 제거하고 다시 선택하세요.');
    guard(estimate(items));
    for (const item of items) {
      if (!item.file || !isDb(item.meta)) continue;
      try { item.meta.base64 = await encode(item.file); }
      catch { throw editableError('첨부 원본을 읽을 수 없습니다. 파일을 다시 선택하세요.'); }
      item.file = null;
    }
    for (const item of items) {
      if (!item.file) continue;
      item.uncertain = true;
      await transfer(item.meta, item.file);
      item.uncertain = false;
      item.file = null;
    }
    const result = {...values, attachments:items.map(i=>i.meta)};
    const fresh = await store.list();
    const id = getEditId();
    if (id !== null && !fresh.some(r=>r.id === id)) throw Error('수정 대상을 찾을 수 없습니다. 새로고침 후 확인하세요.');
    guard(tally([...fresh.filter(r=>r.id !== id).map(r=>r.values),result]));
    return result;
  }
  return {
    begin(row) {
      target.value = 'db';
      picker.value = '';
      changed = false;
      items = (row?.values.attachments || []).map(meta=>({meta, bytes:bytes(meta)}));
      update();
    },
    sync(busy) {
      box.disabled = busy;
      if (cachedRows !== getRows() || cachedId !== getEditId()) meter();
    },
    prepare, validate, checkTotal, render, dirty:()=>changed
  };
}
