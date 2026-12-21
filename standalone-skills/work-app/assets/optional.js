// The builder injects this only for selected, pinned QUICK browser modules.
function installOptional({$, node, fields, store, note, CONFIG, active, filteredRows, ready, format, lock, invalidate}) {
  const enabled = new Set(CONFIG.modules);
  const load = name => import('/' + store.appName() + '/libs/' + name + '.js');
  let chartBox, chart, revision = 0, xlsx, lake;
  function clearChart() {
    revision++;
    chart?.destroy();
    chart = null;
    chartBox?.replaceChildren();
  }
  if (enabled.has('chart')) {
    chartBox = node('div');
    chartBox.style.cssText = 'grid-column:1/-1;min-width:0;margin-top:1rem';
    if (CONFIG.kind === 'checklist') $('meters').after(chartBox);
    else if (CONFIG.kind === 'tasks') {
      chartBox.className = 'panel';
      $('app').querySelector('.task-stats').after(chartBox);
    } else $('chart').closest('.summary').append(chartBox);
  }
  // Reuse the whole-store aggregate. Search and paging must never change the chart.
  async function render(rows, counts) {
    if (!chartBox) return;
    clearChart();
    const field = fields.find(f => f.id === $('dimension').value);
    if (!field || !counts?.size) return;
    const generation = revision, current = active();
    try {
      const mod = await load('chart');
      if (generation !== revision || !current()) return;
      const Chart = mod.default ?? mod.Chart ?? globalThis.Chart;
      const labels = [...counts.keys()].map(k => k || '미입력');
      const caption = field.label + '별 전체 집계 (' + rows.length + '건)';
      const scroll = node('div'), plot = node('div'), canvas = node('canvas');
      scroll.style.cssText = 'max-height:20rem;overflow-y:auto';
      plot.style.cssText = 'position:relative;height:' + Math.max(144, 30 * counts.size + 36) + 'px';
      canvas.id = 'chartCanvas';
      canvas.setAttribute('role','img');
      canvas.setAttribute('aria-label',caption + '. ' + [...counts].map(([k,n]) => (k || '미입력') + ' ' + n + '건').join(', '));
      plot.append(canvas);
      scroll.append(plot);
      chartBox.append(node('strong',caption), scroll);
      chart = new Chart(canvas, {
        type:'bar',
        data:{labels, datasets:[{label:'건수',data:[...counts.values()], maxBarThickness:20,
          backgroundColor:getComputedStyle($('app')).getPropertyValue('--accent').trim() || '#3459d8'}]},
        options:{indexAxis:'y', maintainAspectRatio:false, animation:false, devicePixelRatio:1,
          plugins:{legend:{display:false}},
          scales:{
            x:{beginAtZero:true,ticks:{precision:0}},
            y:{grid:{display:false},ticks:{callback(i) {
              const text = labels[i];
              return text.length > 14 ? text.slice(0,13) + '…' : text;
            }}}
          }}
      });
    } catch {
      if (generation === revision && current())
        chartBox.replaceChildren(node('p','막대 차트를 열 수 없습니다. libs/chart.js 파일과 JavaScript 응답 형식을 확인하세요.'));
    }
  }

  if (enabled.has('xlsx')) {
    xlsx = node('button','검색 결과 XLSX');
    xlsx.id = 'xlsx';
    xlsx.type = 'button';
    xlsx.title = '검색과 필터에 맞는 모든 페이지의 입력값을 엑셀로 저장합니다. 첨부 원본은 제외합니다.';
    $('backup').before(xlsx);
    xlsx.onclick = async () => {
      if (!ready() || xlsx.disabled) return;
      const current = active();
      if (!current()) return;
      $('tools').open = false;
      lock(true);
      try {
        const mod = await load('xlsx');
        if (!current()) return;
        const sheetjs = mod.utils ? mod : mod.default ?? globalThis.XLSX;
        if (CONFIG.kind === 'survey') {
          try { await store.checkOwner(); }
          catch {
            if (current()) {
              invalidate();
              note('앱 소유자를 확인하지 못했습니다. 관리자 결과를 다시 열어 주세요.',true);
            }
            return;
          }
        }
        if (!current()) return;
        const rows = await filteredRows();
        if (!current() || !rows.length) return;
        // Explicit cell types keep leading zeros and formula-like strings literal.
        const cell = value => Number.isFinite(value) ? {t:'n',v:value} : {t:'s',v:format(value)};
        const values = [fields.map(f => cell(f.label)), ...rows.map(r => fields.map(f => cell(r.values[f.id])))];
        if (values.some(row => row.some(c => c.t === 's' && c.v.length > 32767))) {
          note('엑셀 한 셀에 담을 수 있는 글자 수를 넘었습니다. CSV로 내려받으세요.',true);
          return;
        }
        const book = sheetjs.utils.book_new(), sheet = sheetjs.utils.aoa_to_sheet(values);
        sheetjs.utils.book_append_sheet(book,sheet,'검색 결과');
        const bytes = sheetjs.write(book,{type:'array',bookType:'xlsx',compression:true});
        const link = node('a');
        link.download = store.appName() + '.xlsx';
        link.href = URL.createObjectURL(new Blob([bytes],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href),30000);
      } catch {
        if (current()) note('엑셀을 저장하지 못했습니다. libs/xlsx.js 파일과 JavaScript 응답 형식을 확인하세요.',true);
      } finally { lock(false); }
    };
  }

  // Lake results live only in this panel. No shared DB writes, exports or backups.
  if (enabled.has('lake') && CONFIG.kind !== 'survey' && CONFIG.storage === 'quick-db') {
    const {table,columns} = CONFIG.lake ?? {};
    const identifier = value => typeof value === 'string' && /^[a-zA-Z_][a-zA-Z_0-9]*$/.test(value);
    const parts = typeof table === 'string' ? table.split('.') : [];
    if (![2,3].includes(parts.length) || !parts.every(identifier) ||
        !Array.isArray(columns) || !columns.length || !columns.every(identifier)) {
      throw Error('Lake 테이블과 열 이름을 확인하세요.');
    }
    const panel = node('section',undefined,'panel'), header = node('div',undefined,'row');
    const query = node('button','Lake 조회'), status = node('p'), scroll = node('div',undefined,'scroll');
    const grid = node('table'), head = node('thead'), tr = node('tr'), body = node('tbody');
    panel.style.cssText = 'grid-column:1/-1;margin-top:1rem';
    query.id = 'lakeQuery';
    query.type = 'button';
    status.id = 'lakeStatus';
    status.setAttribute('role','status');
    status.style.marginBlock = '0.75rem';
    body.id = 'lakeRows';
    for (const column of columns) {
      const th = node('th',column);
      th.scope = 'col';
      th.style.paddingBlock = '0.625rem';
      tr.append(th);
    }
    head.append(tr);
    grid.append(head,body);
    grid.setAttribute('aria-label','Lake 조회 결과');
    scroll.append(grid);
    scroll.style.maxHeight = '24rem';
    scroll.tabIndex = 0;
    header.append(node('h2',table),query);
    panel.append(header,node('small','소유자 권한으로 최대 100행만 조회합니다. 앱 기록, 내보내기와 백업에 포함되지 않습니다.'),status,scroll);
    $('listHeading').closest('.records').after(panel);
    // Only the vetted adapter receives the deployed app name and the file name.
    const sql = 'SELECT ' + columns.join(', ') + ' FROM ' + table + ' LIMIT 100';
    let pending = false, request = 0;
    function reset() {
      request++;
      body.replaceChildren();
      scroll.hidden = true;
      status.textContent = '';
    }
    reset();
    lake = {reset, sync(busy) { query.disabled = pending || busy || !ready(); }};
    window.addEventListener('pagehide',reset);
    query.onclick = async () => {
      if (pending || !ready()) return;
      reset();
      const generation = request, current = active();
      pending = query.disabled = true;
      status.textContent = '조회하고 있습니다.';
      try {
        const sdk = await load('lake');
        if (generation !== request || !current()) return;
        const app_name = store.appName();
        const result = await sdk.execute_result(sql,{mode:'secret',app_name,config:'lakehouse_config.json'});
        if (generation !== request || !current() || app_name !== store.appName()) return;
        const rows = Array.isArray(result) ? result : result?.rows ?? result?.data;
        if (!Array.isArray(rows) || result.error || result.ok === false || result.success === false) throw Error();
        const names = result.columns?.map(c => typeof c === 'string' ? c : c.name);
        const lines = rows.slice(0,100).map(row => {
          const line = node('tr');
          for (const column of columns) {
            const key = Array.isArray(row) ? names?.indexOf(column) : column;
            if (key == null || !Object.hasOwn(row,key)) throw Error();
            const value = row[key];
            if (value !== null && !['number','boolean','string'].includes(typeof value)) throw Error();
            line.append(node('td',value === null ? '–' : String(value)));
          }
          return line;
        });
        body.replaceChildren(...lines);
        scroll.hidden = !lines.length;
        status.textContent = lines.length + '행 표시';
      } catch {
        if (generation === request && current())
          status.textContent = '조회에 실패했습니다. libs/lake.js와 JavaScript 응답 형식, Secrets의 lakehouse_config.json, 클러스터 상태와 조회 권한을 확인하세요.';
      } finally {
        pending = false;
        lake.sync(false);
      }
    };
  }
  return {
    render,
    clear() { clearChart(); lake?.reset(); },
    sync(busy) {
      if (xlsx) xlsx.disabled = busy || !ready() || $('csv').disabled;
      lake?.sync(busy);
    }
  };
}
