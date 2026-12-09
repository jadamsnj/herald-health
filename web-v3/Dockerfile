# Herald Health web app (clinician workspace and patient portal).
FROM public.ecr.aws/docker/library/node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Fallback name only; the live clinic name and colour come from /api/v1/clinic/branding.
ARG NEXT_PUBLIC_CLINIC_NAME=""
ENV NEXT_PUBLIC_CLINIC_NAME=$NEXT_PUBLIC_CLINIC_NAME NEXT_TELEMETRY_DISABLED=1
# The API address is read when the rewrites are built.
ARG FASTAPI_INTERNAL_URL=http://api:8002
ENV FASTAPI_INTERNAL_URL=$FASTAPI_INTERNAL_URL
RUN npm run build

FROM public.ecr.aws/docker/library/node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build /app/package.json /app/package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force
COPY --from=build /app/.next ./.next
USER node
EXPOSE 3000
CMD ["npx", "next", "start", "--port", "3000"]
