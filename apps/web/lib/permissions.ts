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
  '/settings': 'settings',
  '/shift': 'billing', // My Shift: clocking in and out belongs to billing at the till
  '/transfers': 'products', // Stock transfers are inventory work (and also need the Owner / Store Manager role below)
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
  '/transfers': ['Owner', 'Store Manager'],
  '/vendors': ['Owner', 'Store Manager', 'Accountant'],   // the API lets only the Owner / Accountant change them
  '/damage': ['Owner', 'Store Manager', 'Accountant'],    // Manager / Owner report, Owner approves, Accountant views
  '/purchases': ['Owner', 'Accountant'],                    // supplier finances (the API enforces the same)
};

// Allowed only if the page is assigned to this user (and, for Owner-only areas, the role is Owner).
// Paths with no entry above (e.g. /dashboard) are not page-gated.
export function canAccessRoute(pages: string[], pathname: string, role?: string): boolean {
  const roleRoute = Object.keys(ROLE_ROUTES).find(r => pathname === r || pathname.startsWith(r + '/'));
  const page = pageForPath(pathname);
  // role-gated areas: the role must match, and the page too where the area belongs to one (e.g. /transfers -> products)
  if (roleRoute) return ROLE_ROUTES[roleRoute].includes(role as Role) && (!page || pages.includes(page));
  if (!page) return true;
  return pages.includes(page);
}



// Only cashiers print bills (window print and PDF). Other roles can view bills but get no print action.
// The API enforces the same rule (POST /api/bills/{id}/print and GET /api/bills/{id}/pdf return 403).
export const BILL_PRINT_ROLES: readonly Role[] = ['Cashier'];
export const canPrintBills = (role: string | null | undefined): boolean => BILL_PRINT_ROLES.includes(role as Role);
