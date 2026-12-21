/* Independently authored, reviewed non-survey views may not have a data menu.
   Keep these controls separate from the view's markup and CSS. */
const host = document.createElement('aside');
document.body.append(host);
const root = host.attachShadow({mode:'open'});
root.innerHTML = [
  '<style>:host{position:fixed;right:12px;bottom:12px;z-index:1000;font:15px/1.5 system-ui;color:#182635}',
  'details{background:white;border:1px solid #bcc8d5;border-radius:12px;box-shadow:0 4px 20px #15284218;padding:12px}',
  'details[open]{width:min(18rem,100vw - 56px)}summary{cursor:pointer;font-weight:650}',
  'input,button{font:inherit;width:100%;box-sizing:border-box;margin-top:8px;padding:10px;background:#f3f5fa;border:1px solid #d8dee7;border-radius:6px;color:inherit}',
  'button{cursor:pointer}.error{color:#92243c}p{margin:8px 0 0}</style>',
  '<details id="tools"><summary>데이터 관리</summary>',
  '<input type="search" id="query" aria-label="CSV 추가 검색" placeholder="CSV 추가 검색">',
  '<button id="csv">검색 결과 CSV</button>',
  '<p>JSON은 필터와 관계없이 전체를 백업합니다. 자동 보관되지 않습니다.</p>',
  '<button id="backup">전체 JSON 백업</button><button id="restore">빈 목록에 복원</button>',
  '<input type="file" id="file" accept=".json,application/json" hidden>',
  '<p id="notice" role="status"></p><button id="reload" hidden>앱 새로고침</button></details>'
].join('');
const $ = id => root.getElementById(id);
let blocked = false, locked = false, previousInert;
$('reload').onclick = () => location.reload();
function invalidate() { blocked = true; $('reload').hidden = false; }
connectRecordTools({
  $, ready: () => !locked && !blocked, active: () => () => host.isConnected,
  lock(value) {
    locked = value;
    const app = document.getElementById('app');
    if (app) {
      if (value) previousInert = app.inert;
      app.inert = value || previousInert;
    }
    for (const key of ['backup','restore','csv','query']) $(key).disabled = value || blocked;
  },
  async filteredRows() {
    const q = $('query').value.trim().toLocaleLowerCase();
    const rows = (await store.list()).filter(({values}) =>
      (!window.workAppMatches || window.workAppMatches(values)) && (!q ||
        CONFIG.fields.some(f => String(values[f.id] ?? '').toLocaleLowerCase().includes(q))));
    if (!rows.length) throw Error('검색 조건에 맞는 기록이 없습니다.');
    return rows;
  },
  refreshRows: invalidate, invalidate,
  note(message,error,persistent) {
    $('notice').textContent = message + (blocked ? ' 화면을 새로고침하세요.' : '');
    $('notice').classList.toggle('error', !!error);
    if (message && !persistent) $('tools').open = true;
  }
});
