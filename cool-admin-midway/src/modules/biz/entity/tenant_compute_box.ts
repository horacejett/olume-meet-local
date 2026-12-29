import { BaseEntity } from '../../base/entity/base';
import { Column, Entity, Index } from 'typeorm';

/**
 * 租户算力盒子配置
 */
@Entity('biz_tenant_compute_box')
export class BizTenantComputeBoxEntity extends BaseEntity {
  @Index({ unique: true })
  @Column({ comment: '算力盒子UUID', length: 64 })
  boxUuid: string;

  @Column({ comment: '算力盒子Secret', type: 'text' })
  boxSecret: string;

  @Column({ comment: '状态 0-禁用 1-启用', default: 1 })
  status: number;

  @Column({ comment: '备注', nullable: true })
  remark: string;
}
