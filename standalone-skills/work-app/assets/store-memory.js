const store = (() => {
  const rows = new Map();
  let next = 1;
  function requireRow(id) {
    if (!rows.has(id)) throw new Error('해당 항목이 없습니다. 목록을 다시 확인하세요.');
  }
  return {
    async list() { return Array.from(rows, ([id, values]) => ({id, values: {...values}})); },
    async add(values) { rows.set(String(next++), {...values}); },
    async update(id, values) { requireRow(id); rows.set(id, {...values}); },
    async remove(id) { requireRow(id); rows.delete(id); }
  };
})();
