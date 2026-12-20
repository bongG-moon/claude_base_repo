// Build exactly two root entries. No output path or executable code comes from the access list.
function quickUploadZip(page, rules) {
  if (typeof page !== 'string' || !page.trim()) throw new Error('앱 화면을 먼저 완성해 주세요.');
  if (!rules || ![Object.prototype, null].includes(Object.getPrototypeOf(rules))
      || !Object.hasOwn(rules, 'login_required') || rules.login_required !== true) {
    throw new Error('공유 앱은 로그인이 필요합니다. 접근 범위를 확인하세요.');
  }
  const access = {login_required:true};
  for (const key of Object.keys(rules)) {
    if (key === 'login_required') continue;
    const list = rules[key];
    if (!['allowed_users', 'allowed_teams', 'allowed_departments'].includes(key)
        || !Array.isArray(list) || !list.length) {
      throw new Error('접근 대상의 종류와 목록을 확인하세요.');
    }
    const entries = [...new Set(list)];
    if (entries.some(s => typeof s !== 'string' || !s || s.trim() !== s || [...s].length > 100
        || /[\x00-\x1f*?<>]/.test(s))) {
      throw new Error('접근 대상은 빈 값이나 와일드카드 없이 정확히 입력하세요.');
    }
    access[key] = entries;
  }
  const policy = JSON.stringify(access, null, 2);
  const credential = /-----BEGIN [\w ]*PRIVATE KEY|Bearer\s+[a-z0-9._~-]{6,}|(?:password|api[_-]?key|secret[_-]?key|access[_-]?token|quick_api_token|h-api-token)["']?\s*[:=]\s*["']?[^\s"',}]{3,}|(?:mongodb(?:\+srv)?|postgres(?:ql)?):\/\//i;
  if (credential.test(page) || credential.test(policy)) {
    throw new Error('앱 내용 또는 접근 명단에서 인증 정보로 보이는 값을 제거하세요.');
  }
  const utf8 = new TextEncoder();
  const files = [
    ['index.html', utf8.encode(page)],
    ['quick-access.json', utf8.encode(policy)]
  ];
  const size = files[0][1].length + files[1][1].length;
  if (size > 30_000_000) throw new Error('QUICK 정적 파일 전체 한도 30MB를 초과했습니다.');
  if (size > 10_000_000) throw new Error('28일간 사용할 수 있도록 앱 파일을 10MB 이하로 줄여 주세요.');

  // ZIP STORE, little-endian, fixed DOS timestamp (1980-01-01). CRC covers the UTF-8 bytes.
  const table = new Uint32Array(256);
  for (let i = 0; i < table.length; i++) {
    let n = i;
    for (let bit = 0; bit < 8; bit++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
    table[i] = n;
  }
  const parts = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const [name, body] of files) {
    const filename = utf8.encode(name);
    let crc = -1;
    for (const byte of body) crc = table[(crc ^ byte) & 255] ^ (crc >>> 8);
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true);
    local.setUint16(4, 20, true);
    local.setUint16(6, 0x800, true);
    local.setUint16(12, 0x21, true);
    local.setUint32(14, ~crc, true);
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
  return new Blob([...parts, ...directory, end], {type:'application/zip'});
}
