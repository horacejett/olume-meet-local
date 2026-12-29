# Meeting Assistant - 前端

React 18 + TypeScript + Vite 会议助手前端项目。

## 技术栈

- React 18
- TypeScript
- Vite
- React Router
- Tailwind CSS
- Headless UI
- Heroicons
- Axios

## 开发

```bash
# 安装依赖
npm install

# 启动开发服务器（默认 http://localhost:5173）
npm run dev
```

## 构建

```bash
npm run build
```

## 预览构建结果

```bash
npm run preview
```

## 项目结构

```
src/
├── components/     # 公共组件
├── pages/         # 页面组件
├── services/      # API 服务
├── App.tsx
├── main.tsx
└── index.css
```

## API 代理

开发环境下，`/api` 请求会代理到 `http://localhost:5000`，需同时启动后端服务。
