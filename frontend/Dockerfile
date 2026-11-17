# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS base

RUN corepack enable && corepack prepare pnpm@11.19.0 --activate
WORKDIR /app

# pnpm-workspace.yaml carries the build-script policy (allowBuilds); without it pnpm 11 fails the install.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

FROM base AS development
COPY . .
EXPOSE 5173
CMD ["pnpm", "dev"]

FROM base AS build
ARG VITE_CLERK_PUBLISHABLE_KEY
ARG VITE_API_URL=/api/v1
ENV VITE_CLERK_PUBLISHABLE_KEY=${VITE_CLERK_PUBLISHABLE_KEY} \
    VITE_API_URL=${VITE_API_URL}
COPY . .
RUN pnpm build

FROM nginx:1.29-alpine AS production
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
