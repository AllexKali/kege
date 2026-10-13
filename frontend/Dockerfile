# syntax=docker/dockerfile:1

# ---- Build stage: устанавливаем зависимости и собираем Nuxt ----
FROM node:24-slim AS build
WORKDIR /app

# Сначала только манифесты — слой с зависимостями кешируется между сборками.
COPY package.json package-lock.json ./
RUN npm ci

# Затем исходники и сборка.
COPY . .
RUN npm run build

# ---- Runtime stage: только собранный Nitro-сервер ----
FROM node:24-slim AS runtime
WORKDIR /app

ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000

# .output содержит и сервер, и статику (Nuxt 4 / Nitro node-server).
COPY --from=build /app/.output ./.output

EXPOSE 3000

# NUXT_PUBLIC_API_BASE читается в рантайме и переопределяет адрес бэкенда.
CMD ["node", ".output/server/index.mjs"]
