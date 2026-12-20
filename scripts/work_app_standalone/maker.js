'use strict';

// Substitute once. Text supplied in the form can never become another token,
// HTML markup or a script end tag. The storage module comes only from the bundle.
function renderApp(bundle, font, cfg, preview) {
  const values = {
    FONT: font,
    TITLE: cfg.title.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'),
    CONFIG: JSON.stringify(cfg).replaceAll('<', '\\u003c'),
    STORE: bundle.stores[preview ? 'memory' : cfg.storage]
  };
  return bundle.pages[cfg.kind].replace(/@@(TITLE|CONFIG|STORE|FONT)@@/g, (_, key) => values[key]);
}

function start() {
  const $ = id => document.getElementById(id);
  const bundle = JSON.parse($('data').textContent);
  const font = $('typeface').textContent;
  const form = $('maker');
  const controls = form.elements;
  const drafts = bundle.configs;
  const colors = [['파랑','#3457da'],['보라','#7044c8'],['청록','#08776d'],['주황','#b54813'],['분홍','#b42e62'],['남색','#253759']];
  for (const [name, color] of colors) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'radio';
    input.name = 'accent';
    input.value = color;
    input.checked = color === colors[0][1];
    input.setAttribute('aria-label', name);
    label.title = name;
    label.style.setProperty('--color', color);
    label.append(input);
    $('palette').append(label);
  }
  let draft, timer;
  function selectKind() {
    draft = drafts[controls.kind.value];
    $('title').value = draft.title;
    $('description').value = draft.description;
    $('fields').replaceChildren();
    $('count').textContent = draft.fields.length + '개';
    for (const [i, field] of draft.fields.entries()) {
      const label = document.createElement('label');
      label.textContent = '항목 ' + (i + 1) + (field.showIf ? ' (이상 시)' : '');
      const input = document.createElement('input');
      input.value = field.label;
      input.required = true;
      input.maxLength = 120;
      label.append(input);
      $('fields').append(label);
    }
  }
  function settings() {
    return {...draft, title:draft.title.trim(), description:draft.description.trim(),
      fields:draft.fields.map(f => ({...f, label:f.label.trim()})),
      accent:controls.accent.value, storage:controls.storage.value};
  }
  function preview() {
    const cfg = settings();
    document.documentElement.style.setProperty('--accent',cfg.accent);
    $('hint').textContent = cfg.storage === 'browser'
      ? '같은 브라우저에서 같은 파일을 열면 기록이 유지됩니다. 파일 이동이나 브라우저 데이터 삭제 전에는 JSON으로 백업하세요.'
      : '앱을 닫거나 새로고침하면 기록이 사라집니다. 필요한 기록은 먼저 JSON으로 백업하세요.';
    $('preview').srcdoc = renderApp(bundle, font, cfg, true);
  }
  function read(input) {
    const bad = /[\x00-\x1f]/.test(input.value) || (input.required && !input.value.trim());
    input.setCustomValidity(bad ? '공백이나 제어 문자 없이 내용을 입력하세요.' : '');
    return input.value;
  }
  form.addEventListener('input', event => {
    if (event.target.name === 'kind') selectKind();
    draft.title = read($('title'));
    draft.description = read($('description'));
    $('fields').querySelectorAll('input').forEach((input,i) => draft.fields[i].label = read(input));
    $('feedback').textContent = '';
    clearTimeout(timer);
    timer = setTimeout(preview, event.target.type === 'radio' ? 0 : 260);
  });
  form.addEventListener('invalid', event => {
    if ($('fields').contains(event.target)) $('labels').open = true;
  }, true);
  form.addEventListener('submit', event => {
    event.preventDefault();
    const cfg = settings();
    const bytes = crypto.getRandomValues(new Uint8Array(12));
    cfg.name = cfg.kind + '-' + Array.from(bytes, b => b.toString(16).padStart(2,'0')).join('');
    const page = renderApp(bundle, font, cfg, false);
    const file = new Blob([page], {type:'text/html;charset=utf-8'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(file);
    link.download = 'work-app-' + cfg.kind + '.html';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    $('feedback').textContent = '다운로드 폴더에서 ' + link.download + ' 파일을 여세요. 새 앱은 빈 목록으로 시작합니다.';
  });
  selectKind();
  preview();
}
start();
