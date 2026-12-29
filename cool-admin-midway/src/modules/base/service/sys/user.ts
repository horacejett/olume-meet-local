import { Inject, InjectClient, Provide } from '@midwayjs/core';
import { BaseService, CoolCommException } from '@cool-midway/core';
import { InjectEntityModel } from '@midwayjs/typeorm';
import { Equal, In, Repository } from 'typeorm';
import { BaseSysUserEntity } from '../../entity/sys/user';
import { BaseSysPermsService } from './perms';
import * as _ from 'lodash';
import { BaseSysUserRoleEntity } from '../../entity/sys/user_role';
import * as md5 from 'md5';
import { BaseSysDepartmentEntity } from '../../entity/sys/department';
import { CachingFactory, MidwayCache } from '@midwayjs/cache-manager';
import { BaseSysRoleEntity } from '../../entity/sys/role';
import { BizTenantComputeBoxService } from '../../../biz/service/tenant_compute_box';

/**
 * 系统用户
 */
@Provide()
export class BaseSysUserService extends BaseService {
  @InjectEntityModel(BaseSysUserEntity)
  baseSysUserEntity: Repository<BaseSysUserEntity>;

  @InjectEntityModel(BaseSysUserRoleEntity)
  baseSysUserRoleEntity: Repository<BaseSysUserRoleEntity>;

  @InjectEntityModel(BaseSysDepartmentEntity)
  baseSysDepartmentEntity: Repository<BaseSysDepartmentEntity>;

  @InjectClient(CachingFactory, 'default')
  midwayCache: MidwayCache;

  @Inject()
  baseSysPermsService: BaseSysPermsService;

  @Inject()
  bizTenantComputeBoxService: BizTenantComputeBoxService;

  @Inject()
  ctx;

  private isSuperAdmin(): boolean {
    return this.ctx.admin.username === 'admin';
  }

  private assertSuperAdmin() {
    if (!this.isSuperAdmin()) {
      throw new CoolCommException('无权限操作');
    }
  }

  private async attachBoxConfig(list: any[]) {
    if (_.isEmpty(list)) {
      return;
    }

    const boxMap = await this.bizTenantComputeBoxService.mapByTenantIds(
      list.map(e => e.tenantId)
    );

    list.forEach(e => {
      const box = boxMap[e.tenantId];
      e.boxUuid = box?.boxUuid || '';
      e.boxSecret = box?.boxSecret || '';
      e.hasBoxSecret = box?.hasSecret || false;
    });
  }

  /**
   * 分页查询
   * @param query
   */
  async page(query) {
    const { keyWord, status, departmentIds = [] } = query;
    this.assertSuperAdmin();

    const sql = `
        SELECT
            a.id,a.tenantId,a.name,a.nickName,a.headImg,a.email,a.remark,a.status,a.createTime,a.updateTime,a.username,a.phone,a.departmentId,
            b.name as "departmentName"
        FROM
            base_sys_user a
            LEFT JOIN base_sys_department b on a.departmentId = b.id
        WHERE 1 = 1
            ${this.setSql(
              !_.isEmpty(departmentIds),
              'and a.departmentId in (?)',
              [departmentIds]
            )}
            ${this.setSql(status, 'and a.status = ?', [status])}
            ${this.setSql(keyWord, 'and (a.name LIKE ? or a.username LIKE ?)', [
              `%${keyWord}%`,
              `%${keyWord}%`,
            ])}
            ${this.setSql(true, 'and a.username != ?', ['admin'])}
            ${this.setSql(
              query.tenantId,
              'and a.tenantId = ?',
              [Number(query.tenantId)]
            )}
            and a.tenantId is not null`;
    const result = await this.sqlRenderPage(sql, query);
    await this.attachBoxConfig(result.list);
    // 匹配角色
    if (!_.isEmpty(result.list)) {
      const userIds = result.list.map(e => e.id);
      const roles: BaseSysRoleEntity[] = await this.nativeQuery(
        'SELECT b.name, a.userId, a.roleId FROM base_sys_user_role a LEFT JOIN base_sys_role b ON a.roleId = b.id WHERE a.userId in (?) ',
        [userIds]
      );
      result.list.forEach(e => {
        const arr = roles.filter(a => a.userId == e.id);

        e['roleIds'] = arr.map(a => Number((a as any).roleId));
        e['roleName'] = arr.map(a => a.name).join(',');
      });
    }
    return result;
  }

  /**
   * 移动部门
   * @param departmentId
   * @param userIds
   */
  async move(departmentId, userIds) {
    this.assertSuperAdmin();
    await this.baseSysUserEntity.update({ id: In(userIds) }, { departmentId });
  }

  /**
   * 获得个人信息
   */
  async person(userId) {
    const info = await this.baseSysUserEntity.findOneBy({
      id: Equal(userId),
    });
    delete info?.password;
    return info;
  }

  /**
   * 更新用户角色关系
   * @param user
   */
  async updateUserRole(user) {
    if (_.isEmpty(user.roleIdList)) {
      return;
    }
    if (user.username === 'admin') {
      throw new CoolCommException('非法操作~');
    }
    await this.baseSysUserRoleEntity.delete({ userId: user.id });
    if (user.roleIdList) {
      for (const roleId of user.roleIdList) {
        await this.baseSysUserRoleEntity.save({ userId: user.id, roleId });
      }
    }
    await this.baseSysPermsService.refreshPerms(user.id);
  }

  /**
   * 新增
   * @param param
   */
  async add(param) {
    this.assertSuperAdmin();

    const exists = await this.baseSysUserEntity.findOneBy({
      username: param.username,
    });
    if (!_.isEmpty(exists)) {
      throw new CoolCommException('用户名已经存在~');
    }

    if (!param.boxUuid) {
      throw new CoolCommException('盒子UUID不能为空');
    }
    if (!param.boxSecret) {
      throw new CoolCommException('密钥不能为空');
    }
    param.tenantId = await this.bizTenantComputeBoxService.getNextTenantId();

    // 使用事务确保原子性
    const dataSource = this.getOrmManager();
    await dataSource.transaction(async manager => {
      param.password = md5(param.password);

      const userRepo = manager.getRepository(BaseSysUserEntity);
      const user = userRepo.create(param as any);
      const savedUser = await userRepo.save(user as any);
      param.id = (savedUser as any).id;

      const userRoleRepo = manager.getRepository(BaseSysUserRoleEntity);
      if (!_.isEmpty(param.roleIdList)) {
        await userRoleRepo.delete({ userId: param.id });
        for (const roleId of param.roleIdList) {
          await userRoleRepo.save({ userId: param.id, roleId });
        }
      }

      await this.bizTenantComputeBoxService.saveByTenantId(param.tenantId, param);
    });

    return param.id;
  }

  /**
   * 根据ID获得信息
   * @param id
   */
  public async info(id) {
    this.assertSuperAdmin();
    const where: any = { id };
    const info = await this.baseSysUserEntity.findOneBy(where);
    if (!info) {
      throw new CoolCommException('用户不存在或无权限访问');
    }
    const userRoles = await this.nativeQuery(
      'select a.roleId from base_sys_user_role a where a.userId = ?',
      [id]
    );
    const department = await this.baseSysDepartmentEntity.findOneBy({
      id: info.departmentId,
    });
    if (info) {
      delete info.password;
      if (userRoles) {
        info.roleIdList = userRoles.map(e => {
          return parseInt(e.roleId);
        });
      }
    }
    delete info.password;
    if (department) {
      info.departmentName = department.name;
    }
    const box = await this.bizTenantComputeBoxService.infoByTenantId(info.tenantId);
    if (box) {
      (info as any).boxUuid = box.boxUuid;
      // 编辑时不回填脱敏密钥，避免把“ab****yz”这类展示值写回数据库。
      (info as any).boxSecret = '';
      (info as any).hasBoxSecret = box.hasSecret;
    }
    return info;
  }

  /**
   * 修改个人信息
   * @param param
   */
  public async personUpdate(param) {
    param.id = this.ctx.admin.userId;
    if (!_.isEmpty(param.password)) {
      param.password = md5(param.password);
      const oldPassword = md5(param.oldPassword);
      const userInfo = await this.baseSysUserEntity.findOneBy({ id: param.id });
      if (!userInfo) {
        throw new CoolCommException('用户不存在');
      }
      if (oldPassword !== userInfo.password) {
        throw new CoolCommException('原密码错误');
      }
      param.passwordV = userInfo.passwordV + 1;
      await this.midwayCache.set(
        `admin:passwordVersion:${param.id}`,
        param.passwordV
      );
    } else {
      delete param.password;
    }
    await this.baseSysUserEntity.save(param);
  }

  /**
   * 修改
   * @param param 数据
   */
  async update(param) {
    this.assertSuperAdmin();

    if (param.id && param.username === 'admin') {
      throw new CoolCommException('非法操作~');
    }
    const tenantUser = await this.baseSysUserEntity.findOneBy({ id: param.id });
    if (!tenantUser) {
      throw new CoolCommException('用户不存在或无权限访问');
    }
    param.tenantId = tenantUser.tenantId;
    if (!_.isEmpty(param.password)) {
      param.password = md5(param.password);
      const userInfo = await this.baseSysUserEntity.findOneBy({ id: param.id });
      if (!userInfo) {
        throw new CoolCommException('用户不存在');
      }
      param.passwordV = userInfo.passwordV + 1;
      await this.midwayCache.set(
        `admin:passwordVersion:${param.id}`,
        param.passwordV
      );
    } else {
      delete param.password;
    }
    if (param.status === 0) {
      await this.forbidden(param.id);
    }
    await this.baseSysUserEntity.save(param);
    await this.updateUserRole(param);
    await this.bizTenantComputeBoxService.saveByTenantId(param.tenantId, param);
  }

  /**
   * 删除
   * @param ids 用户ID
   */
  async delete(ids) {
    this.assertSuperAdmin();
    const idList = Array.isArray(ids) ? ids : [ids];
    const users = await this.baseSysUserEntity.findBy({ id: In(idList) });
    if (users.some(e => e.username === 'admin')) {
      throw new CoolCommException('非法操作~');
    }

    await this.baseSysUserEntity.delete({
      id: In(idList),
    });
  }

  /**
   * 禁用用户
   * @param userId
   */
  async forbidden(userId) {
    await this.midwayCache.del(`admin:token:${userId}`);
  }
}
