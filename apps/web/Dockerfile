FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . ./
ARG VITE_API_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
# 실제 서버가 붙기 전까지는 MSW 가짜 API를 켠다. 서버가 생기면 false로 빌드한다.
ARG VITE_USE_MOCK=true
ENV VITE_USE_MOCK=${VITE_USE_MOCK}
# 선택 기능 화면. compose가 서버 OPTIONAL_FEATURES와 같은 값을 넣는다.
ARG VITE_OPTIONAL_FEATURES=true
ENV VITE_OPTIONAL_FEATURES=${VITE_OPTIONAL_FEATURES}
ARG VITE_DEMO_ACCOUNTS=true
ENV VITE_DEMO_ACCOUNTS=${VITE_DEMO_ACCOUNTS}
ARG VITE_QA_TOOLS=false
ENV VITE_QA_TOOLS=${VITE_QA_TOOLS}
RUN npm run build

FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
