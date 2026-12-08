import type { NextConfig } from "next";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: 'standalone',

  // The standalone Stock Transfers page became Inventory > Transfer History: old links (notifications, bookmarks) follow.
  async redirects() {
    return [
      { source: '/transfers', destination: '/products/transfers', permanent: false },
      { source: '/transfers/:id', destination: '/products/transfers/:id', permanent: false },
    ];
  },

  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${API_URL}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
