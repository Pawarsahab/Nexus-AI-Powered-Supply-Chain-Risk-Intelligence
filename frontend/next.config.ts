import type { NextConfig } from "next";

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  // The Content-Security-Policy needs a new value for every page view, so src/proxy.ts sets it.
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // The Docker image copies only the files the server needs. `npm start` does not support that mode.
  output: process.env.NEXUS_STANDALONE === "1" ? "standalone" : undefined,
  allowedDevOrigins: ["127.0.0.1"],
  turbopack: {
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
