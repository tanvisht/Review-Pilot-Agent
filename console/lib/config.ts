// Public base URLs. The browser talks to both services directly; their CORS_ORIGINS
// default to http://localhost:3000 (deploy/docker-compose.yml).

function trimSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

export const ENGINE_URL = trimSlash(process.env.NEXT_PUBLIC_ENGINE_URL || "http://localhost:8000");
export const GATEWAY_URL = trimSlash(process.env.NEXT_PUBLIC_GATEWAY_URL || "http://localhost:8080");
export const REPO_URL = "https://github.com/tanvisht/Review-Pilot-Agent";
