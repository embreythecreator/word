# Word's web head (:5056) as its own image — WO-ORGANS/CLOUD-1 Task 2.
#
# The Mac runs this head from launchd (`node start-server.js`) against a build
# made on the Mac. That build is NOT portable: `next build --output standalone`
# bakes the `/api/*` rewrite destination (INTERNAL_API_URL, default
# localhost:5055) into .next/routes-manifest.json, and its node_modules carry a
# platform-specific sharp (@img/sharp-darwin-*). So the cloud head is built on
# the target platform instead of shipped.
#
# Because the rewrite target is baked as localhost:5055, the container that runs
# this image must share a network namespace with the API container
# (`network_mode: "service:api"` in /docker/word/docker-compose.yml).

FROM node:22-slim AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=5056
ENV HOSTNAME=0.0.0.0
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public
EXPOSE 5056
CMD ["node", "server.js"]
