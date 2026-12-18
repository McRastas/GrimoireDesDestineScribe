# Debian (glibc) plutôt qu'Alpine : la bibliothèque de chiffrement DAVE
# fournit des binaires précompilés pour linux-arm64-gnu (Raspberry Pi 5).
FROM node:22-bookworm-slim

ENV NODE_ENV=production
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force

COPY src ./src

# Utilisateur non privilégié (identifiant 1000, comme l'utilisateur par défaut de la Pi)
USER node

CMD ["node", "src/index.js"]
