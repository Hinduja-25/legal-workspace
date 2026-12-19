import type { NextConfig } from "next";

const nextConfig: NextConfig = {
   async rewrites() {
    const fastApiUrl = process.env.FASTAPI_URL;

    if (!fastApiUrl) {
      throw new Error("Set FASTAPI_URL in frontend/.env.local");
    }

    return [
      {
        source: "/:path*",
        destination: `${fastApiUrl.replace(/\/+$/, "")}/:path*`,
      },
    ];
  },
};

export default nextConfig;
