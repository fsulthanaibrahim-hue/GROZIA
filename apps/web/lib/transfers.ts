/** Stock transfers between the Store and the Godown (API: /api/transfers, logic in services/api/app/services/transfers.py). */

export type TransferStatus = 'pending_approval' | 'approved' | 'rejected' | 'in_transit' | 'received' | 'partially_received' | 'cancelled';
export type LocationCode = 'store' | 'godown';

export type TransferLine = {
  id: number; product_id: number; name: string; unit: string; image_url: string | null;
  requested: number; approved: number | null; dispatched: number | null;
  received: number | null; damaged: number | null; missing: number | null; note: string | null;
  batches?: { batch_number: string | null; expires_on: string | null; quantity: number; received: number | null }[];
  available_at_source?: number | null;
  requested_batch?: { id: number; batch_number: string; expires_on: string | null } | null;
  /** the ledger entries this transfer wrote: stock on each side before and after */
  stock_moves?: { location: string; type: string; before: number; after: number; change: number; at: string | null }[];
};

export type Transfer = {
  id: number; ref: string; status: TransferStatus; status_label: string;
  from: { id: number; name: string }; to: { id: number; name: string };
  reason: string; notes: string | null;
  requested_by: string | null; requested_at: string;
  decided_by: string | null; decided_at: string | null; decision_note: string | null;
  dispatched_by: string | null; dispatched_at: string | null; dispatch_note: string | null;
  received_by: string | null; received_at: string | null; receive_note: string | null;
  cancelled_by: string | null; cancelled_at: string | null; cancel_reason: string | null;
  has_discrepancy: boolean;
  totals: Record<'requested' | 'approved' | 'dispatched' | 'received' | 'damaged' | 'missing', number>;
  items: TransferLine[];
  history?: { action: string; by: string; at: string | null; reason: string | null }[];
  can?: { approve: boolean; dispatch: boolean; receive: boolean; cancel: boolean };
};

export type LocationProduct = {
  id: number; name: string; category: string; unit: string; image_url: string | null; reorder_level: number | null;
  store: number | null; godown: number;
};

export const STATUS_STYLE: Record<TransferStatus, string> = {
  pending_approval: 'bg-warn-soft text-warn-strong',
  approved: 'bg-info-soft text-info-strong',
  in_transit: 'bg-info-soft text-info-strong',
  received: 'bg-success-soft text-success-strong',
  partially_received: 'bg-danger-soft text-danger-strong',
  rejected: 'bg-mist text-ink/70',
  cancelled: 'bg-mist text-ink/70',
};

/** status filter tabs on the list: "open" = still needs someone (pending approval, to dispatch, in transit) */
export const FILTERS: [string, string][] = [
  ['open', 'Open'], ['pending_approval', 'Pending approval'], ['approved', 'Approved · to dispatch'], ['in_transit', 'In transit'],
  ['received', 'Received'], ['partially_received', 'With discrepancy'], ['rejected', 'Rejected'], ['cancelled', 'Cancelled'], ['', 'All'],
];

export const ACTION_LABEL: Record<string, string> = {
  TRANSFER_REQUEST: 'Requested', TRANSFER_APPROVE: 'Approved by the Owner', TRANSFER_REJECT: 'Rejected by the Owner',
  TRANSFER_DISPATCH: 'Dispatched', TRANSFER_RECEIVE: 'Received', TRANSFER_CANCEL: 'Cancelled',
};
