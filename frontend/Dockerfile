# =============================================================================
# 前端镜像：Node 构建 → nginx 托管静态文件并反代 /api
#
# 构建：docker build -t novelchat-frontend ./frontend
#
# 两阶段：最终镜像只含 nginx + 静态产物（约 55MB），不带 node_modules。
# 页面里所有请求都是相对路径 /api/...（见 src/api/client.js），
# 所以不需要注入任何后端地址，换域名/端口都不用重新构建前端。
# =============================================================================
FROM node:22-alpine AS build

WORKDIR /app

# 先装依赖：只改业务代码时这层直接命中缓存
COPY package*.json ./
# 国内网络可换淘宝源：--build-arg NPM_REGISTRY=https://registry.npmmirror.com
ARG NPM_REGISTRY=https://registry.npmjs.org
RUN npm ci --registry "$NPM_REGISTRY"

# .dockerignore 已排除宿主机的 node_modules / dist（Windows 二进制会污染构建）
COPY . .
RUN npm run build


FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

# busybox wget 自带，不用额外装 curl
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -q --spider http://127.0.0.1/ || exit 1