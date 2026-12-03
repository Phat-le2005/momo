import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Standalone output only for the Docker image (keeps `next start` working locally).
  output: process.env.NEXT_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  reactStrictMode: true,
  async rewrites() {
    if (process.env.NODE_ENV !== "development") return [];
    const origin = process.env.FINRESOLVE_POLICY_API_ORIGIN || "http://127.0.0.1:8000";
    return [{ source: "/api/v1/platform/status", destination: `${origin}/api/v1/platform/status` }];
  },
};

export default nextConfig;
