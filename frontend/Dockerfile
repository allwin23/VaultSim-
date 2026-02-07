# Build stage - compile React with Vite
FROM node:18-alpine AS builder

WORKDIR /app

# Create non-root user for security
RUN addgroup -g 1001 -S nodejs
RUN adduser -S nodejs -u 1001

# Copy package files
COPY package*.json ./

# Install all dependencies (including dev for build)
RUN npm ci

# Copy source files
COPY src ./src
COPY index.html ./
COPY tsconfig.json ./
COPY tsconfig.node.json ./
COPY vite.config.ts ./
COPY tailwind.config.js ./
COPY postcss.config.js ./

# Build React app with Vite
RUN npm run build

# Production stage - serve with Nginx
FROM nginx:alpine AS production

# Install additional tools for security
RUN apk add --no-cache \
    wget \
    curl \
    && rm -rf /var/cache/apk/*

# nginx user already exists in alpine image, just set permissions

# Copy built assets from builder
COPY --from=builder /app/dist /usr/share/nginx/html/

# Copy nginx configuration with security enhancements
COPY nginx.conf /etc/nginx/nginx.conf

# Create health check endpoint directory
RUN mkdir -p /var/www/health

# Set proper permissions
RUN chown -R nginx:nginx /usr/share/nginx/html /var/cache/nginx /var/log/nginx /var/www/health /var/run

# Remove default nginx files for security
RUN rm -rf /etc/nginx/conf.d/default.conf

# Expose port
EXPOSE 80

# Security-focused health check (run as root for health check)
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD curl -f http://localhost/health || exit 1

# Start nginx with explicit config (running as nginx user)
CMD ["nginx", "-g", "daemon off;"]