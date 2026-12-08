/** Types for the two-location Inventory views (GET /api/inventory/overview, /locations/{store|godown}, /movements,
 * /expiry-plan). Figures always come from the server; nothing here is calculated from samples. */

export type Loc = 'store' | 'godown';
export const LOC_NAME: Record<Loc, string> = { store: 'Store', godown: 'Godown' };

export type Bucket = 'expired' | 'expiring_today' | 'expiring_7' | 'expiring_30' | 'valid' | 'no_expiry';
export const BUCKETS: [Bucket, string][] = [
  ['expired', 'Expired'], ['expiring_today', 'Expires today'], ['expiring_7', 'Expiring in 7 days'],
  ['expiring_30', 'Expiring in 30 days'], ['valid', 'Valid'], ['no_expiry', 'No expiry date'],
];
export const BUCKET_TONE: Record<Bucket, 'bad' | 'warn' | 'info' | 'good' | 'neutral'> = {
  expired: 'bad', expiring_today: 'bad', expiring_7: 'warn', expiring_30: 'info', valid: 'good', no_expiry: 'neutral',
};

export type LocBatch = {
  id: number; batch_number: string; location: string; remaining_quantity: number; received_quantity: number;
  manufactured_on: string | null; expires_on: string | null; days_to_expiry: number | null;
  bucket: Bucket; bucket_label: string; unit_cost?: number | null; received_on: string; stock_value?: number | null;
};

export type LocItem = {
  id: number; name: string; category: string; barcode: string | null; image_url: string | null; unit: string;
  quantity: number | null; reorder_level: number | null; stock_status: 'ok' | 'low' | 'out' | 'not_recorded';
  price: number; gst_rate: number | null; other_location_quantity: number | null;
  batches: LocBatch[]; batch_count: number; unbatched_units: number; next_batch: LocBatch | null; last_batch: LocBatch | null;
  last_received_at: string | null; purchase_cost?: number | null; stock_value?: number; units_without_cost?: number;
  cost_range?: { min: number; max: number } | null; unbatched_cost?: number | null; batches_without_cost?: number;
};
/** the whole location's value at cost (every active product held there), sent with the list for staff */
export type LocTotals = { stock_value: number; units_without_cost: number; products_without_cost: number; products_valued: number };

export type UnitTotal = { unit: string; quantity: number; products: number };
export type BucketCount = { batches: number; store: number; godown: number };
export type Overview = {
  active_products: number;
  store: { units: UnitTotal[]; products: number; status: Record<'ok' | 'low' | 'out' | 'not_recorded', number> };
  godown: { units: UnitTotal[]; products: number };
  low_stock: number; out_of_stock: number; restock_from_godown: number;
  expired_batches: BucketCount; expiring_today: BucketCount; expiring_7: BucketCount; expiring_30: BucketCount;
  pending_transfers: { total: number; pending_approval: number; approved: number; in_transit: number };
  soon_days: number;
  valuation: { store: Valued; godown: Valued; in_transit: number; total: number };
  in_transit: { units: UnitTotal[]; transfers: number };
  unusable: { expired_units: { store: number; godown: number }; pending_damage_units: { store: number; godown: number } };
};
export type Valued = { value: number; units_without_cost: number };

export type MovementRow = {
  id: number; type: string; label: string; product: { id: number; name: string; unit: string };
  batches: string[]; from: string; to: string; location: string; change: number; quantity_before: number; quantity_after: number;
  reason: string | null; reference: string | null; bill_id: number | null;
  transfer: { id: number; ref: string; status: string } | null; by: string | null; created_at: string;
};

export type Advice = { action: 'write_off' | 'sell_first' | 'move_to_store' | 'keep' | 'none'; label: string; text: string };
export type PlanRow = LocBatch & {
  location_code: Loc;
  product: { id: number; name: string; unit: string; barcode: string | null; image_url: string | null; store_quantity: number | null; reorder_level: number | null };
  advice: Advice;
};

/** "3 kg · 12 pieces": per-unit totals, never one mixed number. */
export function unitTotals(units: UnitTotal[], fmt: (n: number, unit: string) => string): string {
  return units.length ? units.map(u => fmt(u.quantity, u.unit)).join(' · ') : 'Nothing';
}
