/** Staff Management and Audit Logs (Owner only). Shapes of GET /api/staff... and /api/audit-logs. */

export type StaffRole = 'Owner' | 'Store Manager' | 'Accountant' | 'Cashier';
export const ROLES: StaffRole[] = ['Owner', 'Store Manager', 'Accountant', 'Cashier'];

export type StaffMember = {
  id: number; email: string; full_name: string | null; role: StaffRole; is_active: boolean; pages: string[];
  created_at: string | null; last_login_at: string | null; deactivated_at: string | null; deactivated_by: string | null;
  deactivation_reason: string | null;
};

export type AuditEntry = {
  id: number; at: string | null; user_id: number | null; user: string; role: string | null; module: string; action: string;
  details: string | null; entity_type: string | null; entity_id: string | null; old: unknown; new: unknown; reason: string | null;
};

export type StaffDetail = StaffMember & {
  bills: number; shifts: number; can_change_email: boolean;
  activity: { id: number; action: string; module: string; details: string | null; by: string; at: string | null; reason: string | null }[];
  account_changes: StaffDetail['activity'];
};

export const PAGE_LABEL: Record<string, string> = {
  billing: 'Billing', returns: 'Returns (cashier)', alerts: 'Alerts & approvals', products: 'Inventory', customers: 'Customers',
  complaints: 'Complaints', accounts: 'Accounts', settings: 'Settings',
};

/** "STAFF_ROLE_CHANGE" -> "Staff role change" */
export const actionLabel = (a: string) => a.charAt(0) + a.slice(1).toLowerCase().replace(/_/g, ' ');

export const MODULE_LABEL: Record<string, string> = {
  auth: 'Sign-in', staff: 'Staff', settings: 'Settings', shifts: 'Shifts', returns: 'Returns', billing: 'Billing', inventory: 'Inventory',
  purchases: 'Purchases', customers: 'Customers', accounts: 'Accounts', complaints: 'Complaints', alerts: 'Alerts',
  notifications: 'Notifications', ai: 'AI', audit: 'Audit log', other: 'Other',
};

/** Same password rule as the API (it checks again). */
export function passwordProblem(pw: string, email = ''): string {
  if (pw.length < 8) return 'At least 8 characters.';
  if (pw.length > 128) return 'At most 128 characters.';
  if (/^\d+$/.test(pw) || /^[A-Za-z]+$/.test(pw)) return 'Use letters and numbers.';
  if (email && pw.toLowerCase() === email.trim().toLowerCase()) return 'The password cannot be the email address.';
  return '';
}
