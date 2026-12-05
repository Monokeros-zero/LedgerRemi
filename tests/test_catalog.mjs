import assert from 'node:assert/strict';
import test from 'node:test';
import {normalizeCatalog} from '../remi/static/catalog.js';

test('normalizes the response from a still-running legacy service', () => {
  const data = normalizeCatalog({divisions:['基本', '提升', '溢价'], categories:[{id:'food', division:'基本'}]});
  assert.deepEqual(data.divisions, ['基本', '提升', '溢价']);
  assert.equal(data.division_catalog.find(row => row.id === '提升').name, '提升');
  assert.equal(data.categories[0].default_division, '基本');
  assert.equal(data.catalogEditable, false);
});

test('preserves division settings and optional category defaults from the current service', () => {
  const divisions = [{id:'基本', name:'日常必需', color:'#223355', sort_order:20}];
  const icons = [{id:'basket', glyph:'🧺', label:'日用'}];
  const data = normalizeCatalog({schema_version:3, division_catalog:divisions, icons,
    categories:[{id:'no-default', icon:'basket', default_division:null}]});
  assert.equal(data.division_catalog, divisions);
  assert.equal(data.icons, icons);
  assert.equal(data.categories[0].icon, 'basket');
  assert.equal(data.categories[0].default_division, null);
  assert.deepEqual(data.divisions, ['基本']);
  assert.equal(data.catalogEditable, true);
});
