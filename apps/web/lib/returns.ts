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
};

export type AlertRow = {
  id: number;
  title: string;
  message: string | null;
  alert_type: string;
  priority: Priority;
  status: 'pending_action' | 'awaiting_information' | 'resolved';
  resolution: 'approved' | 'rejected' | 'cancelled' | null;
  created_at: string;
  resolved_at: string | null;
  read: boolean;
  entity_type: string;
  entity_id: number;
  bill_id: number | null;
  bill_number: string | null;
  cashier: string | null;
  request_status: ReturnStatus | null;
};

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
  pending_approval: { label: 'Pending', cls: 'bg-[#F2B705]/25 text-[#5C4500]' },
  awaiting_information: { label: 'Awaiting information', cls: 'bg-[#D9822B]/15 text-[#6B3A0A]' },
  approved: { label: 'Approved · refund due', cls: 'bg-[#2a78d6]/12 text-[#1c4f8f]' },
  rejected: { label: 'Rejected', cls: 'bg-[#C8321E]/10 text-[#9E2414]' },
  completed: { label: 'Completed · refunded', cls: 'bg-[#3E8E5A]/12 text-[#1F5A34]' },
  cancelled: { label: 'Cancelled', cls: 'bg-[#17261F]/10 text-[#17261F]/75' },
};

export const ALERT_STATUS: Record<AlertRow['status'], string> = {
  pending_action: 'Pending action',
  awaiting_information: 'Awaiting information',
  resolved: 'Resolved',
};

export const PRIORITY: Record<Priority, { label: string; cls: string; rank: number }> = {
  low: { label: 'Low', cls: 'bg-[#17261F]/8 text-[#17261F]/75', rank: 0 },
  normal: { label: 'Normal', cls: 'bg-[#2a78d6]/12 text-[#1c4f8f]', rank: 1 },
  high: { label: 'High', cls: 'bg-[#D9822B]/18 text-[#6B3A0A]', rank: 2 },
  urgent: { label: 'Urgent', cls: 'bg-[#C8321E]/12 text-[#9E2414]', rank: 3 },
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
