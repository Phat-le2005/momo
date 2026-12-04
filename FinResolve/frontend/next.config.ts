import type { NextConfig } from "next";

const productionUI = process.env.NEXT_PUBLIC_FINRESOLVE_PRODUCTION_UI === "true";
const nextConfig: NextConfig = {
  // Standalone output only for the Docker image (keeps `next start` working locally).
  output: process.env.NEXT_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  reactStrictMode: true,
  async redirects() {
    return [
      { source: "/platform", destination: "/experience/operations", permanent: true },
      ...(productionUI ? [
        {
          source: "/experience/sandbox",
          destination: "/demo?tab=mission-control",
          permanent: false,
        },
      ] : []),
    ];
  },
};

export default nextConfig;
