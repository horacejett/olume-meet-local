import { BaseEntity } from '../../base/entity/base';
import { Column, Entity, Index } from 'typeorm';

/**
 * 租户员工（仅手机号记录）
 */
@Entity('biz_tenant_employee')
@Index('idx_tenant_phone', ['tenantId', 'phone'], { unique: true })
export class BizTenantEmployeeEntity extends BaseEntity {
  @Column({ comment: '员工手机号', length: 20 })
  phone: string;

  @Column({ comment: '备注', nullable: true, length: 255 })
  remark: string;
}
