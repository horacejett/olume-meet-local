import { CoolConfig } from '@cool-midway/core';
import { MidwayConfig } from '@midwayjs/core';
import { TenantSubscriber } from '../modules/base/db/tenant';
import * as path from 'path';

/**
 * 本地开发 npm run dev 读取的配置文件
 */
export default {
  koa: { port: 8010 },
  typeorm: {
    dataSource: {
      default: {
        type: 'sqlite',
        database: path.join(__dirname, '../../cool.sqlite'),
        synchronize: true,
        logging: false,
        charset: 'utf8mb4',
        cache: true,
        entities: ['**/modules/*/entity'],
        subscribers: [TenantSubscriber],
      },
    },
  },
  cool: {
    eps: true,
    initDB: true,
    initJudge: 'db',
    initMenu: true,
  } as CoolConfig,
} as MidwayConfig;
