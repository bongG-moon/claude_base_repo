const store = (() => {
  function run(action, id, values) {
    return new Promise((resolve, reject) => {
      let reason = '이 브라우저의 저장 권한과 남은 용량을 확인하세요.';
      const fail = () => reject(new Error(reason));
      let open;
      try { open = indexedDB.open('work-app:' + CONFIG.name + ':' + location.pathname, 1); }
      catch { fail(); return; }
      open.onupgradeneeded = () => {
        open.result.createObjectStore('records', {keyPath: 'id', autoIncrement: true});
      };
      open.onerror = fail;
      open.onsuccess = () => {
        const db = open.result;
        try {
          const tx = db.transaction('records', action === 'list' ? 'readonly' : 'readwrite');
          const rows = tx.objectStore('records');
          let result;
          // Only a completed transaction confirms that the write was committed.
          tx.oncomplete = () => resolve(result);
          tx.onabort = fail;
          if (action === 'list') {
            const request = rows.getAll();
            request.onsuccess = () => {
              result = request.result.map(row => ({id: String(row.id), values: row.values}));
            };
          } else if (action === 'add') {
            rows.add({values});
          } else {
            const key = Number(id);
            if (!Number.isSafeInteger(key) || key < 1 || String(key) !== id) {
              reason = '항목 번호가 올바르지 않습니다. 목록을 다시 확인하세요.';
              tx.abort();
              return;
            }
            // Keep lookup and mutation atomic so a stale edit cannot resurrect a deleted row.
            const existing = rows.getKey(key);
            existing.onsuccess = () => {
              if (existing.result === undefined) {
                reason = '해당 항목이 없습니다. 목록을 다시 확인하세요.';
                tx.abort();
              } else if (action === 'update') rows.put({id: key, values});
              else rows.delete(key);
            };
          }
        } catch { fail(); }
        finally { db.close(); }
      };
    });
  }
  return {
    list: () => run('list'),
    add: values => run('add', null, values),
    update: (id, values) => run('update', id, values),
    remove: id => run('delete', id)
  };
})();
