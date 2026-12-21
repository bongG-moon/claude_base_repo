function installLayout() {
  const get = s => document.querySelector(s);
  const intro = get('.intro');
  const verdict = dimensions.find(f => /^(result|inspection|verdict|판정|점검결과|결과|이상여부|상태)$/i.test(f.id)
    || /^(점검결과|판정|결과|이상여부|확인완료)$/.test(f.label.replace(/\s/g,''))) || dimensions[0];
  if (verdict) {
    $('dimension').value = verdict.id;
    fieldBox(verdict).classList.add('verdict');
  }
  const tone = value => /^(이상|이상 있음|불량|미흡|불합격|부적합|NG|fail)$/i.test(value) ? 'warn' :
    /^(정상|양호|적합|합격|OK|pass)$/i.test(value) ? 'ok' : '';
  for (const button of choices.get(verdict?.id)?.children || []) {
    button.className = tone(button.dataset.value);
    if (button.className) button.prepend(icon(button.className === 'ok' ? 'check' : 'alert',22));
  }
  for (const f of fields) if (f.showIf && f.showIf.field === verdict?.id) {
    fieldBox(f).classList.add('followup');
  }
  const meters = node('div');
  meters.id = 'meters';
  const summary = get('.summary');
  // Reuse the common aggregate and filter. The count strip doubles as a quick filter.
  const ribbon = node('section', undefined, 'ribbon');
  const history = actionButton('toLog','점검 이력', () => {
    $('listHeading').scrollIntoView({block:'start'});
    $('listHeading').focus({preventScroll:true});
  });
  history.prepend(icon('clock'));
  ribbon.append(intro,history);
  $('notice').before(ribbon);
  ribbon.after($('storage'));
  summary.hidden = true;
  get('.filters').append($('dimension'));
  const switcher = node('div', undefined, 'switcher');
  const logBtn = actionButton('showLog', '기록', () => view(true));
  const tableBtn = actionButton('showTable', '표', () => view(false));
  switcher.append(logBtn, tableBtn);
  $('count').after(switcher);
  $('listHeading').textContent = '점검 이력';
  $('listHeading').tabIndex = -1;
  get('.filters').before(meters);
  logBtn.prepend(icon('list',16));
  tableBtn.prepend(icon('table',16));
  const log = node('div');
  log.id = 'log';
  get('.scroll').before(log);
  function view(stream) {
    log.hidden = !stream;
    get('.scroll').hidden = stream;
    logBtn.setAttribute('aria-pressed',String(stream));
    tableBtn.setAttribute('aria-pressed',String(!stream));
  }
  view(true);
  function tally() {
    const f = dim();
    meters.replaceChildren();
    const values = Array.from($('filter').options);
    const counts = new Map();
    if (f) for (const row of rows) {
      const value = format(row.values[f.id]);
      counts.set(value, (counts.get(value) || 0) + 1);
    }
    function tile(label, value, count) {
      const item = actionButton('', '', () => {
        $('filter').value = value;
        renderTable();
      });
      item.className = tone(label);
      item.setAttribute('aria-pressed', String($('filter').value === value));
      item.dataset.filter = value;
      item.append(node('span',label), node('strong',count));
      meters.append(item);
    }
    tile('전체 점검', '', rows.length);
    for (const item of values.slice(1, 7)) tile(item.text, item.value, counts.get(item.dataset.key) || 0);
    if (values.length > 7) meters.append(node('small', '전체 분류는 아래 필터에서 선택하세요.'));
  }
  function entry(row) {
    const line = node('article', undefined, 'log-item');
    const tag = verdict && format(row.values[verdict.id]);
    const main = node('div', undefined, 'log-body');
    const items = fields.filter(f => f !== verdict && format(row.values[f.id]));
    const headline = items.filter(f => !f.showIf && f.type !== 'textarea').slice(0,2);
    const subject = node('strong', headline.map(f => format(row.values[f.id])).join(' / ') || '점검 기록');
    main.append(subject);
    for (const f of items) if (!headline.includes(f)) {
      const p = node('p');
      p.append(node('b',f.label + ' '), document.createTextNode(format(row.values[f.id])));
      main.append(p);
    }
    attachments?.render(main, row.values);
    const edit = actionButton('', '수정', () => editRecord(row));
    const del = actionButton('', '삭제', () => removeRecord(row));
    const actions = node('div',undefined,'log-actions');
    actions.append(edit, del);
    line.append(node('span', tag || (verdict ? '미입력' : '기록'), 'badge ' + tone(tag)), main, actions);
    return line;
  }
  let lastRows, lastDim;
  return {
    begin(row) {
      $('heading').replaceChildren(icon(row ? 'edit' : 'mark',21),row ? '점검 기록 수정' : '새 점검');
      if (!row) $('save').replaceChildren(icon('check',19),'점검 기록하기');
    },
    render() {
      if (lastRows !== rows || lastDim !== dim()) {
        tally();
        lastRows = rows;
        lastDim = dim();
      }
      for (const item of meters.querySelectorAll('button')) {
        item.setAttribute('aria-pressed', String($('filter').value === item.dataset.filter));
      }
      log.replaceChildren(...filtered.slice(page * pageSize, (page + 1) * pageSize).map(entry));
      if (!rows.length) $('empty').textContent = '점검을 기록하면 이곳에 결과와 조치 내용이 함께 표시됩니다.';
    },
    sync() {
      log.inert = meters.inert = busy || !loaded;
    }
  };
}
