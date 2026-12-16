# Official Bambuddy image plus this branch's changes: READ_ONLY_PRINTERS and
# managing the presets of several Bambu Cloud accounts.
#
# The source is upstream dev 25f59f1ca (2026-12-16). The 1.4.1b1 image tag moves, so its
# app and frontend are replaced whole; only its system and Python packages are
# used. The build stops if those were installed from another requirements.lock.
#
#   docker build --pull -f deploy/family/Dockerfile -t bambuddy:1.4.1b1-family .
FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/maziggy/bambuddy:1.4.1b1
COPY requirements.lock /tmp/family-requirements.lock
RUN cmp /tmp/family-requirements.lock /app/requirements.lock \
 && rm -rf /tmp/family-requirements.lock /app/backend/app /app/static
COPY backend/app/ /app/backend/app/
COPY --from=frontend /app/static/ /app/static/
