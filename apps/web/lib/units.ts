/**
 * Units of measurement (same list as services/api/units.py). Every quantity of a product - stock, reorder level,
 * deliveries, batches, sales - is a whole number of that product's unit, so different units are never added up.
 */
export const UNITS = {
  piece: { label: 'Piece', one: 'piece', many: 'pieces' },
  pack: { label: 'Pack', one: 'pack', many: 'packs' },
  box: { label: 'Box', one: 'box', many: 'boxes' },
  kg: { label: 'Kg', one: 'kg', many: 'kg' },
  g: { label: 'Gram', one: 'g', many: 'g' },
  litre: { label: 'Litre', one: 'litre', many: 'litres' },
  ml: { label: 'Millilitre', one: 'ml', many: 'ml' },
  bottle: { label: 'Bottle', one: 'bottle', many: 'bottles' },
  packet: { label: 'Packet', one: 'packet', many: 'packets' },
  dozen: { label: 'Dozen', one: 'dozen', many: 'dozen' },
} as const;
export type Unit = keyof typeof UNITS;
export const DEFAULT_UNIT: Unit = 'piece';

const known = (u?: string | null): Unit => (u && u in UNITS ? (u as Unit) : DEFAULT_UNIT);

/** 'pack' / 'packs' for n. */
export function unitWord(unit: string | null | undefined, n = 2): string {
  const u = UNITS[known(unit)];
  return n === 1 ? u.one : u.many;
}

/** '8 packs', '1 pack', '5 kg', '2 litres'. */
export function qty(n: number, unit: string | null | undefined): string {
  return `${n.toLocaleString('en-IN')} ${unitWord(unit, n)}`;
}
