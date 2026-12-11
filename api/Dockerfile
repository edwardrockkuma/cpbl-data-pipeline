# Same Node version as local development; exact tag so rebuilds are repeatable.
ARG NODE_IMAGE=node:24.19.0-alpine3.23

# --- build: dev dependencies + tsc -----------------------------------------
FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json ./
# --ignore-scripts: no dependency gets to run install hooks (none needs one).
RUN npm ci --ignore-scripts
COPY tsconfig.json tsconfig.build.json ./
COPY src ./src
RUN npm run build

# --- runtime: compiled output + production dependencies only ---------------
FROM ${NODE_IMAGE} AS runtime
ENV NODE_ENV=production
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts && npm cache clean --force
COPY --from=build /app/dist ./dist
# The official image ships an unprivileged `node` user (uid 1000).
USER node
# Cloud Run injects PORT; 8080 is both its default and ours (config.ts).
ENV PORT=8080
EXPOSE 8080
CMD ["node", "dist/server.js"]
