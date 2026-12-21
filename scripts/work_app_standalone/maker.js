'use strict';

// Substitute once. Text supplied in the form can never become another token,
// HTML markup or a script end tag. The storage module comes only from the bundle.
function renderApp(bundle, font, cfg, preview) {
  checkCredentials(cfg);
  const storage = preview ? 'memory' : cfg.storage;
  const [css, js] = bundle.views[cfg.kind];
  const values = {
    CSS: css, VIEW: js,
    FONT: font,
    TITLE: cfg.title.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;'),
    CONFIG: JSON.stringify({...cfg,storage,...(preview && cfg.storage==='quick-db' ? {previewQuick:true} : {})}).replaceAll('<', '\\u003c'),
    STORE: bundle.stores[storage]
  };
  const shell = bundle.shells[storage==='quick-db' ? 'quick-db' : 'memory'];
  return shell.replace(/@@(TITLE|CONFIG|STORE|FONT|VIEW|CSS)@@/g, (_, key) => values[key]);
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
  let draft, timer, notice;
  const questions = surveyEditor(drafts.survey.fields, changed);
  const share = quickSharing(bundle, font);
  function storageInfo() {
    const quick = controls.storage.value === 'quick-db';
    const survey = draft.kind === 'survey';
    $('privacy').textContent = quick
      ? survey ? 'QUICK에 올린 뒤 링크를 공유하면 응답을 한곳에서 받습니다.' : 'QUICK에 올리면 참여자가 같은 기록을 보고 수정합니다.'
      : '기록은 이 기기에만 남습니다. 다른 사람의 입력은 자동으로 모이지 않습니다.';
    $('downloadLabel').textContent = quick ? 'QUICK 공유 설정' : '앱 내려받기';
    $('hint').textContent = quick
      ? '앱당 10MB, 최대 28일입니다. '+(survey ? '결과 화면은 앱 소유자 확인 후 열립니다. DB 접근 제한이 필요한 비공개 설문은 지원하지 않습니다.' : '모든 참여자가 기록을 수정할 수 있습니다.')
      : controls.storage.value === 'browser'
        ? '같은 브라우저에서 같은 파일을 열면 기록이 유지됩니다. 파일 이동이나 브라우저 데이터 삭제 전에는 JSON으로 백업하세요.'
        : '앱을 닫거나 새로고침하면 기록이 사라집니다. 필요한 기록은 먼저 JSON으로 백업하세요.';
  }
  function selectKind() {
    draft = drafts[controls.kind.value];
    for (const id of ['title','description']) {
      $(id).value = draft[id];
      read($(id));
    }
    const survey = draft.kind === 'survey';
    $('labels').hidden = survey;
    $('questions').hidden = !survey;
    storageInfo();
    $('fields').replaceChildren();
    if (survey) {
      questions.draw();
      return;
    }
    $('count').textContent = draft.fields.length + '개';
    for (const [i, field] of draft.fields.entries()) {
      const label = document.createElement('label');
      label.textContent = '항목 ' + (i + 1) + (field.showIf ? ' (이상 시)' : '');
      const input = document.createElement('input');
      input.value = field.label;
      input.required = true;
      input.maxLength = 120;
      read(input);
      label.append(input);
      $('fields').append(label);
    }
  }
  function settings() {
    return {...draft, title:draft.title.trim(), description:draft.description.trim(),
      fields:draft.fields.map(f => ({...f, label:f.label.trim(),
        ...(f.options ? {options:f.options.map(s=>s.trim())} : {})})),
      accent:controls.accent.value, storage:controls.storage.value};
  }
  function preview(index) {
    const cfg = settings();
    document.documentElement.style.setProperty('--accent',cfg.accent);
    // Scroll inside the isolated preview only. Never insert question text into JavaScript.
    let html = renderApp(bundle, font, cfg, true);
    if (cfg.kind==='survey' && Number.isInteger(index) && index>=0) {
      const focus = '<script>window.addEventListener("load",()=>{' +
        'const q=document.querySelectorAll("#inputs .field")['+index+'];' +
        'if(q){const r=q.getBoundingClientRect(); if(r.bottom>innerHeight||r.top<0)window.scrollBy(0,r.top-94)}' +
        '})<\/script>';
      html = html.replace('</body>', focus+'</body>');
    }
    $('preview').srcdoc = html;
  }
  function changed(index=-1, delay=0) {
    clearTimeout(notice);
    $('feedback').textContent = '';
    clearTimeout(timer);
    try { checkCredentials(draft); }
    catch (error) { $('feedback').textContent = error.message; return; }
    const valid = draft.kind!=='survey' || questions.validate(false);
    $('previewState').hidden = valid;
    if (valid) timer = setTimeout(()=>preview(index), delay);
  }
  function read(input) {
    const bad = /[\x00-\x1f]/.test(input.value) || (input.required && !input.value.trim());
    input.setCustomValidity(bad ? '공백이나 제어 문자 없이 내용을 입력하세요.' : '');
    return input.value;
  }
  form.addEventListener('input', event => {
    if (event.target.name === 'kind') {
      selectKind();
      changed();
      return;
    }
    if (event.target.name === 'storage') {
      storageInfo();
      changed();
      return;
    }
    if ($('questions').contains(event.target)) {
      if (event.target.tagName !== 'SELECT') changed(questions.activeIndex(), 260);
      return;
    }
    draft.title = read($('title'));
    draft.description = read($('description'));
    $('fields').querySelectorAll('input').forEach((input,i) => draft.fields[i].label = read(input));
    changed(-1, event.target.type === 'radio' ? 0 : 260);
  });
  form.addEventListener('keydown', event => {
    if (event.key==='Enter' && event.target.type==='text' && !event.isComposing) event.preventDefault();
  });
  form.addEventListener('invalid', event => {
    if ($('fields').contains(event.target)) $('labels').open = true;
  }, true);
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (draft.kind==='survey' && !questions.validate(true)) {
      $('feedback').textContent = $('problem').textContent;
      clearTimeout(notice);
      notice = setTimeout(()=>$('feedback').textContent='', 4500);
      return;
    }
    const cfg = settings();
    try { checkCredentials(cfg); }
    catch (error) { $('feedback').textContent = error.message; return; }
    if (cfg.storage === 'quick-db') {
      share(cfg);
      return;
    }
    const bytes = crypto.getRandomValues(new Uint8Array(12));
    cfg.name = cfg.kind + '-' + Array.from(bytes, b => b.toString(16).padStart(2,'0')).join('');
    const page = renderApp(bundle, font, cfg, false);
    const file = new Blob([page], {type:'text/html;charset=utf-8'});
    const filename = 'work-app-' + cfg.kind + '.html';
    saveFile(filename, file);
    $('feedback').textContent = '다운로드 폴더에서 ' + filename + ' 파일을 여세요. 새 앱은 빈 목록으로 시작합니다.';
    clearTimeout(notice);
    notice = setTimeout(()=>$('feedback').textContent='', 5000);
  });
  selectKind();
  preview();
}
start();
