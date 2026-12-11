import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The Docker image (web/Dockerfile) runs the standalone server; `next start` keeps the default output.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  cacheComponents: true,
  partialPrefetching: true,
  async redirects() {
    return [{ source: "/p/:project", destination: "/p/:project/runs", permanent: false }];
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
