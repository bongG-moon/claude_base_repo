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
  const names = $('allowNames'), ack = $('ackScope'), owner = $('ownerIncluded');
  const labels = {allowed_users:'허용할 사번', allowed_teams:'공식 팀 이름 (DEPT_NAME_KOR)', allowed_departments:'하위 팀까지 포함할 상위 부서 이름'};
  let config;
  function resetFeedback() {
    $('shareError').hidden = $('shareDone').hidden = true;
  }
  function chooseScope() {
    owner.checked = ack.checked = false;
    const label = labels[scope.value];
    names.disabled = owner.disabled = !label;
    names.required = owner.required = !!label;
    names.value = '';
    $('allowList').hidden = $('ownerCheck').hidden = !label;
    $('allowCaption').textContent = label || '';
    $('scopeInfo').textContent = scope.value === 'login'
      ? '팀 밖에서도 로그인한 사용자라면 누구나 앱을 열 수 있습니다.'
      : label ? '제작기에서 소속이나 조직명은 확인할 수 없습니다. 소유자도 명단에 없으면 접근이 거절될 수 있습니다.'
        : '소유자를 포함해 앱을 열 수 있는 범위를 직접 선택하세요.';
    resetFeedback();
  }
  scope.addEventListener('change', chooseScope);
  names.addEventListener('input', () => { owner.checked = ack.checked = false; resetFeedback(); });
  owner.addEventListener('change', resetFeedback);
  ack.addEventListener('change', resetFeedback);
  $('closeShare').onclick = () => dialog.close();
  $('ownerMarker').onclick = () => saveFile('work-app-owner.txt', new Blob(['work-app-owner-v1'], {type:'text/plain;charset=utf-8'}));
  form.addEventListener('submit', event => {
    event.preventDefault();
    resetFeedback();
    try {
      if (!scope.value || !ack.checked) throw new Error('공유 대상과 기록 범위를 확인하세요.');
      const rules = {login_required:true};
      if (scope.value !== 'login') {
        if (!owner.checked) throw new Error('소유자도 허용 대상에 포함되는지 확인하세요.');
        rules[scope.value] = names.value.split(',').map(s=>s.trim());
      }
      const access = quickAccess(rules);
      const page = renderApp(bundle, font, config, false);
      const zip = quickUploadZip(page, access);
      saveFile('upload.zip', zip);
      const size = new TextEncoder().encode(page).length + new TextEncoder().encode(JSON.stringify(access,null,2)).length;
      const days = size <= 1000000 ? 365 : 28;
      $('shareDone').textContent = '검증한 upload.zip만 QUICK에 올리세요. 사용자 총 30MB 중 남은 용량도 확인하세요. '
        + '앱 파일은 약 '+days+'일, DB 기록은 최대 28일입니다. '
        + (config.kind === 'survey' ? '소유자 확인용 TXT는 앱에 올리지 말고 본인 Secrets에서 설정하세요. ' : '')
        + (scope.value==='login' ? '로그인 전후 접속을 확인한 뒤 주소를 공유하세요.' : '로그인 전, 허용 대상과 미허용 대상의 접속을 확인하세요.');
      $('shareDone').hidden = false;
      $('shareDone').scrollIntoView({block:'nearest'});
    } catch (err) {
      $('shareError').textContent = err.message;
      $('shareError').hidden = false;
      $('shareError').scrollIntoView({block:'nearest'});
    }
  });
  return cfg => {
    config = cfg;
    form.reset();
    chooseScope();
    const survey = cfg.kind === 'survey';
    $('shareHelp').open = false;
    $('noSecrets').hidden = survey;
    $('ownerSetup').hidden = !survey;
    $('ownerSetup').open = survey;
    $('scopeWarning').textContent = survey
      ? '소유자 확인은 결과 화면에만 적용됩니다. QUICK DB 자체의 열람과 변경을 막지 않습니다. 원문을 관리자에게만 공개해야 하면 서버 권한을 검사하는 사내 API가 필요합니다.'
      : '앱 접근 설정은 기록별 권한을 제한하지 않습니다. 참여자 모두가 기록을 보고 수정하거나 삭제할 수 있습니다. 개인별 권한이 필요하면 승인된 사내 API를 사용하세요.';
    $('ackText').textContent = survey
      ? '민감한 정보가 없고 참여자 간 DB 접근 제한이 필요 없는 설문입니다.'
      : '모든 참여자가 함께 읽고 수정해도 되는 비민감 자료입니다.';
    dialog.showModal();
    dialog.scrollTop = 0;
  };
}
