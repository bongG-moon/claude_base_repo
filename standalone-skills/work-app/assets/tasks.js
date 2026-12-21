function installLayout() {
  const app = $('app');
  const get = selector => app.querySelector(selector);
  const find = (types, re) => fields.find(f => types.includes(f.type) &&
    (re.test(f.id) || re.test(f.label.replace(/\s/g, ''))));
  const stage = find(['select'], /^(stage|status|state|task_?status|phase|진행상태|진행단계|단계|상태|과제상태|처리상태|진척단계)$/i);
  const owner = find(['text','select'], /^(owner|assignee|manager|담당|담당자|담당자명|과제담당자|책임자)$/i);
  const due = find(['date'], /^(due|due_?date|deadline|마감|마감일|기한|완료예정일|목표일|완료기한)$/i);
  const subject = find(['text','textarea'], /^(task|task_?name|name|title|과제명|과제|과제제목|제목)$/i)
    || fields.find(f => f !== owner && f.type === 'text');
  const memo = fields.find(f => f !== subject && f.type === 'textarea');
  const completed = new Set(stage?.options.filter(v => /^(완료|종료|처리완료|진행완료|완료됨|done|complete[d]?|closed)$/i.test(v.replace(/\s/g, ''))));
  const value = (row, field) => field ? format(row.values[field.id]) : '';
  const done = row => completed.has(value(row, stage));
  // The shared form handles validation, conditional inputs and every write.
  const add = actionButton('newTask', '새 과제', openEditor);
  add.prepend(icon('plus'));
  get('.intro').append(add);
  add.className = 'primary';
  const dialog = node('dialog');
  dialog.setAttribute('aria-labelledby', 'heading');
  dialog.append(get('.editor'));
  app.append(dialog);
  function openEditor() {
    $('cancel').hidden = false;
    $('storage').after($('notice'));
    note('');
    dialog.showModal();
    focusField(fields[0]);
  }
  dialog.oncancel = event => {
    event.preventDefault();
    if (!busy) $('cancel').click();
  };

  const stats = node('section', undefined, 'task-stats');
  stats.setAttribute('aria-label', '전체 과제 현황');
  const records = get('.records'), summary = get('.summary');
  const details = node('details', undefined, 'task-summary');
  details.append(node('summary', '전체 집계 보기'), summary);
  records.before(stats);
  records.after(details);
  details.hidden = !dimensions.length;
  if (stage) $('dimension').value = stage.id;
  const bar = get('.records > .row');
  const mode = node('div', undefined, 'task-views switcher');
  mode.setAttribute('role', 'group');
  mode.setAttribute('aria-label', '과제 보기 방식');
  const cards = actionButton('showBoard', '칸반', () => { view(true); renderBoard(); });
  const table = actionButton('showTable', '표', () => view(false));
  cards.prepend(icon('board', 16));
  table.prepend(icon('table', 16));
  mode.append(cards, table);
  const board = node('div');
  board.id = 'board';
  bar.append(mode);
  get('.filters').append($('csv'));
  bar.append(get('.filters'));
  get('.scroll').before(board);
  const canGroup = stage && subject && stage.options.length <= 12;
  mode.hidden = !canGroup;
  function view(asBoard) {
    board.hidden = !asBoard;
    get('.scroll').hidden = asBoard;
    cards.setAttribute('aria-pressed', String(asBoard));
    table.setAttribute('aria-pressed', String(!asBoard));
    records.classList.toggle('kanban', asBoard);
  }
  view(!!canGroup);

  // Use local calendar days, including around daylight-saving changes.
  const dayNumber = date => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000;
  let today, lastRows;
  function deadline(row) {
    const date = value(row, due);
    if (!date || done(row)) return '';
    const left = Date.parse(date) / 86400000 - today;
    return left < 0 ? 'late' : left <= 3 ? 'soon' : '';
  }
  function meter(n, total, label) {
    const m = node('progress');
    m.max = total || 1;
    m.value = n;
    m.setAttribute('aria-label', label);
    return m;
  }
  function renderStats() {
    const now = dayNumber(new Date());
    if (today === now && lastRows === rows) return;
    today = now;
    lastRows = rows;
    const byOwner = new Map();
    let finished = 0, late = 0, soon = 0;
    for (const row of rows) {
      finished += Number(done(row));
      const state = deadline(row);
      if (state === 'late') late++;
      if (state === 'soon') soon++;
      if (owner) {
        const key = value(row, owner) || '미지정';
        if (!byOwner.has(key)) byOwner.set(key, {total:0, closed:0});
        const item = byOwner.get(key);
        item.total++;
        if (done(row)) item.closed++;
      }
    }
    stats.replaceChildren();
    const metric = (label, count, hint, cls, symbol) => {
      const box = node('div', undefined, 'task-metric ' + cls);
      const heading = node('span', label);
      if (symbol) heading.prepend(icon(symbol, 17));
      box.append(heading, node('strong', count), node('small', hint));
      stats.append(box);
      return box;
    };
    const total = rows.length;
    const progress = metric('전체 과제', total, completed.size ? '완료 ' + finished + '건' : '등록 건수', 'task-total');
    if (completed.size) {
      const ratio = total ? Math.round(finished * 100 / total) + '%' : '–';
      const ring = node('b', ratio, 'completion');
      ring.setAttribute('role', 'img');
      ring.setAttribute('aria-label', total ? '전체 완료율 ' + ratio : '등록된 과제 없음');
      ring.style.setProperty('--completion', total ? ratio : '0%');
      progress.append(ring);
    }
    if (due) {
      metric(completed.size ? '마감 지연' : '기한 경과', late, '어제까지', late ? 'late' : '', 'alert');
      metric('마감 임박', soon, '오늘부터 3일 뒤까지', soon ? 'soon' : '', 'clock');
    }
    if (owner) {
      const list = node('div', undefined, 'owners');
      const caption = node('span', '담당자별 과제');
      caption.prepend(icon('user', 17));
      if (completed.size && byOwner.size) caption.append(node('small', '완료 / 전체'));
      list.append(caption);
      if (!byOwner.size) list.append(node('small', '첫 과제를 등록하면 담당자별 현황이 표시됩니다.'));
      const lines = node('div'), extra = node('details');
      for (const [key, item] of byOwner) {
        const line = node('div', undefined, 'owner-line');
        line.append(node('span', key));
        if (completed.size) line.append(meter(item.closed, item.total, key + ' 완료율'));
        line.append(node('b', (completed.size ? item.closed + ' / ' : '') + item.total));
        (lines.childElementCount < 3 ? lines : extra).append(line);
      }
      if (extra.childElementCount) {
        const label = '담당자 ' + extra.childElementCount + '명 더 보기';
        const toggle = node('summary', label);
        extra.ontoggle = () => { toggle.textContent = extra.open ? '담당자 목록 접기' : label; };
        extra.prepend(toggle);
        lines.append(extra);
      }
      list.append(lines);
      stats.append(list);
    }
  }
  function taskCard(row) {
    const card = node('button', undefined, 'task-card');
    const label = value(row, subject) || '과제명 미입력';
    card.append(node('strong', label));
    if (row.values.attachments?.length) card.append(node('small', '첨부 ' + row.values.attachments.length + '개'));
    if (value(row, memo)) card.append(node('span', value(row, memo)));
    const meta = node('small');
    if (owner) {
      const person = node('span', value(row, owner) || '미지정');
      person.prepend(icon('user', 15));
      meta.append(person);
    }
    const date = value(row, due);
    if (date) {
      const state = deadline(row);
      const text = state === 'late' ? '지연 ' : state === 'soon' ? '임박 ' : '마감 ';
      const badge = node('b', text + date, 'due ' + state);
      badge.prepend(icon('calendar', 14));
      meta.append(badge);
    }
    if (meta.childElementCount) card.append(meta);
    card.title = '상세 보기 및 단계 변경';
    card.onclick = () => editRecord(row);
    return card;
  }
  function renderBoard() {
    if (board.hidden) return;
    board.replaceChildren();
    if (!filtered.length && rows.length) return;
    const groups = new Map(stage.options.map(key => [key, []]));
    for (const row of filtered) {
      const key = value(row, stage);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    }
    for (const [key, list] of groups) {
      const lane = node('section', undefined, 'lane' + (completed.has(key) ? ' closed' : ''));
      const heading = node('h3', key || '미지정');
      if (completed.has(key)) heading.prepend(icon('check', 16));
      heading.append(node('span', list.length));
      lane.append(heading);
      board.append(lane);
      let shown = 0;
      const more = node('button', undefined, 'task-more');
      function chunk() {
        more.remove();
        const end = Math.min(shown + 12, list.length);
        while (shown < end) lane.append(taskCard(list[shown++]));
        if (list.length > shown) {
          more.textContent = '더 보기 (' + (list.length - shown) + ')';
          lane.append(more);
        }
      }
      more.onclick = chunk;
      chunk();
      if (!list.length && !stage.showIf && stage.options.includes(key)
          && !$('search').value.trim() && !$('filter').value) {
        const create = node('button', '과제 추가', 'lane-add');
        create.prepend(icon('plus', 16));
        create.setAttribute('aria-label', key + ' 단계에 과제 추가');
        create.onclick = () => {
          controls.get(stage.id).value = key;
          branch();
          openEditor();
        };
        lane.append(create);
      }
    }
  }
  return {
    begin(row) {
      if (row) openEditor();
      else if (dialog.open) {
        dialog.close();
        get('.workspace').before($('notice'));
        note('');
      }
    },
    render() {
      renderStats();
      renderBoard();
    },
    sync() {
      add.disabled = board.inert = busy || !loaded;
    }
  };
}
