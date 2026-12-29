# 一横科技

## 项目简介

本项目是一横科技内部使用的后台系统，基于 Node.js + Midway + TypeORM 构建。

系统目标：
- 统一管理会议系统租户
- 支持租户下员工管理
- 支持租户算力盒子配置（UUID/Secret）
- 提供标准化后台接口与权限体系

## 技术栈

- 后端：Node.js、TypeScript、Midway.js
- 数据库：MySQL
- ORM：TypeORM
- 接口文档：Swagger

## 本地开发

### 1. 配置数据库

编辑 `src/config/config.local.ts`：
- `host`
- `port`
- `username`
- `password`
- `database`

### 2. 安装依赖

```bash
npm i
```

### 3. 启动开发环境

```bash
npm run dev
```

启动后访问：
- 后端服务：`http://127.0.0.1:8001/`
- API 文档：`http://127.0.0.1:8001/swagger`

## 常用命令

```bash
npm run dev
npm run build
npm run lint
npm run test
```

## 说明

- 本仓库用于会议租户管理后台业务开发。
- 文案、配置与接口定义以一横科技内部需求为准。
