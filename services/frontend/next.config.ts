import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  output: "standalone", // a small server in .next/standalone, for the Docker image
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    // The plot photo goes through a Server Action: 5 MB plus the form's own bytes (the default is 1 MB).
    serverActions: { bodySizeLimit: "6mb" },
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
