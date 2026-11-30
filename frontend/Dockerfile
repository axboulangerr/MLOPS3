FROM node:20-alpine AS build
WORKDIR /app
# Certificats d'un proxy d'entreprise (contexte « certs » = docker/certs, cf. docker-compose.yml)
COPY --from=certs . /certs/
RUN cat /certs/*.crt > /certs/bundle.pem 2>/dev/null || true
ENV NODE_EXTRA_CA_CERTS=/certs/bundle.pem
COPY package.json ./
RUN npm install --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
