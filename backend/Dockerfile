# ── Stage 1: dependency installation ──────────────────────────────────────────
FROM python:3.13-slim AS builder

WORKDIR /app

# Install build dependencies needed by psycopg[binary] and passlib
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# ── Stage 2: runtime image ────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

WORKDIR /app

# Runtime system deps (libpq needed at runtime by psycopg[binary])
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder
COPY --from=builder /install /usr/local

# Copy only the backend runtime plus the existing seed utility from the
# monorepo. Edge, firmware, mobile, and documentation stay out of the image.
COPY backend/ .
COPY scripts/seed_demo.py ./scripts/seed_demo.py

# Create a data directory for the SQLite database volume mount
RUN mkdir -p /app/data

# Non-root user for security
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser \
    && chown -R appuser:appgroup /app
USER appuser

# Make entrypoint executable
RUN chmod +x /app/entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]
