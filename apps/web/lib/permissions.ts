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
};

export function pageForPath(pathname: string): string | null {
  const route = Object.keys(ROUTE_TO_PAGE).find(
    (r) => pathname === r || pathname.startsWith(r + '/')
  );
  return route ? ROUTE_TO_PAGE[route] : null;
}

// Allowed only if the page is assigned to this user. Paths with no entry
// above (e.g. /dashboard) are not page-gated.
export function canAccessRoute(pages: string[], pathname: string): boolean {
  const page = pageForPath(pathname);
  if (!page) return true;
  return pages.includes(page);
}



// Only cashiers print bills (window print and PDF). Other roles can view bills but get no print action.
// The API enforces the same rule (POST /api/bills/{id}/print and GET /api/bills/{id}/pdf return 403).
export const BILL_PRINT_ROLES: readonly Role[] = ['Cashier'];
export const canPrintBills = (role: string | null | undefined): boolean => BILL_PRINT_ROLES.includes(role as Role);
