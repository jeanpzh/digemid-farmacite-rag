import type { NextConfig } from "next";

const backendApiUrl = (
  process.env.BACKEND_API_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

const nextConfig: NextConfig = {
  async rewrites() {
    // Demo builds answer /api/v1 from recordings (app/api/v1/[...path]/route.ts).
    if (process.env.NEXT_PUBLIC_DEMO_MODE === "1") {
      return [{ source: "/api/v1/documents/:id/pdf", destination: "/demo/:id.pdf" }];
    }
    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendApiUrl}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
