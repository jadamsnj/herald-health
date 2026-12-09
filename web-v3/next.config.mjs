/** @type {import('next').NextConfig} */
const FASTAPI_ORIGIN = process.env.FASTAPI_INTERNAL_URL || process.env.NEXT_PUBLIC_HERALD_API_URL || "http://127.0.0.1:8002";

const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${FASTAPI_ORIGIN}/api/v1/:path*`,
      },
      // Patient consent and check-in pages are still served by FastAPI.
      { source: "/connect", destination: `${FASTAPI_ORIGIN}/connect` },
      { source: "/check-in", destination: `${FASTAPI_ORIGIN}/check-in` },
      { source: "/assets/:path*", destination: `${FASTAPI_ORIGIN}/assets/:path*` },
      {
        source: "/auth/:path*",
        destination: `${FASTAPI_ORIGIN}/auth/:path*`,
      },
    ];
  },
};

export default nextConfig;
