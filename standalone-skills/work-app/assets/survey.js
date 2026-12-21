function installLayout() {
  const work = document.querySelector('.workspace'), intro = document.querySelector('.intro');
  const editor = work.querySelector('.editor'), results = $('overview').closest('.summary');
  const records = $('listHeading').closest('.records');
  const tabs = node('div', undefined, 'switcher');
  const start = actionButton('showForm', '설문 작성', collecting ? closeResults : () => show(false));
  const review = actionButton('showResults', collecting ? '관리자 결과' : '응답 결과', collecting ? loadResults : () => show(true));
  tabs.append(start, review);
  const cover = node('div', undefined, 'cover');
  const art = node('div',undefined,'paper-art');
  art.setAttribute('aria-hidden','true');
  art.innerHTML = `<svg width="156" height="112" viewBox="0 0 156 112" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <g transform="rotate(11 86 55)"><rect x="54" y="15" width="72" height="86" rx="11" fill="currentColor" opacity=".16"/></g>
    <g transform="rotate(-8 73 56)">
      <rect x="34" y="12" width="76" height="92" rx="11" fill="white" stroke="#becdf1" stroke-width="2"/>
      <rect x="54" y="6" width="36" height="14" rx="6" fill="currentColor"/>
      <path d="M49 36h44" stroke="currentColor" stroke-width="5"/>
      <path d="M66 55h26M66 72h19M66 88h14" stroke="#cad6ed" stroke-width="4"/>
      <path d="m47 54 4 4 7-8m-11 21 4 4 7-8" stroke="#13a883" stroke-width="3"/>
      <rect x="48" y="84" width="8" height="8" rx="2" stroke="#cad6ed" stroke-width="2"/>
    </g>
    <path d="M96 59a11 11 0 0 1 11-11h26a11 11 0 0 1 11 11v14a11 11 0 0 1-11 11h-15l-13 9v-9a11 11 0 0 1-9-11z" fill="currentColor"/>
    <path d="m111 66 6 6 12-13" stroke="white" stroke-width="4"/>
    <path d="M12 31v14m-7-7h14M128 12v9m-4.5-4.5h9" stroke="#7895e8" stroke-width="3"/>
  </svg>`;
  cover.append(intro, art);
  const toolbar = node('div',undefined,'survey-tools');
  $('notice').before(cover,toolbar);
  const progress = node('div', undefined, 'progress-box');
  const meter = node('progress'), caption = node('b');
  meter.setAttribute('aria-label', '필수 문항 응답 진행률');
  const info = node('div', undefined, 'progress-title');
  info.append(node('span','필수 응답'), caption);
  progress.append(info, meter);
  toolbar.append(tabs,progress);
  cover.after($('storage'));
  const count = node('span', '', 'question-count');
  $('heading').after(count);
  const submit = $('save');
  // Only recognized, ordered five-point satisfaction scales get expressive faces.
  for (const f of fields) {
    const group = choices.get(f.id);
    if (!group || f.options.length !== 5 || !/만족|satisfaction/i.test(f.label+' '+f.id)) continue;
    const ranks = f.options.map(v => {
      const text = v.replace(/^[1-5][점.\s]*/, '').replaceAll(' ', '');
      return ['매우불만족','불만족','보통','만족','매우만족'].indexOf(text);
    });
    if (!['01234','43210'].includes(ranks.join(''))) continue;
    group.classList.add('rating');
    Array.from(group.children).forEach((button,i) => {
      const rank = ranks[i], svg = icon('check',32);
      const mouth = ['M7 17q5-7 10 0','M8 16q4-3 8 0','M8 15h8','M8 14q4 5 8 0','M7 13q5 9 10 0'][rank];
      const eyes = rank === 4 ? 'M6 10q1.5-3 3 0M15 10q1.5-3 3 0' : 'M8 9v1M16 9v1';
      svg.firstChild.setAttribute('d',eyes+mouth);
      svg.setAttribute('stroke-width',1.45);
      svg.classList.add('mood'+rank);
      button.prepend(svg);
    });
  }
  function show(result) {
    if (collecting) {
      if (result) {
        work.append(results, records);
        document.querySelector('header').append($('refresh'), $('tools'), $('file'));
      } else {
        $('tools').open = false;
        $('file').value = '';
        $('file').onchange = null;
        detached.append(results, records, $('refresh'), $('tools'), $('file'));
      }
    }
    editor.hidden = result;
    progress.hidden = result || submitted || !caption.textContent;
    results.hidden = !result;
    records.hidden = !result;
    start.setAttribute('aria-pressed', String(!result));
    review.setAttribute('aria-pressed', String(result));
    work.classList.toggle('view-results', result);
  }
  function change() {
    let answered = 0, total = 0, shown = 0;
    for (const f of fields) {
      const control = controls.get(f.id);
      if (control.disabled) continue;
      fieldBox(f).dataset.number = String(++shown).padStart(2, '0');
      if (!f.required) continue;
      total++;
      if (!unanswered(readValue(f))) answered++;
    }
    count.textContent = '총 ' + shown + '문항';
    progress.hidden = editor.hidden || !total;
    meter.max = total || 1;
    meter.value = answered;
    caption.textContent = total ? answered + ' / ' + total : '';
  }
  return {
    change, show,
    confirmSubmission() {
      $('heading').textContent = '응답을 제출했습니다.';
      start.textContent = '제출 완료';
      progress.hidden = count.hidden = $('entry').hidden = true;
      editor.append(node('p','QUICK DB에 저장됐습니다. 이 창을 닫아도 됩니다.'));
    },
    begin(row) {
      show(false);
      change();
      $('heading').textContent = row ? '응답 수정' : '설문 문항';
      if (!row) submit.replaceChildren('응답 제출하기',icon('arrow'));
      if (row) tabs.scrollIntoView({block:'nearest'});
    },
    render() {
      if (!collecting) review.textContent = (CONFIG.previewQuick ? '집계 예시 (' : '응답 결과 (') + rows.length.toLocaleString('ko-KR') + ')';
    }
  };
}
