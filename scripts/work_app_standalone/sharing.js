function saveFile(filename, file) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

// The producer runs under connect-src 'none'. It never contacts QUICK or opens any responses.
function quickSharing(bundle, font) {
  const $ = id => document.getElementById(id);
  const dialog = $('sharing'), form = $('shareForm'), scope = $('scope');
  const names = $('allowNames'), ack = $('ackScope');
  const labels = {allowed_users:'허용할 사번', allowed_teams:'정확한 팀 이름', allowed_departments:'상위 부서 이름'};
  let config;
  function resetFeedback() {
    $('shareError').hidden = $('shareDone').hidden = true;
  }
  function chooseScope() {
    ack.checked = false;
    const label = labels[scope.value];
    names.disabled = !label;
    names.required = !!label;
    names.value = '';
    $('allowList').hidden = !label;
    $('allowCaption').textContent = label || '';
    $('scopeInfo').textContent = scope.value === 'login'
      ? '로그인한 사용자라면 소속에 관계없이 앱을 열 수 있습니다.'
      : '소유자도 앱을 열 수 있도록 공유 대상에 포함하세요.';
    resetFeedback();
  }
  scope.addEventListener('change', chooseScope);
  names.addEventListener('input', () => { ack.checked = false; resetFeedback(); });
  ack.addEventListener('change', resetFeedback);
  $('closeShare').onclick = () => dialog.close();
  $('ownerMarker').onclick = () => saveFile('work-app-owner.txt', new Blob(['work-app-owner-v1'], {type:'text/plain;charset=utf-8'}));
  form.addEventListener('submit', event => {
    event.preventDefault();
    resetFeedback();
    try {
      if (!scope.value || !ack.checked) throw new Error('공유 대상과 기록 범위를 확인하세요.');
      const access = {login_required:true};
      if (scope.value !== 'login') access[scope.value] = names.value.split(',').map(s=>s.trim());
      const page = renderApp(bundle, font, config, false);
      const zip = quickUploadZip(page, access);
      saveFile('upload.zip', zip);
      const size = new TextEncoder().encode(page).length + new TextEncoder().encode(JSON.stringify(access,null,2)).length;
      const days = size <= 1000000 ? 365 : 28;
      $('shareDone').textContent = 'upload.zip만 QUICK에 새 앱 이름으로 올린 뒤 발급된 주소를 공유하세요. '
        + '앱 파일은 약 '+days+'일, 기록은 최대 28일입니다. '
        + (config.kind === 'survey' ? '소유자 확인용 TXT는 앱에 올리지 말고 본인 Secrets에서 설정하세요. ' : '')
        + '공유 전 허용 대상과 미허용 대상의 접속을 각각 확인하세요.';
      $('shareDone').hidden = false;
      $('shareDone').scrollIntoView({block:'nearest'});
    } catch (err) {
      $('shareError').textContent = err.message;
      $('shareError').hidden = false;
    }
  });
  return cfg => {
    config = cfg;
    form.reset();
    chooseScope();
    const survey = cfg.kind === 'survey';
    $('ownerSetup').hidden = !survey;
    $('ownerSetup').open = survey;
    $('scopeWarning').textContent = survey
      ? '소유자 확인은 결과 화면에만 적용됩니다. QUICK DB 자체의 열람과 변경을 막지 않습니다. 원문을 관리자에게만 공개해야 하면 서버 권한을 검사하는 사내 API가 필요합니다.'
      : '참여자가 다른 사람의 기록을 보고 수정하거나 삭제할 수 있습니다. 개인별 권한이 필요하면 별도 사내 API를 사용하세요.';
    $('ackText').textContent = survey
      ? '민감한 정보가 없고 참여자 간 DB 접근 제한이 필요 없는 설문입니다.'
      : '모든 참여자가 함께 읽고 수정해도 되는 비민감 자료입니다.';
    dialog.showModal();
    dialog.scrollTop = 0;
  };
}
