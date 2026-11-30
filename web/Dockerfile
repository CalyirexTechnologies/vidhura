FROM node:24-slim
WORKDIR /app
COPY package.json package-lock.json ./
# npm install (not ci): the lock file was made on macOS and Linux needs its own native builds of vite and tailwind.
RUN npm install --no-audit --no-fund
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
