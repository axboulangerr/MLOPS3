FROM node:20-alpine AS build
WORKDIR /app
# Certificats d'un proxy d'entreprise (contexte « certs » = docker/certs, cf. docker-compose.yml)
COPY --from=certs . /certs/
RUN cat /certs/*.crt > /certs/bundle.pem 2>/dev/null || true
ENV NODE_EXTRA_CA_CERTS=/certs/bundle.pem
COPY package.json ./
RUN npm install --no-audit --no-fund
COPY . .
# Liens « outils » de la barre latérale : passés par docker-compose pour suivre les ports publiés.
ARG VITE_GRAFANA_URL
ARG VITE_AIRFLOW_URL
ARG VITE_MLFLOW_URL
ENV VITE_GRAFANA_URL=$VITE_GRAFANA_URL VITE_AIRFLOW_URL=$VITE_AIRFLOW_URL VITE_MLFLOW_URL=$VITE_MLFLOW_URL
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
