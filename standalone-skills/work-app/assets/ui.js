(() => {
  'use strict';
  const {name, title, kind, fields, storage} = CONFIG;
  // Keep a legible foreground on pale user-specified brand colors.
  if (CONFIG.accent) {
    const light = CONFIG.accent.slice(1).match(/../g).map(x=>parseInt(x,16));
    const luminance = rgb => rgb.reduce((sum,x,i) => sum + [.2126,.7152,.0722][i] *
      (x <= 10 ? x/3294.6 : ((x/255+.055)/1.055)**2.4),0);
    while (luminance(light) > .16) light.forEach((v,i) => light[i]=Math.floor(v*.94));
    document.documentElement.style.setProperty('--accent', 'rgb('+light.join(',')+')');
  }
  const shared = storage === 'quick-db';
  const survey = kind === 'survey';
  const collecting = shared && survey;
  const [category, noun, saveLabel] = {
    tasks: ['과제 관리', '과제', '과제 등록'],
    checklist: ['체크리스트', '항목', '항목 추가'],
    survey: ['설문 조사', '응답', '응답 제출'],
    collection: ['자료 취합', '자료', '자료 등록']
  }[kind];
  const [locationName, storageNote] = {
    browser: ['브라우저 저장', '이 브라우저에만 저장됩니다. 브라우저 데이터를 지우거나 파일을 옮기기 전에 백업하세요.'],
    sqlite: ['내 PC에 저장', '이 PC의 SQLite 파일에 저장됩니다. 파일을 삭제하기 전에 백업하세요.'],
    'quick-db': ['공동 저장', '참여자가 모든 기록을 열람하고 변경할 수 있습니다. 민감한 내용은 입력하지 마세요. 앱당 10MB, 최대 28일 보관됩니다.'],
    memory: ['임시 사용', '이 창을 닫거나 새로 고치면 기록이 사라집니다. 필요한 자료는 먼저 내려받으세요.']
  }[storage];
  const detached = document.createDocumentFragment();
  const $ = id => document.getElementById(id) || detached.getElementById(id);
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }
  // Fixed markup only. All schema text and records are added as text nodes.
  const markup = document.createElement('template');
  markup.innerHTML = [
    '<header><div class="identity"><span class="logo" aria-hidden="true"></span><b id="category"></b></div>',
    '<span id="location"></span><button id="refresh" aria-label="목록 새로고침" title="목록 새로고침"></button>',
    '<details id="tools"><summary>데이터 관리</summary><div class="menu">',
    '<button id="backup">전체 JSON 백업</button><button id="restore">빈 목록에 복원</button></div></details>',
    '<input type="file" id="file" accept=".json,application/json" hidden></header>',
    '<main><div class="intro"><h1 id="title"></h1><p id="description"></p></div>',
    '<div id="notice" role="status" aria-live="polite"></div>',
    '<div class="workspace"><section class="panel editor"><h2 id="heading"></h2><p id="storage"></p>',
    '<form id="entry" autocomplete="off"><div id="inputs"></div><div class="actions"><button type="button" id="cancel" hidden>취소</button>',
    '<button type="submit" id="save" class="primary"></button></div></form></section>',
    '<section class="panel summary"><div class="row"><h2 id="overview"></h2><select id="dimension" aria-label="집계 기준"></select></div>',
    '<div class="total"><b id="total">–</b>건</div><div id="chart"></div></section>',
    '<section class="panel records"><div class="row"><h2 id="listHeading"></h2><span id="count"></span>',
    '<button id="csv" title="현재 조건에 맞는 모든 페이지를 내려받습니다.">검색 결과 CSV</button></div><div class="filters">',
    '<input type="search" id="search" placeholder="모든 항목 검색" aria-label="모든 항목 검색">',
    '<select id="filter" aria-label="집계 항목 필터"></select></div>',
    '<div class="scroll" role="region" tabindex="0" aria-labelledby="listHeading">',
    '<table><thead><tr id="headers"></tr></thead><tbody id="rows"></tbody></table></div>',
    '<div id="empty"></div><nav id="pages" aria-label="목록 페이지"><button id="prev">이전</button>',
    '<span id="page"></span><button id="next">다음</button></nav></section></div></main>'
  ].join('');
  // Never mount the results or data controls in the respondent's document.
  if (collecting) detached.append(...markup.content.querySelectorAll('#tools,#file,#refresh,.summary,.records'));
  $('app').replaceChildren(markup.content);
  const mark = {
    tasks: 'M3 4h4v11H3z M10 4h4v16h-4z M17 4h4v7h-4z',
    survey: 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2 M8 8h8 M8 14l2 2 5-5',
    checklist: 'M3 6l2 2 4-5 M12 6h9 M3 16l2 2 4-5 M12 16h9',
    collection: 'M3 4h18v16H3z M3 9h18 M3 14h18 M10 9v11'
  }[kind];
  const paths = {
    mark, plus:'M12 5v14M5 12h14', arrow:'M4 12h16m-6-6 6 6-6 6',
    board:'M3 4h18v16H3z M9 4v16m6-16v16', table:'M3 4h18v16H3zM3 10h18M3 15h18M10 10v10',
    list:'M4 6h.1M4 12h.1M4 18h.1M8 6h12M8 12h12M8 18h12',
    check:'M4 12l5 5 11-11', clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
    user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21c0-8 16-8 16 0',
    calendar:'M3 6h18v15H3zM3 10h18M7 3v5m10-5v5',
    alert:'M10 5q2-4 4 0l7 13q1 2-2 2H5q-3 0-2-2zM12 9v4m0 3v.1',
    edit:'M4 16 17 3l4 4-13 13-5 1zM14 6l4 4', trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10L18 6m-8 4v7m4-7v7',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
    filter:'M4 6h16M7 12h10m-7 6h4', download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.25',
    refresh:'M20 10a8 8 0 1 0-.8 6M20 4v6h-6', chart:'M5 20v-8m7 8V4m7 16V9',
    db:'M4 6a8 3 0 1 1 16 0 8 3 0 0 1-16 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0'
  };
  function icon(name, size = 18) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path = document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d', paths[name]);
    for (const [key,value] of Object.entries({width:size,height:size,viewBox:'0 0 24 24',fill:'none',
      stroke:'currentColor','stroke-width':1.85,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true})) {
      svg.setAttribute(key,value);
    }
    svg.append(path);
    return svg;
  }
  document.querySelector('.logo').append(icon('mark',22));
  $('refresh').append(icon('refresh',19));
  $('csv').prepend(icon('download',16));
  document.addEventListener('click', e => { if (!$('tools').contains(e.target)) $('tools').open = false; });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && $('tools').open) {
      $('tools').open = false;
      $('tools').querySelector('summary').focus();
    }
  });
  $('tools').hidden = shared;
  $('app').className = kind;
  $('category').textContent = category;
  $('location').textContent = locationName;
  $('title').textContent = title;
  $('description').textContent = CONFIG.description || '';
  $('storage').textContent = storageNote;
  if (CONFIG.previewQuick && storage === 'memory') {
    $('location').textContent = '미리보기';
    $('storage').textContent = '여기서 입력한 내용은 시험용으로만 표시됩니다. 배포한 앱에서 제출하면 QUICK DB에 저장됩니다.';
  } else if (collecting) {
    $('storage').textContent = '응답은 QUICK DB에 최대 28일간 저장됩니다. 관리자 화면은 앱 소유자를 확인하지만 DB 접근 권한까지 제한하지는 않습니다. 민감한 내용은 입력하지 마세요.';
  } else if (survey) {
    const place = {
      browser: '이 브라우저에만 저장됩니다.',
      sqlite: '이 PC의 SQLite 파일에만 저장됩니다.',
      memory: '창을 닫거나 새로고침하면 응답이 사라집니다.'
    }[storage];
    $('storage').title = storageNote;
    $('storage').textContent = place + ' 관리자에게 자동 전송되지 않습니다.';
  }
  $('storage').prepend(icon(storage === 'memory' ? 'clock' : 'info',17));
  $('location').prepend(icon(storage === 'memory' ? 'clock' : 'db',15));
  $('app').dataset.store = storage;
  $('search').closest('.filters').prepend(icon('search'));
  $('overview').textContent = '전체 ' + noun + ' 현황';
  $('listHeading').textContent = noun + ' 목록';
  const controls = new Map();
  const choices = new Map();
  const fieldBox = f => controls.get(f.id).closest('.field');
  const focusField = f => (fieldBox(f).querySelector('[aria-pressed=true]') ||
    fieldBox(f).querySelector('.choices button, .multi-options input') || controls.get(f.id)).focus();
  function actionButton(id, text, onClick) {
    const button = node('button', text);
    button.type = 'button';
    if (id) button.id = id;
    button.onclick = onClick;
    return button;
  }
  let rows = [], filtered = [], editId = null, page = 0, sortKey = null, direction = 1;
  let busy = false, loaded = false, dirty = false;
  let ownerView = false, checkingOwner = false, ownerRequest = 0, submitted = false;
  const pageSize = 15;
  const dimensions = fields.filter(f => ['checkbox', 'select', 'multiselect'].includes(f.type));
  const dim = () => dimensions.find(f => f.id === $('dimension').value);
  const format = v => Array.isArray(v) ? v.join(', ') : v === true ? '예' : v === false ? '아니요' : String(v ?? '');
  const categoryKeys = v => Array.isArray(v) && v.length ? v : [format(v)];
  function readValue(f) {
    const input = controls.get(f.id);
    if (f.type === 'multiselect') return Array.from(input.querySelectorAll('input:checked'), item => item.value);
    if (f.type === 'checkbox') return input.checked;
    if (f.type === 'select') return input.value;
    const value = input.value.trim();
    return f.type === 'number' && value !== '' ? Number(value) : value;
  }
  const unanswered = value => Array.isArray(value) ? !value.length : value === '' || value === false;
  const currentValues = () => Object.fromEntries(fields.filter(f => !controls.get(f.id).disabled).map(f => [f.id, readValue(f)]));
  function branch() {
    for (const f of fields) {
      const input = controls.get(f.id);
      const rule = f.showIf;
      if (rule) {
        const other = controls.get(rule.field);
        const value = other.type === 'checkbox' ? other.checked : other.value;
        const hide = other.disabled || String(value) !== String(rule.equals);
        fieldBox(f).hidden = input.disabled = hide;
      }
      const group = choices.get(f.id);
      if (group) for (const button of group.children) button.setAttribute('aria-pressed', String(input.value === button.dataset.value));
    }
    layout.change?.();
  }
  for (const f of fields) {
    const box = node('div', undefined, 'field'), label = node('label'), caption = node('span', f.label);
    box.dataset.field = f.id;
    box.dataset.type = f.type;
    if (f.required) caption.append(node('em', '필수'));
    let input;
    if (f.type === 'multiselect') {
      input = node('fieldset');
      const legend = node('legend'), group = node('div', undefined, 'multi-options');
      legend.append(caption, node('small', '복수 선택 가능'));
      for (const option of f.options) {
        const item = node('label'), check = node('input');
        check.type = 'checkbox';
        check.name = f.id;
        check.value = option;
        item.append(check, document.createTextNode(option));
        group.append(item);
      }
      input.append(legend, group);
      box.append(input);
    } else {
      input = node(['select', 'textarea'].includes(f.type) ? f.type : 'input');
      input.name = f.id;
      input.required = !!f.required;
      if (input.tagName === 'INPUT') input.type = f.type;
      if (f.type === 'select') {
        input.add(new Option('선택하세요', ''));
        for (const option of f.options) input.add(new Option(option, option));
      }
      if (f.type === 'number') input.step = 'any';
      if (f.type === 'checkbox') {
        label.className = 'check';
        label.append(input, caption);
      } else label.append(caption, input);
      box.append(label);
    }
    const longOptions = survey && f.type === 'select' && f.options.some(option => option.length > 12);
    if ((survey || kind === 'checklist') && f.type === 'select' && (f.options.length <= 7 || longOptions)) {
      // Keep a single source of truth for saving, branching and editing.
      const group = node('div', undefined, 'choices');
      if (longOptions) group.classList.add('long-options');
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', f.label + (f.required ? ' 필수' : ''));
      for (const option of f.options) {
        const button = actionButton('', option, () => {
          input.value = !f.required && input.value === option ? '' : option;
          input.dispatchEvent(new Event('input', {bubbles:true}));
        });
        button.dataset.value = option;
        group.append(button);
      }
      input.hidden = true;
      input.required = false;
      choices.set(f.id, group);
      box.append(group);
    }
    input.addEventListener('input', () => {
      dirty = true;
      if (!busy && !$('notice').classList.contains('error')) note('');
      if (box.classList.contains('invalid') && !unanswered(readValue(f))) note('');
      input.setCustomValidity('');
      box.classList.remove('invalid');
      branch();
    });
    controls.set(f.id, input);
    $('inputs').append(box);
    const th = node('th'), button = node('button', f.label);
    th.scope = 'col';
    button.onclick = () => {
      direction = sortKey === f.id ? -direction : 1;
      sortKey = f.id;
      $('headers').querySelectorAll('th').forEach(h => h.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', direction < 0 ? 'descending' : 'ascending');
      renderTable();
    };
    th.append(button);
    $('headers').append(th);
  }
  if (!collecting) $('headers').append(node('th', '관리'));
  dimensions.forEach(f => $('dimension').add(new Option(f.label, f.id)));
  if (dimensions.some(f => f.id === 'status')) $('dimension').value = 'status';
  $('dimension').hidden = dimensions.length < 2;
  $('filter').hidden = !dimensions.length;

  // @layout
  const layout = installLayout();

  function begin(row) {
    editId = row ? row.id : null;
    if (!busy) note('');
    HTMLFormElement.prototype.reset.call($('entry'));
    dirty = false;
    for (const f of fields) {
      const input = controls.get(f.id), value = row?.values[f.id];
      fieldBox(f).classList.remove('invalid');
      input.setCustomValidity('');
      if (f.type === 'multiselect') {
        const selected = new Set(Array.isArray(value) ? value : []);
        for (const item of input.elements) item.checked = selected.has(item.value);
      } else if (f.type === 'checkbox') input.checked = value === true;
      else input.value = value ?? '';
    }
    $('cancel').hidden = !row;
    $('heading').textContent = noun + (row ? ' 수정' : ' 입력');
    $('save').textContent = row ? '수정 저장' : saveLabel;
    branch();
    layout.begin?.(row);
    if (row) focusField(fields[0]);
  }
  function editRecord(row) {
    if (!busy && loaded && (!dirty || confirm('작성 중인 내용을 지우고 선택한 기록을 수정할까요?'))) begin(row);
  }
  function removeRecord(row) {
    if (!busy && loaded && confirm('이 ' + noun + ' 한 건을 삭제할까요? 삭제 후 되돌릴 수 없습니다.')) {
      run(() => store.remove(row.id), '삭제했습니다.', editId === row.id);
    }
  }
  let noticeTimer;
  function note(message, error = false) {
    clearTimeout(noticeTimer);
    $('notice').textContent = message;
    $('notice').classList.toggle('error', error);
    if (error) $('notice').scrollIntoView({block:'nearest'});
    else if (message && loaded) noticeTimer = setTimeout(() => note(''), 2600);
  }
  function syncButtons() {
    $('refresh').disabled = $('cancel').disabled = busy;
    for (const key of ['save', 'backup', 'restore', 'csv']) $(key).disabled = busy || !loaded;
    if (!filtered.length || (collecting && !ownerView)) $('csv').disabled = true;
    if (collecting) {
      $('save').disabled = busy || submitted || ownerView;
      $('showResults').disabled = busy;
      $('showForm').disabled = busy && !checkingOwner;
    }
    $('rows').querySelectorAll('button').forEach(b => b.disabled = busy || !loaded);
    $('inputs').inert = busy;
    layout.sync?.();
  }
  function closeResults() {
    ownerRequest++;
    if (checkingOwner) checkingOwner = busy = false;
    ownerView = false;
    rows = [];
    filtered = [];
    $('rows').replaceChildren();
    $('chart').replaceChildren();
    $('filter').replaceChildren();
    $('search').value = '';
    for (const id of ['total','count','page','empty']) $(id).textContent = '';
    layout.show(false);
    note('');
    syncButtons();
  }
  async function loadResults() {
    if (busy) return;
    closeResults();
    const id = ownerRequest;
    const current = () => id === ownerRequest;
    checkingOwner = busy = true;
    syncButtons();
    note('앱 소유자 확인 후 응답을 불러옵니다.');
    try {
      const records = await store.list(current);
      if (!current()) return;
      rows = records;
      ownerView = true;
      renderChart();
      renderTable();
      layout.show(true);
      note('');
    } catch (error) {
      if (!current()) return;
      closeResults();
      note(error.message, true);
    } finally {
      if (current()) {
        checkingOwner = busy = false;
        syncButtons();
      }
    }
  }
  // A completed write must not be retried if only the subsequent read failed.
  async function run(action, message, clear = true) {
    if (busy) return;
    busy = true;
    syncButtons();
    note(action ? '저장 중입니다.' : '목록을 불러오는 중입니다.');
    let committed = false;
    try {
      if (action) {
        await action();
        committed = true;
        if (clear) begin();
        if (collecting) {
          submitted = true;
          layout.confirmSubmission();
          note(message);
          return;
        }
      }
      loaded = false;
      rows = await store.list();
      if (!shared) rows.reverse();
      loaded = true;
      renderChart();
      renderTable();
      note(message || '');
    } catch (e) {
      if (shared && !collecting) loaded = false;
      note((committed ? '저장은 완료됐습니다. 목록을 새로고침하세요. ' : '') + e.message, true);
    } finally {
      busy = false;
      syncButtons();
    }
  }
  $('refresh').onclick = collecting ? loadResults : () => run();
  $('cancel').onclick = () => begin();
  $('entry').onsubmit = event => {
    event.preventDefault();
    if (!loaded || busy || submitted || ownerView) return;
    const values = currentValues();
    for (const f of fields) {
      if (f.required && unanswered(values[f.id])) {
        const control = controls.get(f.id);
        if (choices.has(f.id) || f.type === 'multiselect') {
          fieldBox(f).classList.add('invalid');
          note(f.label + (f.type === 'multiselect' ? ' 항목에서 하나 이상 선택해 주세요.' : ' 항목을 선택해 주세요.'), true);
          focusField(f);
          return;
        }
        control.setCustomValidity('내용을 입력해 주세요.');
        control.reportValidity();
        return;
      }
    }
    run(() => editId === null ? store.add(values) : store.update(editId, values),
      editId === null && survey ? '응답을 제출했습니다.' : '저장했습니다.');
  };

  function renderChart() {
    $('total').textContent = rows.length.toLocaleString('ko-KR');
    const chart = $('chart'), f = dim();
    chart.replaceChildren();
    if (!f) return;
    const old = $('filter').value;
    $('filter').replaceChildren(new Option(f.label + ' 전체', ''));
    const categories = f.type === 'checkbox' ? ['예', '아니요'] : [...f.options];
    const counts = new Map(categories.map(v => [v, 0]));
    if (f.type === 'multiselect') {
      chart.append(node('small', '전체 응답 중 각 보기를 선택한 비율입니다. 복수 선택으로 합계가 100%를 넘을 수 있습니다.'));
    }
    for (const row of rows) for (const key of categoryKeys(row.values[f.id])) {
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    let i = 0;
    for (const [key, count] of counts) {
      const label = key || '미입력', percent = rows.length ? Math.round(count * 100 / rows.length) : 0;
      const option = new Option(label, String(i));
      option.dataset.key = key;
      $('filter').add(option);
      const part = node('div', undefined, 'stat');
      const bar = node('progress');
      bar.max = rows.length || 1;
      bar.value = count;
      bar.setAttribute('aria-label', label);
      part.title = f.label + ' / ' + label + ' ' + count + '건 (' + percent + '%)';
      part.append(node('span', label), node('strong', count + '건'), bar, node('small', percent + '%'));
      chart.append(part);
      i++;
    }
    $('filter').value = [...$('filter').options].some(o => o.value === old) ? old : '';
    $('filter').onchange = () => renderTable();
    if (dimensions.length === 1) $('overview').textContent = f.label + '별 현황';
  }
  function renderTable(target = 0) {
    if (collecting && !ownerView) return;
    const query = $('search').value.trim().toLocaleLowerCase();
    const select = $('filter'), f = dim();
    const selected = select.selectedOptions[0]?.dataset.key;
    filtered = rows.filter(row => (!f || selected === undefined || categoryKeys(row.values[f.id]).includes(selected))
      && (!query || fields.some(field => format(row.values[field.id]).toLocaleLowerCase().includes(query))));
    if (sortKey) filtered.sort((a, b) => {
      const x = a.values[sortKey], y = b.values[sortKey];
      return direction * (typeof x === 'number' && typeof y === 'number' ? x - y :
        format(x).localeCompare(format(y), 'ko', {numeric: true}));
    });
    const total = Math.ceil(filtered.length / pageSize);
    page = Math.min(Math.max(0, total - 1), Math.max(0, target));
    $('pages').hidden = total <= 1;
    $('prev').disabled = page === 0;
    $('next').disabled = page + 1 >= total;
    $('page').textContent = (page + 1) + ' / ' + total;
    $('count').textContent = filtered.length + '건';
    $('csv').disabled = !filtered.length || busy || !loaded;
    $('rows').replaceChildren();
    for (const row of filtered.slice(page * pageSize, (page + 1) * pageSize)) {
      const tr = node('tr');
      for (const f of fields) {
        const value = format(row.values[f.id]);
        const cell = node('td', value || '–');
        if (value && ['checkbox', 'select'].includes(f.type)) cell.replaceChildren(node('span', value, 'chip'));
        if (value && f.type === 'multiselect') cell.replaceChildren(...categoryKeys(row.values[f.id]).map(key => node('span', key, 'chip')));
        tr.append(cell);
      }
      if (!collecting) {
        const actions = node('td');
        const edit = node('button', '수정'), remove = node('button', '삭제');
        edit.dataset.action = 'edit';
        remove.dataset.action = 'remove';
        edit.onclick = () => editRecord(row);
        remove.onclick = () => removeRecord(row);
        actions.append(edit, remove);
        tr.append(actions);
      }
      $('rows').append(tr);
    }
    $('empty').textContent = filtered.length ? '' : rows.length ? '일치하는 항목이 없습니다. 검색어나 조건을 바꿔보세요.' :
      collecting ? '아직 제출된 응답이 없습니다.' : '아직 기록이 없습니다. ' + saveLabel + ' 후 이곳에서 확인하세요.';
    layout.render?.();
    syncButtons();
  }
  $('dimension').onchange = () => { $('filter').value = ''; renderChart(); renderTable(); };
  $('search').oninput = () => renderTable();
  $('prev').onclick = () => renderTable(page - 1);
  $('next').onclick = () => renderTable(page + 1);

  function download(text, ext, type) {
    const link = node('a');
    link.href = URL.createObjectURL(new Blob([text], {type}));
    link.download = name + '.' + ext;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    $('tools').open = false;
  }
  function csvCell(value) {
    const text = format(value);
    const guard = (typeof value === 'string' || Array.isArray(value)) && /^[\s\uFEFF]*[=+\-@＝＋－＠]/.test(text);
    return '"' + (guard ? "'" : '') + text.replaceAll('"', '""') + '"';
  }
  $('csv').onclick = () => {
    if (busy || !filtered.length || (collecting && !ownerView)) return;
    const lines = [fields.map(f => f.label), ...filtered.map(row => fields.map(f => row.values[f.id]))];
    download('\ufeff' + lines.map(line => line.map(csvCell).join(',')).join('\r\n'), 'csv', 'text/csv;charset=utf-8');
  };
  if (!shared) {
    $('backup').onclick = () => download(JSON.stringify({name, fields, records: rows.map(row => row.values).reverse()}), 'json', 'application/json');
    $('restore').onclick = () => {
      $('tools').open = false;
      if (rows.length) return note('데이터가 없는 같은 양식에서만 복원할 수 있습니다.', true);
      $('file').click();
    };
    $('file').onchange = async event => {
      const file = event.target.files[0];
      event.target.value = '';
      if (!file || busy || !loaded) return;
      let data;
      try {
        data = JSON.parse(await file.text());
        if (data.name !== name || JSON.stringify(data.fields) !== JSON.stringify(fields)
          || !Array.isArray(data.records) || !data.records.every(validRecord)) throw Error();
      } catch {
        return note('이 앱에서 저장한 같은 양식의 JSON 백업인지 확인하세요.', true);
      }
      if (!data.records.length || busy || !loaded || !confirm(data.records.length + '건을 이 기기에 복원할까요?')) return;
      await run(async () => {
        if ((await store.list()).length) throw Error('빈 목록에서만 복원할 수 있습니다.');
        let done = 0;
        try {
          for (const values of data.records) { await store.add(values); done++; }
        } catch {
          loaded = false;
          throw Error(done + '건 저장 후 복원이 중단되었습니다. 새로고침한 뒤 목록을 확인하세요.');
        }
      }, '복원했습니다.', false);
    };
  }
  function validRecord(record) {
    return record && typeof record === 'object' && !Array.isArray(record) &&
      Object.keys(record).every(k => controls.has(k)) && fields.every(f => {
        const value = record[f.id];
        const visible = !f.showIf || record[f.showIf.field] === f.showIf.equals;
        if (!visible) return !Object.hasOwn(record, f.id);
        if (!Object.hasOwn(record, f.id)) return false;
        if (f.type === 'checkbox') return typeof value === 'boolean' && (!f.required || value);
        if (f.type === 'multiselect') return Array.isArray(value) && (!f.required || value.length > 0)
          && value.length <= f.options.length && new Set(value).size === value.length && value.every(v => f.options.includes(v));
        if (value === '') return !f.required;
        if (f.type === 'number') return Number.isFinite(value);
        if (f.type === 'select') return f.options.includes(value);
        return typeof value === 'string';
      });
  }
  begin();
  if (collecting) {
    loaded = true;
    syncButtons();
    window.addEventListener('pagehide', closeResults);
  } else run();
})();
