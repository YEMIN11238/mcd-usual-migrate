import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { getCase, getResults, readState, summary } from '../web/model.mjs';

const data = JSON.parse(readFileSync(new URL('../web/data.json', import.meta.url), 'utf8'));

test('strict cross-store case shows a stop, never a zero-price offer', () => {
  const rows = getResults(data, readState(data));
  assert.equal(rows[0].status, 'exact');
  assert.equal(rows[0].best.price_fen, 3700);
  assert.equal(rows[1].status, 'blocked');
  assert.equal(rows[1].best, null);
});

test('permission unlocks the actual replacement while preserving the original first', () => {
  const rows = getResults(data, readState(data, '?allow=1'));
  assert.equal(rows[0].status, 'exact');
  assert.equal(rows[0].best.price_fen, 3700);
  assert.equal(rows[1].status, 'changed');
  assert.equal(rows[1].best.price_fen, 3600);
  assert.equal(rows[1].best.changes.length, 1);
});

test('a lower budget keeps exact quotes visible as over-budget', () => {
  const strict = getResults(data, readState(data, '?case=original&budget=35'));
  assert.ok(strict.every(row => row.status === 'over'));
  const flexible = getResults(data, readState(data, '?case=original&budget=35&allow=1'));
  assert.ok(flexible.every(row => row.status === 'changed' && row.best.price_fen === 3450));
});

test('unrecognized case and invalid budgets use safe recorded defaults', () => {
  assert.equal(getCase(data, 'unknown').id, 'difference');
  for (const budget of ['NaN', 'Infinity', '-1', '0', '100', '']) {
    assert.equal(readState(data, `?case=unknown&budget=${budget}`).budgetFen, 4500);
  }
  assert.equal(readState(data, '?budget=35.21').budgetFen, 3500);
  assert.equal(readState(data, '?allow=true').allow, false);
});

test('share summary contains date, changes, over-budget status and no-order boundary', () => {
  const text = summary(data, readState(data, '?allow=1&budget=35'));
  for (const required of ['2026-10-20', '非实时', '大薯条', '超出', '¥36.00', '不下单']) assert.ok(text.includes(required));
});

test('changing a view never changes captured prices or reports', () => {
  const before = JSON.stringify(data);
  getResults(data, readState(data, '?case=original&allow=1&budget=20'));
  getResults(data, readState(data, '?allow=1'));
  assert.equal(JSON.stringify(data), before);
  assert.equal(data.mode, 'recorded');
});
