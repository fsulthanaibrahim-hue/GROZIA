import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const token = request.cookies.get('access_token')?.value;

  // Block typing /api/... into the address bar. App fetch() calls are unaffected.
  if (
    pathname.startsWith('/api') &&
    request.headers.get('sec-fetch-mode') === 'navigate'
  ) {
    return new NextResponse('Not found', { status: 404 });
  }

  if (
    pathname === '/login' ||
    pathname === '/403' ||
    pathname.startsWith('/api') ||
    pathname.startsWith('/_next')
  ) {
    return NextResponse.next();
  }

  if (pathname === '/') {
    if (token) return NextResponse.redirect(new URL('/dashboard', request.url));
    return NextResponse.next();
  }

  if (!token) {
    return NextResponse.redirect(new URL('/login', request.url));
  }

  // Page permissions are enforced by the dashboard layout (from /api/me)
  // and by the API itself, never from a cookie the user can edit.
  return NextResponse.next();
}

export const config = {
  // public/images holds the app's own photos (dashboard, login): served to everyone, like the favicon.
  matcher: ['/((?!_next/static|_next/image|favicon.ico|images/).*)'],
};