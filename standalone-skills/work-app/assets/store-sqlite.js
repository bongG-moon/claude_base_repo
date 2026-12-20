const store = (() => {
  async function request(method, id, values) {
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(location.origin)) {
      throw new Error('SQLite 앱은 로컬 실행기로 열어 주세요.');
    }
    if (id !== null && !/^[0-9a-f]{32}$/.test(id)) throw new Error('잘못된 항목 번호입니다.');
    let response, data;
    try {
      response = await fetch('/api/records' + (id === null ? '' : '/' + id), {
        method, mode: 'same-origin', cache: 'no-store', redirect: 'error',
        headers: {'Content-Type': 'application/json'},
        body: values === undefined ? undefined : JSON.stringify({values})
      });
      data = await response.json();
    } catch {
      throw new Error('로컬 실행기 연결을 확인하고 재시도 전에 목록을 새로 고치세요.');
    }
    if (!response.ok || data?.error) {
      if (response.status === 404) throw new Error('해당 항목이 없습니다. 목록을 다시 확인하세요.');
      if (response.status === 413) throw new Error('입력 내용이 너무 큽니다. 분량을 줄여 주세요.');
      throw new Error('로컬 데이터 처리에 실패했습니다. 입력과 저장 상태를 확인하세요.');
    }
    const record = row => row && typeof row.id === 'string' && /^[0-9a-f]{32}$/.test(row.id)
      && row.values && typeof row.values === 'object' && !Array.isArray(row.values);
    const valid = method === 'GET' ? Array.isArray(data) && data.every(record)
      : method === 'DELETE' ? data?.ok === true : record(data);
    if (!valid) throw new Error('로컬 응답을 확인할 수 없습니다. 목록을 다시 확인하세요.');
    if (method === 'GET') return data;
  }
  return {
    list: () => request('GET', null),
    add: values => request('POST', null, values),
    update: (id, values) => request('PUT', id, values),
    remove: id => request('DELETE', id)
  };
})();
