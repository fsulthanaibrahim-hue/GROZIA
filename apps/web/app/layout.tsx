import './globals.css'

export const metadata = { title: 'GROZIA | ShopOps' }

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-[#EAEFE7] text-[#17261F]">
        {children}
      </body>
    </html>
  )
}