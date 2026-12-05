const legacyColors = new Map([
  ['基本', '#2e7655'],
  ['提升', '#78a875'],
  ['溢价', '#bc8e51'],
]);

export const UNASSIGNED_DIVISION = '__unassigned__';

export function normalizeCatalog(payload) {
  const hasDivisions = Array.isArray(payload.division_catalog);
  const hasIcons = Array.isArray(payload.icons);
  const legacyIds = Array.isArray(payload.divisions) ? payload.divisions : [];
  const divisions = hasDivisions ? payload.division_catalog : legacyIds.map((id, index) => ({
    id, name:id, color:legacyColors.get(id) || '#2e7655', sort_order:(index + 1) * 10,
  }));
  const categories = (Array.isArray(payload.categories) ? payload.categories : []).map(row => ({
    ...row, default_division: 'default_division' in row ? row.default_division : row.division,
  }));
  return {
    ...payload,
    categories,
    division_catalog: divisions,
    divisions: divisions.map(item => item.id),
    icons: hasIcons ? payload.icons : [],
    catalogEditable: payload.schema_version >= 3 && hasDivisions && hasIcons,
  };
}
