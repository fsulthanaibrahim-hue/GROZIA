/** Product codes (barcodes / QR codes) and the scan lookup. The API decides what a code identifies; these types
 *  mirror GET /api/codes/lookup and GET /api/products/{id}/detail. */
import type { Product } from '@/lib/billing';

export type Symbology = 'ean13' | 'ean8' | 'upca' | 'code128' | 'qr';

export type ProductCode = {
  id: number; code: string; kind: 'barcode' | 'qr'; symbology: Symbology; symbology_label: string; is_primary: boolean;
  is_active: boolean; generated: boolean; batch_id: number | null; batch_ref: string | null; created_at: string;
  created_by: string | null; disabled_at: string | null; disabled_by: string | null; disable_reason: string | null;
  label?: string | null; updated_at?: string | null; updated_by?: string | null;
};

/** GET /api/product-codes/{id}: the code, what it identifies, and its history (from the audit log). */
export type CodeDetail = {
  code: ProductCode; product: ProductInfo; batch: BatchInfo | null; can_manage: boolean; can_move: boolean;
  history: { id: number; action: string; by: string; role: string | null; at: string | null; details: string | null;
             old: Record<string, unknown> | null; new: Record<string, unknown> | null; reason: string | null }[];
};

export const kindLabel = (k: 'barcode' | 'qr') => (k === 'qr' ? 'QR code' : 'Barcode');
/** in a sentence: "QR code" keeps its capitals, "barcode" does not */
export const kindWord = (k: 'barcode' | 'qr') => (k === 'qr' ? 'QR code' : 'barcode');

export type BatchInfo = {
  id: number; batch_ref: string; batch_number: string; manufactured_on: string | null; expires_on: string | null;
  days_to_expiry: number | null; received_quantity: number; remaining_quantity: number; received_on: string;
  status: string; status_label: string; unit_cost: number | null; supplier_reference: string | null; sellable?: boolean;
  codes?: ProductCode[];
  location_id?: number; location?: 'Store' | 'Godown';
};

/** units on hand per location, kept apart (the Store's are what billing sells) */
export type StockByLocation = { store: number | null; godown: number; store_unbatched: number; godown_unbatched: number };

export type ProductInfo = Product & {
  product_ref: string; category: string; cost_price: number | null; stock_quantity: number | null; reorder_level: number | null;
  stock_status: string; is_active: boolean; gst_rate: number | null;
};

export type ExpirySummary = {
  next_expiry: string | null; expiry_status: string; batches_in_stock: number; units_in_batches: number;
  units_expired: number; units_expiring_7_days: number;
};

export type Lookup = {
  match: 'product' | 'batch'; code: ProductCode | null; product: ProductInfo; batch: BatchInfo | null;
  expiry: ExpirySummary; unbatched_units: number; can_manage: boolean; stock?: StockByLocation;
};

export type ProductDetail = {
  product: ProductInfo; codes: ProductCode[]; batches: BatchInfo[]; unbatched_units: number; expiry: ExpirySummary;
  can_manage: boolean; as_of: string; stock?: StockByLocation;
};

/** EAN / UPC check digit (same rule as the API, which checks again). */
export function checkDigit(body: string): number {
  let total = 0;
  [...body].reverse().forEach((d, i) => { total += Number(d) * (i % 2 === 0 ? 3 : 1); });
  return (10 - (total % 10)) % 10;
}

/** A hint while typing: "" when fine, else why the API would refuse it. */
export function barcodeHint(code: string): string {
  const c = code.trim();
  if (!c) return '';
  if (/^\d+$/.test(c) && [8, 12, 13].includes(c.length) && checkDigit(c.slice(0, -1)) !== Number(c.slice(-1))) {
    return `The last digit should be ${checkDigit(c.slice(0, -1))} for a valid ${c.length === 13 ? 'EAN-13' : c.length === 8 ? 'EAN-8' : 'UPC-A'}.`;
  }
  return '';
}

/** JsBarcode format name for a symbology. */
export const JS_FORMAT: Record<Exclude<Symbology, 'qr'>, string> = { ean13: 'EAN13', ean8: 'EAN8', upca: 'UPC', code128: 'CODE128' };

/** GET /api/product-codes/check: can this code be added? (the same rule the save applies) */
export type CodeCheck = {
  free: boolean;
  same_product: boolean;
  owner: { id: number; name: string; product_ref: string } | null;
  existing: { id: number; code: string; kind: 'barcode' | 'qr'; batch_id: number | null } | null;
};

export async function checkCode(code: string, kind: 'barcode' | 'qr', productId?: number | null): Promise<CodeCheck | null> {
  const c = code.trim();
  if (!c) return null;
  const q = new URLSearchParams({ code: c, kind });
  if (productId) q.set('product_id', String(productId));
  const r = await fetch(`/api/product-codes/check?${q}`, { credentials: 'include' }).catch(() => null);
  return r && r.ok ? ((await r.json()) as CodeCheck) : null;
}
