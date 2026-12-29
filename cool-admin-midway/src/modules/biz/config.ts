import { ModuleConfig } from '@cool-midway/core';

/**
 * 模块配置
 */
export default () => {
  return {
    name: '业务模块',
    description: '租户算力盒子管理',
    middlewares: [],
    globalMiddlewares: [],
    order: 10,
  } as ModuleConfig;
};
