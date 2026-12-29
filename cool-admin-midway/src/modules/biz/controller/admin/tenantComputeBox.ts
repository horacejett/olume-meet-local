import { Body, Get, Inject, Post, Provide } from '@midwayjs/core';
import { BaseController, CoolController } from '@cool-midway/core';
import { BizTenantComputeBoxEntity } from '../../entity/tenant_compute_box';
import { BizTenantComputeBoxService } from '../../service/tenant_compute_box';

/**
 * 租户算力盒子配置
 */
@Provide()
@CoolController({
  api: ['add', 'delete', 'update', 'info', 'list', 'page'],
  entity: BizTenantComputeBoxEntity,
  service: BizTenantComputeBoxService,
})
export class AdminBizTenantComputeBoxController extends BaseController {
  @Inject()
  bizTenantComputeBoxService: BizTenantComputeBoxService;

  @Get('/current', { summary: '当前租户配置' })
  async current() {
    return this.ok(await this.bizTenantComputeBoxService.current());
  }

  @Post('/saveCurrent', { summary: '保存当前租户配置' })
  async saveCurrent(@Body() param) {
    await this.bizTenantComputeBoxService.saveCurrent(param);
    return this.ok();
  }
}
