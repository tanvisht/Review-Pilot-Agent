# Build context: repository root (the engine image bundles the mcp-github server).
#   docker build -f engine/Dockerfile .
FROM node:22-slim AS mcp
WORKDIR /mcp
COPY mcp-github/package.json mcp-github/package-lock.json ./
RUN npm ci
COPY mcp-github/tsconfig.json ./
COPY mcp-github/src ./src
RUN npm run build && npm prune --omit=dev

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY --from=mcp /usr/local/bin/node /usr/local/bin/node
COPY --from=mcp /mcp/dist /opt/mcp-github/dist
COPY --from=mcp /mcp/node_modules /opt/mcp-github/node_modules
COPY --from=mcp /mcp/package.json /opt/mcp-github/package.json
WORKDIR /app
COPY engine/pyproject.toml ./
COPY engine/review_pilot ./review_pilot
RUN pip install ".[llm,worker,tracing]" && useradd --system --uid 10001 pilot
USER pilot
ENV GITHUB_MCP_COMMAND="node /opt/mcp-github/dist/index.js"
EXPOSE 8000
CMD ["review-pilot", "serve", "--host", "0.0.0.0", "--port", "8000"]
