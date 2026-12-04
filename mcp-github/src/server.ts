import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

import { GitHubClient } from "./github.js";
import { descriptions, handlers, schemas, toolNames, writeTools, type ToolContext } from "./tools.js";

export const SERVER_NAME = "review-pilot-github";
export const SERVER_VERSION = "0.1.0";

export interface ServerOptions {
  client?: GitHubClient;
  allowWrite?: boolean;
}

export function envAllowsWrite(env: NodeJS.ProcessEnv = process.env): boolean {
  return ["1", "true", "yes", "on"].includes((env.REVIEW_PILOT_ALLOW_WRITE ?? "").trim().toLowerCase());
}

export function createServer(opts: ServerOptions = {}): McpServer {
  const ctx: ToolContext = {
    client: opts.client ?? new GitHubClient({ token: process.env.GITHUB_TOKEN, baseUrl: process.env.GITHUB_API_URL }),
    allowWrite: opts.allowWrite ?? envAllowsWrite(),
  };
  const server = new McpServer({ name: SERVER_NAME, version: SERVER_VERSION });
  for (const name of toolNames) {
    const handler = handlers[name] as (c: ToolContext, a: any) => ReturnType<(typeof handlers)[typeof name]>;
    server.registerTool(
      name,
      {
        description: descriptions[name],
        inputSchema: schemas[name],
        annotations: { readOnlyHint: !writeTools.has(name), openWorldHint: true },
      },
      (args: any) => handler(ctx, args),
    );
  }
  return server;
}
