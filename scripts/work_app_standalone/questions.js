// Keep the schema as plain data. Inactive inputs do not participate in validation.
function surveyEditor(fields, changed) {
  const types = {select:'객관식 (단일 선택)', multiselect:'객관식 (복수 선택)',
    text:'주관식 (단답형)', textarea:'주관식 (장문형)', number:'숫자', date:'날짜'};
  const $ = id => document.getElementById(id);
  const list = $('questionList'), add = $('addQuestion'), undo = $('undo');
  const cachedOptions = new WeakMap();
  const limit = 80;
  let nextId = 1, active = fields[0], deleted;
  const isChoice = f => f.type === 'select' || f.type === 'multiselect';
  const maxOptions = f => f.type === 'multiselect' ? 30 : 200;
  function make(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }
  function button(text, cls, fn, name, disabled = false) {
    const el = make('button', cls, text);
    el.type = 'button';
    el.disabled = disabled;
    el.addEventListener('click',fn);
    if (name) {
      el.setAttribute('aria-label', name);
      el.title = name;
    }
    return el;
  }
  function newId() {
    return 'question' + nextId++;
  }
  function input(value, name, setter) {
    const el = make('input');
    el.type = 'text';
    el.maxLength = 120;
    el.value = value;
    el.setAttribute('aria-label', name);
    el.addEventListener('input', () => setter(el.value));
    return el;
  }
  function choose(f, focus) {
    active = f;
    draw();
    const selected = list.querySelector('.active');
    if (selected && focus) {
      const el = selected.querySelector(focus);
      el.focus({preventScroll:true});
      if (el.type === 'text') el.select();
      el.scrollIntoView({block:'nearest'});
    }
    changed(active ? fields.indexOf(active) : -1);
  }
  function move(f, delta) {
    const i = fields.indexOf(f);
    fields.splice(i, 1);
    fields.splice(i + delta, 0, f);
    choose(f, '.q-open');
  }
  function optionsFor(f) {
    const box = make('div','q-options');
    function redraw(pos) {
      box.replaceChildren();
      const label = make('span','caption', '선택지 ' + f.options.length + '개');
      box.append(label);
      f.options.forEach((value, j) => {
        const row = make('div','q-option');
        const el = input(value, (j + 1) + '번 선택지', text => f.options[j] = text);
        el.placeholder = '선택지 입력';
        row.append(make('span','',String(j+1)), el, button('×','', () => {
          f.options.splice(j,1);
          redraw(Math.min(j, f.options.length-1));
        }, (j + 1) + '번 선택지 삭제', f.options.length <= 2));
        el.addEventListener('keydown', event => {
          if (event.key !== 'Enter' || event.isComposing) return;
          event.preventDefault();
          if (j < f.options.length - 1) box.querySelectorAll('input')[j + 1].focus();
          else if (el.value.trim()) box.querySelector('button.q-more').click();
        });
        box.append(row);
      });
      box.append(button('＋ 선택지 추가','q-more', () => {
        f.options.push('');
        redraw(f.options.length - 1);
      }, '', f.options.length >= maxOptions(f)));
      if (pos !== undefined) {
        box.querySelectorAll('input')[pos].focus();
        changed(fields.indexOf(f));
      }
    }
    redraw();
    return box;
  }
  function edit(f, i, title, subtitle) {
    const editor = make('div','q-edit');
    const question = input(f.label, (i+1)+'번 질문', v => {
      f.label = v;
      title.textContent = v.trim() || '질문 입력';
    });
    question.placeholder = '질문을 입력하세요';
    question.className = 'q-label';
    const settings = make('div','q-settings');
    const type = make('select');
    type.setAttribute('aria-label', (i+1)+'번 문항 유형');
    for (const [key,name] of Object.entries(types)) type.add(new Option(name,key));
    type.value = f.type;
    type.addEventListener('change', () => {
      if (f.options) cachedOptions.set(f, f.options);
      f.type = type.value;
      if (isChoice(f)) f.options = cachedOptions.get(f) || ['선택지 1','선택지 2'];
      else delete f.options;
      choose(f, 'select');
    });
    const required = make('label','require');
    const check = make('input');
    check.type = 'checkbox';
    check.checked = !!f.required;
    check.addEventListener('input', () => {
      f.required = check.checked;
      subtitle.textContent = summary(f);
    });
    required.append(check, '필수 응답');
    settings.append(type,required);
    editor.append(question,settings);
    if (isChoice(f)) editor.append(optionsFor(f));
    const tools = make('div','q-actions'), nav = make('div','q-nav');
    nav.append(button('↑','',()=>move(f,-1),'문항 위로 이동', i===0),
      button('↓','',()=>move(f,1),'문항 아래로 이동',i===fields.length-1));
    tools.append(nav, button('복제','',()=>{
      const copy = {...f,id:newId()};
      if (f.options) copy.options = [...f.options];
      fields.splice(i+1,0,copy);
      choose(copy,'.q-label');
    },'문항 복제',fields.length>=limit), button('삭제','q-remove',()=>{
      deleted = {f,i};
      fields.splice(i,1);
      choose(fields[Math.min(i,fields.length-1)],'.q-open');
      undo.focus({preventScroll:true});
    },'문항 삭제',fields.length===1));
    editor.append(tools);
    return editor;
  }
  function summary(f) {
    return types[f.type] + (f.required ? ' / 필수' : ' / 선택');
  }
  function draw() {
    list.replaceChildren();
    $('questionCount').textContent = fields.length + '개';
    add.disabled = fields.length >= limit;
    add.title = add.disabled ? '최대 80문항입니다.' : '';
    undo.hidden = !deleted;
    undo.disabled = add.disabled;
    fields.forEach((f,i) => {
      const card = make('div','question');
      const caption = make('span','q-text');
      const title = make('b','',f.label.trim() || '질문 입력');
      const subtitle = make('small','',summary(f));
      caption.append(title,subtitle);
      const open = button('', 'q-open', () => {
        active = active === f ? null : f;
        draw();
        list.children[i].querySelector('.q-open').focus({preventScroll:true});
        if (active) changed(i);
      });
      open.setAttribute('aria-expanded', String(active===f));
      open.append(make('span','q-num',String(i+1).padStart(2,'0')),caption);
      card.append(open);
      if (active === f) {
        card.classList.add('active');
        card.append(edit(f,i,title,subtitle));
      }
      list.append(card);
    });
  }
  add.onclick = () => {
    const f = {id:newId(), label:'', type:'select', options:['선택지 1','선택지 2'], required:false};
    fields.push(f);
    choose(f,'.q-label');
  };
  undo.onclick = () => {
    const {f,i} = deleted;
    fields.splice(i,0,f);
    deleted = null;
    choose(f,'.q-open');
  };
  function validate(focus) {
    const problem = $('problem');
    function fail(i, message, option) {
      const f = fields[i];
      problem.textContent = (i+1)+'번 문항의 '+message;
      problem.hidden = false;
      if (focus && active !== f) { active = f; draw(); }
      if (f===active) {
        const el = option === undefined ? list.querySelector('.q-label') : list.querySelectorAll('.q-option input')[option];
        el.setAttribute('aria-invalid','true');
        el.setAttribute('aria-describedby','problem');
        if (focus) el.focus();
      }
      return false;
    }
    problem.hidden = true;
    list.querySelectorAll('[aria-invalid]').forEach(el => {
      el.removeAttribute('aria-invalid');
      el.removeAttribute('aria-describedby');
    });
    const invalid = s => !s.trim() || /[\x00-\x1f]/.test(s);
    for (const [i,f] of fields.entries()) {
      if (invalid(f.label)) return fail(i, '질문을 입력해 주세요.');
      if (!isChoice(f)) continue;
      if (f.options.length > maxOptions(f)) return fail(i, '선택지를 '+maxOptions(f)+'개 이하로 줄여 주세요.',maxOptions(f));
      const seen = new Set();
      for (const [j,v] of f.options.entries()) {
        if (invalid(v)) return fail(i, (j+1)+'번 선택지를 입력해 주세요.',j);
        if (seen.has(v.trim())) return fail(i,'중복된 선택지를 수정해 주세요.',j);
        seen.add(v.trim());
      }
    }
    return true;
  }
  return {draw,validate,activeIndex:()=>fields.indexOf(active)};
}
