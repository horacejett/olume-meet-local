import { App, IMidwayApplication, Inject, Provide } from '@midwayjs/core';
import { InjectEntityModel } from '@midwayjs/typeorm';
import { Repository, DataSource } from 'typeorm';
import { BizTenantEmployeeEntity } from '../entity/tenant_employee';
import { BizTenantComputeBoxService } from './tenant_compute_box';
import * as crypto from 'crypto';
import axios from 'axios';

@Provide()
export class BizWxService {
  @InjectEntityModel(BizTenantEmployeeEntity)
  employeeRepo: Repository<BizTenantEmployeeEntity>;

  @Inject()
  bizTenantComputeBoxService: BizTenantComputeBoxService;

  @App()
  app: IMidwayApplication;

  private get appId() {
    return (
      (this.app.getConfig('wechatMini') as any)?.appId ||
      process.env.WECHAT_MINI_APP_ID ||
      ''
    );
  }

  private get appSecret() {
    return (
      (this.app.getConfig('wechatMini') as any)?.appSecret ||
      process.env.WECHAT_MINI_APP_SECRET ||
      ''
    );
  }

  private get mockBoxUrl() {
    return process.env.WX_MOCK_BOX_URL || 'https://mock-box.local';
  }

  private get mockBoxUuid() {
    return process.env.WX_MOCK_BOX_UUID || 'mock-box-001';
  }

  async getSessionKey(
    code: string
  ): Promise<{ sessionKey: string; openid: string }> {
    if (!this.appId || !this.appSecret) {
      throw new Error('请配置 WECHAT_MINI_APP_ID 和 WECHAT_MINI_APP_SECRET');
    }
    const url = `https://api.weixin.qq.com/sns/jscode2session?appid=${this.appId}&secret=${this.appSecret}&js_code=${code}&grant_type=authorization_code`;
    const resp = await axios.get(url);
    const data = resp.data;

    if (data.errcode) {
      throw new Error(
        `微信code2Session失败: errcode=${data.errcode}, errmsg=${data.errmsg}`
      );
    }

    return {
      sessionKey: data.session_key,
      openid: data.openid,
    };
  }

  decryptPhoneNumber(
    sessionKey: string,
    encryptedData: string,
    iv: string
  ): any {
    const key = Buffer.from(sessionKey, 'base64');
    const encrypted = Buffer.from(encryptedData, 'base64');
    const ivBuf = Buffer.from(iv, 'base64');

    const decipher = crypto.createDecipheriv('aes-128-cbc', key, ivBuf);
    decipher.setAutoPadding(true);

    let decrypted = decipher.update(encrypted, undefined, 'utf8');
    decrypted += decipher.final('utf8');

    const result = JSON.parse(decrypted);

    if (result.watermark?.appid !== this.appId) {
      throw new Error('微信数据水印校验失败');
    }

    return result;
  }

  generateSignature(timestamp: number, phone: string, secret: string): string {
    const message = `${timestamp}${phone}${secret}`;
    return crypto.createHmac('sha256', secret).update(message).digest('hex');
  }

  async authorizeAndSign(code: string, encryptedData: string, iv: string) {
    const { sessionKey } = await this.getSessionKey(code);

    const decrypted = this.decryptPhoneNumber(sessionKey, encryptedData, iv);
    const phone = decrypted.phoneNumber;

    if (!phone) {
      throw new Error('解密后手机号为空');
    }

    const employee = await this.employeeRepo.findOne({ where: { phone } });
    if (!employee) {
      throw new Error('该手机号未注册，请先由管理员添加');
    }

    const tenantId = employee.tenantId;

    const dataSource: DataSource = (this.app as any).getDataSource?.('biz');
    if (!dataSource) {
      throw new Error('无法获取数据库连接');
    }

    const boxRaw: any = await dataSource
      .createQueryBuilder()
      .from('biz_tenant_compute_box', 'b')
      .where('b.tenant_id = :tenantId', { tenantId })
      .andWhere('b.status = 1')
      .getRawOne();

    if (!boxRaw) {
      throw new Error('该租户无启用状态的算力盒子');
    }

    const boxUrl = boxRaw.box_url;
    const boxUuid = boxRaw.box_uuid;
    if (!boxUuid) {
      throw new Error('算力盒子未配置 box_uuid');
    }

    const timestamp = Math.floor(Date.now() / 1000);
    const signature = this.generateSignature(timestamp, phone, boxUuid);

    return {
      boxUrl,
      boxUuid,
      timestamp,
      phone,
      signature,
    };
  }

  async mockAuthorizeAndSign(data: {
    phone?: string;
    boxUrl?: string;
    boxUuid?: string;
  }) {
    const phone = data.phone || '13800000000';
    const boxUrl = data.boxUrl || this.mockBoxUrl;
    const boxUuid = data.boxUuid || this.mockBoxUuid;
    const timestamp = Math.floor(Date.now() / 1000);
    const signature = this.generateSignature(timestamp, phone, boxUuid);

    return {
      mock: true,
      boxUrl,
      boxUuid,
      timestamp,
      phone,
      signature,
    };
  }
}
