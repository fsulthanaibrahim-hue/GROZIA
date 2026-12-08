export type Role = 'Owner' | 'Store Manager' | 'Accountant' | 'Cashier';

// URL prefix -> page key stored in the database (user_pages.page)
export const ROUTE_TO_PAGE: Record<string, string> = {
  '/billing': 'billing',
  '/products': 'products',
  '/customers': 'customers',
  '/complaints': 'complaints',
  '/accounts': 'accounts',
  '/alerts': 'alerts',
  '/returns': 'returns',
  // /settings is open to every role: personal preferences (theme) for everyone; the business settings in it are
  // Owner-only, checked by the page (role) and by the API, never by this page key.
  '/shift': 'billing', // My Shift: clocking in and out belongs to billing at the till (Accounts may view: canAccessRoute)
  '/products/transfers': 'products', // Transfer History (Inventory): also needs the Owner / Store Manager role, or an Accountant
};

export function pageForPath(pathname: string): string | null {
  const route = Object.keys(ROUTE_TO_PAGE).find(
    (r) => pathname === r || pathname.startsWith(r + '/')
  );
  return route ? ROUTE_TO_PAGE[route] : null;
}

// Owner-only areas: decided by the role (the API checks the same), never by page assignment.
export const ROLE_ROUTES: Record<string, readonly Role[]> = {
  '/staff': ['Owner'],
  '/audit': ['Owner'],
  '/products/transfers': ['Owner', 'Store Manager', 'Accountant'],   // Accountant: read-only (no Inventory page needed)
  '/vendors': ['Owner', 'Store Manager', 'Accountant'],   // the API lets only the Owner / Accountant change them
  '/damage': ['Owner', 'Store Manager', 'Accountant'],    // Manager / Owner report, Owner approves, Accountant views
  '/purchases': ['Owner', 'Accountant'],                    // supplier finances (the API enforces the same)
};

// Roles that may open a role-gated area without its page (read-only there; the API checks the same)
const PAGE_EXEMPT: Record<string, readonly Role[]> = { '/products/transfers': ['Accountant'] };

// Allowed only if the page is assigned to this user (and, for Owner-only areas, the role is Owner).
// Paths with no entry above (e.g. /dashboard) are not page-gated.
// Read-only inventory reports an Accountant may open without the Inventory page (valuation, stock history).
const ACCOUNTANT_INVENTORY = ['/products/godown', '/products/store', '/products/movements'];

export function canAccessRoute(pages: string[], pathname: string, role?: string): boolean {
  // Shifts: the till (billing) clocks in and out; the Accounts page reviews every shift's cash count, read-only.
  // The API checks the same (GET /api/shifts and /api/shifts/{id}: billing or accounts; clocking in/out: billing).
  if (pathname === '/shift' || pathname.startsWith('/shift/')) return pages.includes('billing') || pages.includes('accounts');
  if (role === 'Accountant' && ACCOUNTANT_INVENTORY.some(r => pathname === r || pathname.startsWith(r + '/'))) return true;
  const roleRoute = Object.keys(ROLE_ROUTES).find(r => pathname === r || pathname.startsWith(r + '/'));
  const page = pageForPath(pathname);
  // role-gated areas: the role must match, and the page too where the area belongs to one (e.g. /transfers -> products)
  if (roleRoute) return ROLE_ROUTES[roleRoute].includes(role as Role) && (!page || pages.includes(page) || PAGE_EXEMPT[roleRoute]?.includes(role as Role) === true);
  if (!page) return true;
  return pages.includes(page);
}



// Only cashiers print bills (window print and PDF). Other roles can view bills but get no print action.
// The API enforces the same rule (POST /api/bills/{id}/print and GET /api/bills/{id}/pdf return 403).
export const BILL_PRINT_ROLES: readonly Role[] = ['Cashier'];
export const canPrintBills = (role: string | null | undefined): boolean => BILL_PRINT_ROLES.includes(role as Role);
