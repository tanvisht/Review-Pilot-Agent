#!/usr/bin/env node
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";

import { createServer } from "./server.js";

const server = createServer();
await server.connect(new StdioServerTransport());
// stdout is the JSON-RPC channel; log to stderr only.
console.error("review-pilot github MCP server ready on stdio");
