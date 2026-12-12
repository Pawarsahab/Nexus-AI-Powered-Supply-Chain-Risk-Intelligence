# NEXUS website. Build from the repository root:  docker build -f docker/web.Dockerfile -t nexus-web .
FROM --platform=$BUILDPLATFORM node:24-alpine AS build
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1 NEXUS_STANDALONE=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend .
RUN npm run build

FROM node:24-alpine
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3001
COPY --from=build /web/.next/standalone ./
COPY --from=build /web/.next/static ./.next/static
COPY --from=build /web/public ./public
USER node
EXPOSE 3001
CMD ["node", "server.js"]
