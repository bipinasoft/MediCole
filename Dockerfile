# Web / central server: builds the React app and serves it from FastAPI (one container).
FROM node:20-alpine AS ui
WORKDIR /ui
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=ui /ui/dist ./frontend_dist
ENV APP_MODE=server FRONTEND_DIST=/app/frontend_dist
EXPOSE 8000
CMD ["python", "run_server.py", "8000"]
