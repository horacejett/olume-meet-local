import { App, IMidwayApplication, Inject, Provide } from '@midwayjs/core';
import { BaseService, CoolCommException } from '@cool-midway/core';
import { InjectEntityModel } from '@midwayjs/typeorm';
import { In, Like, Repository } from 'typeorm';
import { BizTenantComputeBoxEntity } from '../entity/tenant_compute_box';
import * as crypto from 'crypto';
import * as _ from 'lodash';

/**
 * 租户算力盒子配置
 */
@Provide()
export class BizTenantComputeBoxService extends BaseService {
  @InjectEntityModel(BizTenantComputeBoxEntity)
  bizTenantComputeBoxEntity: Repository<BizTenantComputeBoxEntity>;

  @Inject()
  ctx;

  @App()
  app: IMidwayApplication;

  private isSuperAdmin() {
    return this.ctx?.admin?.username === 'admin';
  }

  private getTenantId(): number {
    const tenantId = this.ctx?.admin?.tenantId;
    if (!tenantId) {
      throw new CoolCommException('当前账号未绑定租户');
    }
    return tenantId;
  }

  private getGlobalKeyCandidates() {
    const list = [
      process.env.BOX_SECRET_KEY,
      this.app.getConfig('keys'),
      'yiheng-default-key',
    ].filter(e => !!e && typeof e === 'string');

    return Array.from(new Set(list));
  }

  private getCryptoKey(keySource: string) {
    return crypto.createHash('sha256').update(keySource).digest();
  }

  private encryptSecret(plainText: string) {
    if (!plainText) {
      throw new CoolCommException('box_secret 不能为空');
    }

    const keySource = this.getGlobalKeyCandidates()[0] || 'yiheng-default-key';
    const iv = crypto.randomBytes(12);
    const cipher = crypto.createCipheriv('aes-256-gcm', this.getCryptoKey(keySource), iv);
    const encrypted = Buffer.concat([cipher.update(plainText, 'utf8'), cipher.final()]);
    const tag = cipher.getAuthTag();
    return `v1:${iv.toString('base64')}:${tag.toString('base64')}:${encrypted.toString('base64')}`;
  }

  private decryptSecret(cipherText: string) {
    if (!cipherText) return '';
    if (!cipherText.startsWith('v1:')) {
      return cipherText;
    }

    const parts = cipherText.split(':');
    if (parts.length !== 4) return '';

    const iv = Buffer.from(parts[1], 'base64');
    const tag = Buffer.from(parts[2], 'base64');
    const encrypted = Buffer.from(parts[3], 'base64');

    for (const keySource of this.getGlobalKeyCandidates()) {
      try {
        const decipher = crypto.createDecipheriv(
          'aes-256-gcm',
          this.getCryptoKey(keySource),
          iv
        );
        decipher.setAuthTag(tag);
        return Buffer.concat([decipher.update(encrypted), decipher.final()]).toString(
          'utf8'
        );
      } catch (error) {
        // 尝试下一个key
      }
    }

    return '';
  }

  private maskSecret(secret: string) {
    if (!secret) return '';
    const v = secret.trim();
    if (v.length <= 6) return '*'.repeat(v.length);
    return `${v.slice(0, 2)}****${v.slice(-2)}`;
  }

  private mapOutput(item: BizTenantComputeBoxEntity) {
    const plainSecret = this.decryptSecret(item.boxSecret);
    return {
      ...item,
      boxSecret: this.maskSecret(plainSecret),
      hasSecret: Boolean(plainSecret),
    };
  }

  private async findOneByIdWithPermission(id: number) {
    const where = this.isSuperAdmin()
      ? { id }
      : { id, tenantId: this.getTenantId() };

    const data = await this.bizTenantComputeBoxEntity.findOneBy(where);

    if (!data) {
      throw new CoolCommException('记录不存在或无权限访问');
    }
    return data;
  }

  async getNextTenantId() {
    const [boxResult] = await this.bizTenantComputeBoxEntity
      .createQueryBuilder('a')
      .select('MAX(a.tenantId)', 'maxTenantId')
      .getRawMany();

    const [userResult] = await this.nativeQuery(
      'SELECT MAX(tenantId) as maxTenantId FROM base_sys_user'
    );

    const maxFromBox = Number(boxResult?.maxTenantId || 0);
    const maxFromUser = Number(userResult?.maxTenantId || 0);
    const currentMax = Math.max(maxFromBox, maxFromUser);
    return currentMax >= 90001 ? currentMax + 1 : 90001;
  }

  async page(query) {
    const { page = 1, size = 20, tenantId, boxUuid, status } = query;
    const where: any = {};

    if (this.isSuperAdmin()) {
      if (tenantId) {
        where.tenantId = Number(tenantId);
      }
    } else {
      where.tenantId = this.getTenantId();
    }

    if (boxUuid) {
      where.boxUuid = Like(`%${boxUuid}%`);
    }

    if (status !== undefined && status !== null && status !== '') {
      where.status = Number(status);
    }

    const [list, total] = await this.bizTenantComputeBoxEntity.findAndCount({
      where,
      order: {
        createTime: 'DESC',
      },
      skip: (Number(page) - 1) * Number(size),
      take: Number(size),
    });

    return {
      list: list.map(e => this.mapOutput(e as BizTenantComputeBoxEntity)),
      pagination: {
        page: Number(page),
        size: Number(size),
        total,
      },
    };
  }

  async list(query) {
    const data = await this.page({
      ...query,
      page: 1,
      size: 1000,
    });
    return data.list;
  }

  async info(id: number) {
    const data = await this.findOneByIdWithPermission(Number(id));
    return this.mapOutput(data);
  }

  async infoByTenantId(tenantId: number) {
    const data = await this.bizTenantComputeBoxEntity.findOneBy({ tenantId });
    return data ? this.mapOutput(data) : null;
  }

  async mapByTenantIds(tenantIds: number[]) {
    const ids = Array.from(new Set((tenantIds || []).filter(Boolean).map(Number)));
    if (_.isEmpty(ids)) {
      return {};
    }

    const list = await this.bizTenantComputeBoxEntity.findBy({
      tenantId: In(ids),
    });

    return list.reduce((map, item) => {
      map[item.tenantId] = this.mapOutput(item);
      return map;
    }, {});
  }

  async saveByTenantId(
    tenantId: number,
    param: Partial<BizTenantComputeBoxEntity> & { boxSecret?: string }
  ) {
    if (!tenantId) {
      throw new CoolCommException('tenant_id 不能为空');
    }

    const current = await this.bizTenantComputeBoxEntity.findOneBy({ tenantId });

    if (!current && !param.boxUuid) {
      throw new CoolCommException('box_uuid 不能为空');
    }

    if (!current && !param.boxSecret) {
      throw new CoolCommException('box_secret 不能为空');
    }

    if (current) {
      current.boxUuid = param.boxUuid || current.boxUuid;
      current.status = param.status ?? current.status;
      current.remark = param.remark ?? current.remark;
      if (param.boxSecret) {
        current.boxSecret = this.encryptSecret(param.boxSecret);
      }
      await this.bizTenantComputeBoxEntity.save(current);
      return current.id;
    }

    const entity = this.bizTenantComputeBoxEntity.create({
      tenantId,
      boxUuid: param.boxUuid,
      boxSecret: this.encryptSecret(param.boxSecret),
      status: param.status ?? 1,
      remark: param.remark,
    });

    const result = await this.bizTenantComputeBoxEntity.save(entity);
    return result.id;
  }

  async add(param: Partial<BizTenantComputeBoxEntity> & { boxSecret?: string }) {
    const isSuper = this.isSuperAdmin();
    const tenantId = isSuper ? await this.getNextTenantId() : this.getTenantId();

    if (!tenantId) {
      throw new CoolCommException('tenant_id 不能为空');
    }

    if (!param.boxUuid) {
      throw new CoolCommException('box_uuid 不能为空');
    }

    if (!param.boxSecret) {
      throw new CoolCommException('box_secret 不能为空');
    }

    const existsTenant = await this.bizTenantComputeBoxEntity.findOneBy({ tenantId });
    if (existsTenant) {
      throw new CoolCommException('该租户已存在算力盒子配置');
    }

    const entity = this.bizTenantComputeBoxEntity.create({
      ...param,
      tenantId,
      boxSecret: this.encryptSecret(param.boxSecret),
    });

    const result = await this.bizTenantComputeBoxEntity.save(entity);
    return result.id;
  }

  async update(param: Partial<BizTenantComputeBoxEntity> & { boxSecret?: string }) {
    if (!param.id) {
      throw new CoolCommException('id 不能为空');
    }

    const current = await this.findOneByIdWithPermission(Number(param.id));
    const payload: any = { ...param };

    if (!this.isSuperAdmin()) {
      payload.tenantId = current.tenantId;
    }

    if (payload.boxSecret) {
      payload.boxSecret = this.encryptSecret(payload.boxSecret);
    } else {
      delete payload.boxSecret;
    }

    const updated = this.bizTenantComputeBoxEntity.merge(current, payload);
    await this.bizTenantComputeBoxEntity.save(updated);
  }

  async delete(ids: number[]) {
    const idList = Array.isArray(ids) ? ids.map(Number) : [Number(ids)];

    if (this.isSuperAdmin()) {
      await this.bizTenantComputeBoxEntity.delete(idList);
      return;
    }

    await this.bizTenantComputeBoxEntity.delete({
      id: In(idList),
      tenantId: this.getTenantId(),
    } as any);
  }

  async current() {
    const tenantId = this.getTenantId();
    const data = await this.bizTenantComputeBoxEntity.findOneBy({ tenantId });
    if (!data) return null;
    return this.mapOutput(data);
  }

  async saveCurrent(param: Partial<BizTenantComputeBoxEntity> & { boxSecret?: string }) {
    const tenantId = this.getTenantId();
    const current = await this.bizTenantComputeBoxEntity.findOneBy({ tenantId });

    if (!param.boxUuid && !current) {
      throw new CoolCommException('box_uuid 不能为空');
    }

    if (!param.boxSecret && !current) {
      throw new CoolCommException('box_secret 不能为空');
    }

    if (current) {
      current.boxUuid = param.boxUuid || current.boxUuid;
      current.status = param.status ?? current.status;
      current.remark = param.remark ?? current.remark;
      if (param.boxSecret) {
        current.boxSecret = this.encryptSecret(param.boxSecret);
      }
      await this.bizTenantComputeBoxEntity.save(current);
      return;
    }

    const entity = this.bizTenantComputeBoxEntity.create({
      tenantId,
      boxUuid: param.boxUuid,
      boxSecret: this.encryptSecret(param.boxSecret),
      status: param.status ?? 1,
      remark: param.remark,
    });

    await this.bizTenantComputeBoxEntity.save(entity);
  }
}
