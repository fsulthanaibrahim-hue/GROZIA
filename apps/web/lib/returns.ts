export type ReturnStatus = 'pending_approval' | 'awaiting_information' | 'approved' | 'rejected' | 'completed' | 'cancelled';

/** Condition of a returned item. Only unopened items go back on the shelf when the refund is paid (the API decides). */
export type Condition = 'unopened' | 'opened' | 'damaged' | 'defective';
export const CONDITIONS: Record<Condition, { label: string; help: string }> = {
  unopened: { label: 'Unopened', help: 'sealed, goes back on the shelf' },
  opened: { label: 'Opened', help: 'not resold' },
  damaged: { label: 'Damaged', help: 'not resold' },
  defective: { label: 'Defective', help: 'not resold' },
};
/** Older requests used resellable / damaged. */
export const conditionLabel = (c: string) => (c === 'resellable' ? 'Unopened (resellable)' : CONDITIONS[c as Condition]?.label ?? c);
export type Priority = 'low' | 'normal' | 'high' | 'urgent';

export type ReturnAction = {
  id: number;
  action_type: 'submitted' | 'approved' | 'rejected' | 'info_requested' | 'info_provided' | 'resolved' | 'cancelled';
  by: string;
  role: string;
  remarks: string | null;
  previous_status: string | null;
  new_status: string;
  at: string;
  alert_id: number | null;
};

export type ReturnRequest = {
  id: number;
  number: string;
  status: ReturnStatus;
  created_at: string;
  updated_at: string | null;
  reason: string;
  reason_label: string;
  description: string | null;
  item_condition: Condition | 'resellable';
  condition_label?: string;
  restock?: boolean;               // unopened: back in stock when the refund is paid
  requested_refund_method?: 'cash' | 'card' | 'upi' | null;
  cashier: { id: number; email: string | null; role: string | null };
  customer: import('@/lib/customers').Customer | null; // the bill's customer, current details
  bill: { id: number; number: string; created_at: string; payment_method: 'cash' | 'card' | 'upi' | 'split'; total: number };
  product: { id: number | null; name: string; unit_price: number; purchased_quantity: number; previously_returned: number; requested_quantity: number };
  refund_amount: number;
  refund_tax: number;
  decision: { by: string | null; at: string | null; remarks: string | null } | null;
  refund: { method: string; reference: string | null; by: string | null; at: string | null } | null;
  cancellation: { by: string | null; at: string | null; reason: string | null } | null;
  alert: { id: number; priority: Priority; status: string } | null;
  actions?: ReturnAction[];
  can?: { decide: boolean; request_info: boolean; respond: boolean; complete: boolean; cancel: boolean; edit_customer?: boolean };
  customer_email?: string | null;  // where this return's customer emails go
  emails?: ReturnEmail[];          // the customer emails about this return (detail view)
  email_setup?: { configured: boolean; missing: string[]; from: string | null };
};

/** One customer email about a return. sent = the SMTP server accepted it; skipped = no address (add one, retry). */
export type ReturnEmail = {
  id: number;
  kind: 'submitted' | 'approved' | 'rejected' | 'refund_completed' | 'cancelled';
  label: string;
  recipient: string | null;
  customer_id?: number | null;
  customer_name?: string | null;
  recipient_is_shop_account?: boolean;
  status: 'pending' | 'sending' | 'sent' | 'failed' | 'skipped';
  status_label: string;
  attempts: number;
  retry_count: number;
  error: string | null;
  created_at: string;
  last_attempt_at: string | null;
  sent_at: string | null;
  can_retry: boolean;
};


export type AlertRow = {
  id: number;
  title: string;
  message: string | null;
  alert_type: string;
  priority: Priority;
  status: 'pending_action' | 'awaiting_information' | 'resolved';
  resolution: 'approved' | 'rejected' | 'cancelled' | 'superseded' | 'stock_cleared' | null;
  created_at: string;
  resolved_at: string | null;
  read: boolean;
  entity_type: string;
  entity_id: number;
  bill_id: number | null;
  bill_number: string | null;
  cashier: string | null;
  request_status: ReturnStatus | null;
  // expiry alerts (raised by the daily Celery Beat scan)
  alert_level: ExpiryLevel | null;
  location: 'Store' | 'Godown' | null;
  details: ExpiryDetails | null;
  link: string | null;
};

export type ExpiryLevel = 'expiry_2_days' | 'expiry_1_day' | 'expires_today' | 'expired';
export type ExpiryDetails = {
  product_id: number; product_name: string; barcode: string | null; unit: string; category: string;
  batch_id: number; batch_number: string; location_id: number; location: 'Store' | 'Godown'; quantity: number;
  manufactured_on: string | null; expires_on: string; days_remaining: number; unit_cost: number | null; selling_price: number | null;
  stock_value: number | null; cost_missing: boolean; checked_on: string;
};
export const EXPIRY_LEVEL: Record<ExpiryLevel, { label: string; cls: string }> = {
  expiry_2_days: { label: 'Expires in 2 days', cls: 'bg-warn-soft text-warn-strong' },
  expiry_1_day: { label: 'Expires tomorrow', cls: 'bg-warn-soft text-warn-strong' },
  expires_today: { label: 'Expires today', cls: 'bg-danger-soft text-danger-strong' },
  expired: { label: 'Expired', cls: 'bg-danger-hover text-white' },
};
export const daysText = (d: number) => (d < 0 ? `expired ${-d} day${d === -1 ? '' : 's'} ago` : d === 0 ? 'expires today' : d === 1 ? '1 day left' : `${d} days left`);

export type AlertRule = {
  id: number;
  name: string;
  description: string | null;
  trigger_event: string;
  trigger_label: string;
  alert_type: string;
  conditions: { min_refund_amount?: number; reasons?: string[] };
  priority: Priority;
  recipient_roles: string[];
  is_active: boolean;
  is_system: boolean;
  alerts_raised: number;
  created_at: string;
  updated_at: string | null;
};

export const RETURN_STATUS: Record<ReturnStatus, { label: string; cls: string }> = {
  pending_approval: { label: 'Pending', cls: 'bg-accent/25 text-warn-strong' },
  awaiting_information: { label: 'Awaiting information', cls: 'bg-warn/15 text-warn-strong' },
  approved: { label: 'Approved · refund due', cls: 'bg-info/12 text-info-strong' },
  rejected: { label: 'Rejected', cls: 'bg-danger/10 text-danger-strong' },
  completed: { label: 'Completed · refunded', cls: 'bg-success/12 text-success-strong' },
  cancelled: { label: 'Cancelled', cls: 'bg-ink/10 text-ink/75' },
};

export const ALERT_STATUS: Record<AlertRow['status'], string> = {
  pending_action: 'Pending action',
  awaiting_information: 'Awaiting information',
  resolved: 'Resolved',
};

export const PRIORITY: Record<Priority, { label: string; cls: string; rank: number }> = {
  low: { label: 'Low', cls: 'bg-ink/8 text-ink/75', rank: 0 },
  normal: { label: 'Normal', cls: 'bg-info/12 text-info-strong', rank: 1 },
  high: { label: 'High', cls: 'bg-warn/18 text-warn-strong', rank: 2 },
  urgent: { label: 'Urgent', cls: 'bg-danger/12 text-danger-strong', rank: 3 },
};

export const REASONS: Record<string, string> = {
  damaged: 'Damaged',
  defective: 'Defective',
  expired: 'Expired',
  wrong_item: 'Wrong item',
  quality: 'Quality issue',
  not_needed: 'Customer changed mind',
  other: 'Other',
};

export const ACTION_LABEL: Record<ReturnAction['action_type'], string> = {
  submitted: 'Submitted',
  approved: 'Approved',
  rejected: 'Rejected',
  info_requested: 'More information requested',
  info_provided: 'Information received',
  resolved: 'Resolved · refund paid',
  cancelled: 'Cancelled',
};
