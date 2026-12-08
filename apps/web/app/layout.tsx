import { cookies } from 'next/headers'
import './globals.css'
import { THEME_COOKIE, parseTheme } from '@/lib/theme'

export const metadata = {
  title: 'GROZIA · Supermarket management',
  description: 'Billing, inventory, customers and accounts for your supermarket in one place.',
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // The signed-in user's theme, mirrored by the API into a cookie at login and on /api/me (the account setting is the
  // source of truth). Reading it here puts data-theme on the server-rendered <html>, so there is no flash of the wrong
  // theme and nothing differs between the server HTML and hydration. No cookie (signed out) means Light.
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value)
  return (
    <html lang="en" data-theme={theme} suppressHydrationWarning>
      <head>
        {/* The two brand fonts, loaded once for every page (pages used to import them separately). */}
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        {/* eslint-disable-next-line @next/next/no-page-custom-font -- app router: the root layout is the right place */}
        <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600;700&display=swap" />
      </head>
      <body className="bg-canvas text-ink">
        {children}
      </body>
    </html>
  )
}
