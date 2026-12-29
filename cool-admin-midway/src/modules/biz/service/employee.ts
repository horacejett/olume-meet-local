import { Inject, Provide } from '@midwayjs/core';
import { BaseService, CoolCommException } from '@cool-midway/core';
import { InjectEntityModel } from '@midwayjs/typeorm';
import { In, Like, Repository } from 'typeorm';
import { BizTenantEmployeeEntity } from '../entity/tenant_employee';

@Provide()
export class BizEmployeeService extends BaseService {
  @InjectEntityModel(BizTenantEmployeeEntity)
  bizTenantEmployeeEntity: Repository<BizTenantEmployeeEntity>;

  @Inject()
  ctx;

  private isSuperAdmin() {
    return this.ctx.admin.username === 'admin';
  }

  private getTenantId() {
    const tenantId = this.ctx.admin.tenantId;
    if (!tenantId) {
      throw new CoolCommException('当前账号未绑定租户');
    }
    return Number(tenantId);
  }

  async page(query) {
    const { page = 1, size = 20, phone } = query;
    const where: any = {};

    if (!this.isSuperAdmin()) {
      where.tenantId = this.getTenantId();
    } else if (query.tenantId) {
      where.tenantId = Number(query.tenantId);
    }

    if (phone) {
      where.phone = Like(`%${phone}%`);
    }

    const [list, total] = await this.bizTenantEmployeeEntity.findAndCount({
      where,
      order: { createTime: 'DESC' },
      skip: (Number(page) - 1) * Number(size),
      take: Number(size),
    });

    return {
      list,
      pagination: {
        page: Number(page),
        size: Number(size),
        total,
      },
    };
  }

  async list(query) {
    return (await this.page({ ...query, page: 1, size: 1000 })).list;
  }

  async info(id: number) {
    const where: any = { id: Number(id) };
    if (!this.isSuperAdmin()) {
      where.tenantId = this.getTenantId();
    }
    const data = await this.bizTenantEmployeeEntity.findOneBy(where);
    if (!data) {
      throw new CoolCommException('记录不存在或无权限访问');
    }
    return data;
  }

  async add(param: Partial<BizTenantEmployeeEntity>) {
    if (this.isSuperAdmin()) {
      throw new CoolCommException('超级管理员不能新增员工');
    }
    if (!param.phone) {
      throw new CoolCommException('手机号不能为空');
    }
    if (!/^1\d{10}$/.test(param.phone)) {
      throw new CoolCommException('手机号格式不正确');
    }
    const tenantId = this.getTenantId();

    const exists = await this.bizTenantEmployeeEntity.findOneBy({
      tenantId,
      phone: param.phone,
    });
    if (exists) {
      throw new CoolCommException('该手机号已存在');
    }

    const entity = this.bizTenantEmployeeEntity.create({
      tenantId,
      phone: param.phone,
      remark: param.remark,
    });
    const result = await this.bizTenantEmployeeEntity.save(entity);
    return result.id;
  }

  async update(param: Partial<BizTenantEmployeeEntity>) {
    if (!param.id) {
      throw new CoolCommException('id 不能为空');
    }
    const current = await this.info(Number(param.id));

    if (param.phone && !/^1\d{10}$/.test(param.phone)) {
      throw new CoolCommException('手机号格式不正确');
    }
    if (param.phone && param.phone !== current.phone) {
      const exists = await this.bizTenantEmployeeEntity.findOneBy({
        tenantId: current.tenantId,
        phone: param.phone,
      });
      if (exists) {
        throw new CoolCommException('该手机号已存在');
      }
    }

    const payload = this.bizTenantEmployeeEntity.merge(current, {
      phone: param.phone || current.phone,
      remark: param.remark ?? current.remark,
    });
    await this.bizTenantEmployeeEntity.save(payload);
  }

  async delete(ids: number[]) {
    const idList = Array.isArray(ids) ? ids.map(Number) : [Number(ids)];
    if (this.isSuperAdmin()) {
      await this.bizTenantEmployeeEntity.delete({ id: In(idList) });
      return;
    }
    await this.bizTenantEmployeeEntity.delete({
      id: In(idList),
      tenantId: this.getTenantId(),
    } as any);
  }
}
