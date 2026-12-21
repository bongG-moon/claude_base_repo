// Inspect the original fields first. A pasted JSON document gets escaped in the HTML.
function checkCredentials(value) {
  if (value && typeof value === 'object') {
    for (const [key, field] of Object.entries(value)) {
      checkCredentials(typeof field === 'string' ? key + '=' + field : field);
    }
    return;
  }
  if (typeof value !== 'string') return;
  const credential = /-----BEGIN [\w ]*PRIVATE KEY|Bearer\s+[a-z0-9._~+/-]{6,}|(?:password|api[_-]?key|access[_-]?key(?:[_-]?id)?|secret[_-]?(?:access[_-]?)?key|access[_-]?token|quick_api_token|h-api-token)["']?\s*[:=]\s*["']?[^\s"',}]{3,}|(?:mongodb(?:\+srv)?|postgres(?:ql)?):\/\//i;
  if (credential.test(value.replace(/\\+(?=["'])/g, ''))) {
    throw new Error('앱 내용 또는 접근 명단에서 인증 정보로 보이는 값을 제거하세요.');
  }
}

function quickAccess(rules) {
  if (!rules || ![Object.prototype, null].includes(Object.getPrototypeOf(rules))
      || !Object.hasOwn(rules, 'login_required') || rules.login_required !== true) {
    throw new Error('공유 앱은 로그인이 필요합니다. 접근 범위를 확인하세요.');
  }
  const access = {login_required:true};
  const ambiguous = new Set(('테스트용 테스트 개인테스트 개인테스트용 개인용 나만 본인 개인 팀 부서 사용자 전체 모두 로그인전체 로그인사용자전체 ' +
    '로그인한사용자전체 모든사용자 전체공개 개인용테스트 테스트용도 test testing demo sample 예시 샘플 시험용 연습용 확인한팀명 팀명 부서명 사번 empno').split(' '));
  for (const key of Object.keys(rules)) {
    if (key === 'login_required') continue;
    const list = rules[key];
    if (!['allowed_users', 'allowed_teams', 'allowed_departments'].includes(key)
        || !Array.isArray(list) || !list.length) {
      throw new Error('접근 대상의 종류와 목록을 확인하세요.');
    }
    const entries = [...new Set(list)];
    if (entries.some(s => typeof s !== 'string' || !s || s.trim() !== s || [...s].length > 100
        || /[\x00-\x1f*?<>,]/.test(s))) {
      throw new Error('접근 대상은 빈 값이나 와일드카드 없이 정확히 입력하세요.');
    }
    entries.forEach(checkCredentials);
    if (entries.some(s => {
      const label = s.toLowerCase().replace(/[\s._-]/g,'');
      return !label || ambiguous.has(label);
    })) {
      throw new Error('테스트용, 개인 테스트 같은 목적은 접근 대상이 아닙니다. 실제 조직명이나 사번을 확인하세요.');
    }
    if (key === 'allowed_users' && entries.some(s => !/^[A-Za-z0-9._-]+$/.test(s) || !/\d/.test(s))) {
      throw new Error('이름 대신 사번을 정확하게 입력하세요. 앞자리 0도 유지하세요.');
    }
    access[key] = entries;
  }
  return access;
}

function quickCrc32(bytes) {
  if (!quickCrc32.table) {
    quickCrc32.table = Uint32Array.from({length:256}, (_, n) => {
      for (let bit = 0; bit < 8; bit++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
      return n;
    });
  }
  let crc = -1;
  for (const byte of bytes) crc = quickCrc32.table[(crc ^ byte) & 255] ^ (crc >>> 8);
  return ~crc >>> 0;
}

// Re-read only the exact two-entry ZIP STORE format emitted below. Check the
// directory and local records independently before allowing a download.
function verifyQuickZip(bytes, expected) {
  const data = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const text = new TextDecoder('utf-8', {fatal:true});
  const u16 = at => data.getUint16(at, true), u32 = at => data.getUint32(at, true);
  const check = ok => { if (!ok) throw new Error('ZIP 파일 구성 또는 접근 권한을 확인하지 못해 다운로드를 중단했습니다.'); };
  const end = bytes.length - 22;
  check(end >= 0 && u32(end) === 0x06054b50 && !u32(end + 4) && !u16(end + 20));
  check(u16(end + 8) === 2 && u16(end + 10) === 2);
  let entry = u32(end + 16), local = 0;
  const directoryStart = entry;
  check(entry + u32(end + 12) === end);
  for (const name of ['index.html','quick-access.json']) {
    check(entry + 46 <= end && u32(entry) === 0x02014b50 && u32(entry + 42) === local);
    check(!u32(entry + 30) && !u16(entry + 34) && u16(entry + 28) === name.length);
    check(text.decode(bytes.subarray(entry + 46,entry + 46 + name.length)) === name);
    check(local + 30 <= directoryStart && u32(local) === 0x04034b50 && !u16(local + 28));
    check(u16(local + 26) === name.length && text.decode(bytes.subarray(local + 30, local + 30 + name.length)) === name);
    const start = local + 30 + name.length, size = u32(local + 18);
    check(size > 0 && start + size <= directoryStart && size === u32(local + 22));
    check(size === u32(entry + 20) && size === u32(entry + 24));
    check(u32(entry + 8) === 0x800 && u32(local + 6) === 0x800);
    const body = bytes.subarray(start, start + size), crc = quickCrc32(body);
    check(crc === u32(local + 14) && crc === u32(entry + 16));
    if (name === 'quick-access.json') {
      const policy = text.decode(body);
      check(policy === JSON.stringify(expected,null,2) && JSON.parse(policy).login_required === true);
    }
    local = start + size;
    entry += 46 + name.length;
  }
  check(local === directoryStart && entry === end);
}

// No output path or executable code comes from the access list.
function quickUploadZip(page, rules) {
  if (typeof page !== 'string' || !page.trim()) throw new Error('앱 화면을 먼저 완성해 주세요.');
  checkCredentials(page);
  const access = quickAccess(rules);
  const policy = JSON.stringify(access, null, 2);
  const utf8 = new TextEncoder();
  const files = [
    ['index.html', utf8.encode(page)],
    ['quick-access.json', utf8.encode(policy)]
  ];
  const size = files[0][1].length + files[1][1].length;
  if (size > 30_000_000) throw new Error('QUICK 정적 파일 전체 한도 30MB를 초과했습니다.');
  if (size > 10_000_000) throw new Error('28일간 사용할 수 있도록 앱 파일을 10MB 이하로 줄여 주세요.');

  // ZIP STORE, little-endian, fixed DOS timestamp (1980-01-01). CRC covers the UTF-8 bytes.
  const parts = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const [name, body] of files) {
    const filename = utf8.encode(name);
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true);
    local.setUint16(4, 20, true);
    local.setUint16(6, 0x800, true);
    local.setUint16(12, 0x21, true);
    local.setUint32(14, quickCrc32(body), true);
    local.setUint32(18, body.length, true);
    local.setUint32(22, body.length, true);
    local.setUint16(26, filename.length, true);
    parts.push(local, filename, body);

    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    new Uint8Array(entry.buffer).set(new Uint8Array(local.buffer, 4), 6);
    entry.setUint32(42, offset, true);
    directory.push(entry, filename);
    offset += local.byteLength + filename.length + body.length;
    directorySize += entry.byteLength + filename.length;
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  const bytes = new Uint8Array(offset + directorySize + end.byteLength);
  let at = 0;
  for (const part of [...parts, ...directory, end]) {
    bytes.set(new Uint8Array(part.buffer,part.byteOffset,part.byteLength),at);
    at += part.byteLength;
  }
  verifyQuickZip(bytes,access);
  return new Blob([bytes], {type:'application/zip'});
}
