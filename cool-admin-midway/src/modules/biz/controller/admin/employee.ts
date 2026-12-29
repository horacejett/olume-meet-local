import { BaseController, CoolController } from '@cool-midway/core';
import { Provide } from '@midwayjs/core';
import { BizTenantEmployeeEntity } from '../../entity/tenant_employee';
import { BizEmployeeService } from '../../service/employee';

/**
 * 租户员工（仅手机号）
 */
@Provide()
@CoolController({
  api: ['add', 'delete', 'update', 'info', 'list', 'page'],
  entity: BizTenantEmployeeEntity,
  service: BizEmployeeService,
})
export class AdminBizEmployeeController extends BaseController {}
