# Dashboard image: Next.js standalone server. Build context: web/.
FROM node:24-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:24-slim AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# The mode is read at build time too (pages prerendered without a request), so build for the mode you run.
ARG CHAINSIGHT_API_MODE=live
ENV CHAINSIGHT_API_MODE=$CHAINSIGHT_API_MODE NEXT_OUTPUT=standalone NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:24-slim
WORKDIR /app
ARG CHAINSIGHT_API_MODE=live
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0 \
    CHAINSIGHT_API_MODE=$CHAINSIGHT_API_MODE
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
