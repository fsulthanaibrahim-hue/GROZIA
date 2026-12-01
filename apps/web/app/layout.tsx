import './globals.css'

export const metadata = {
  title: 'GROZIA · Supermarket management',
  description: 'Billing, inventory, customers and accounts for your supermarket in one place.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        {/* The two brand fonts, loaded once for every page (pages used to import them separately). */}
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        {/* eslint-disable-next-line @next/next/no-page-custom-font -- app router: the root layout is the right place */}
        <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600;700&display=swap" />
      </head>
      <body className="bg-[#EAEFE7] text-[#17261F]">
        {children}
      </body>
    </html>
  )
}
