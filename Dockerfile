# Build the UI, then serve it from the API on one port. Keys come from the environment, never the image.
FROM node:22-slim AS ui
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/pyproject.toml backend/
COPY backend/neuroroute backend/neuroroute
RUN pip install --no-cache-dir -e ./backend  # editable: code resolves data/ and frontend/dist relative to its own path
COPY data data
COPY evals evals
COPY --from=ui /app/frontend/dist frontend/dist
WORKDIR /app/backend
ENV PYTHONPATH=/app/backend
RUN useradd --system --no-create-home app && mkdir -p /app/data/cache /app/backend && chown -R app /app/data /app/backend /app/evals
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "neuroroute.main:app", "--host", "0.0.0.0", "--port", "8000"]
