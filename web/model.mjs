export function money(fen) {
  return `¥${(fen / 100).toFixed(2)}`;
}

export function getCase(data, id) {
  return data.cases.find(item => item.id === id) || data.cases[0];
}

export function readState(data, search = '') {
  const params = new URLSearchParams(search);
  const item = getCase(data, params.get('case'));
  const supplied = params.get('budget');
  const parsed = Number(supplied);
  const budget = supplied !== null && Number.isFinite(parsed) && parsed >= 20 && parsed <= 60
    ? Math.round(parsed * 2) / 2 : item.budget_yuan;
  return { caseId: item.id, allow: params.get('allow') === '1', budgetFen: Math.round(budget * 100) };
}

export function getResults(data, state) {
  const item = getCase(data, state.caseId);
  const report = item.reports[state.allow ? 'flexible' : 'strict'];
  return report.stores.map(store => {
    const plans = report.plans.filter(plan => plan.store_code === store.store_code)
      .map(plan => ({ ...plan, inBudget: plan.price_fen <= state.budgetFen }))
      .sort((a, b) => Number(b.inBudget) - Number(a.inBudget) || a.changes.length - b.changes.length || a.price_fen - b.price_fen);
    const best = plans[0] || null;
    return { ...store, plans, best, status: !best ? 'blocked' : !best.inBudget ? 'over' : best.changes.length ? 'changed' : 'exact' };
  });
}

export function summary(data, state) {
  const item = getCase(data, state.caseId);
  const rows = getResults(data, state);
  return [
    `麦麦老样子迁移助手｜${item.title}`,
    `历史实测：${item.date}，非实时。金额上限 ${money(state.budgetFen)}。`,
    state.allow ? item.toggle_label : '坚持原餐单，不允许替换小食。',
    ...rows.map(row => `${row.store_name}：${row.best ? `${money(row.best.price_fen)}${row.best.changes.length ? `，${row.best.changes.join('；')}` : '，原要求参数均保留'}${row.status === 'over' ? '（超出所选上限）' : ''}` : '当前记录无法保留必须项，未报价'}`),
    '报价不证明实际履约，当前购买需重新查询；本演示不下单。'
  ].join('\n');
}
