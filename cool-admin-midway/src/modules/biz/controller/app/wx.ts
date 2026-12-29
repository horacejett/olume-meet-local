import { Body, Inject, Post, Provide } from '@midwayjs/core';
import {
  BaseController,
  CoolController,
  CoolUrlTag,
  TagTypes,
  CoolTag,
} from '@cool-midway/core';
import { BizWxService } from '../../service/wx';

@Provide()
@CoolUrlTag()
@CoolController('/app/wx')
export class BizWxController extends BaseController {
  @Inject()
  bizWxService: BizWxService;

  @CoolTag(TagTypes.IGNORE_TOKEN)
  @Post('/phone', { summary: '微信手机号授权并获取盒子签名' })
  async authorizePhone(
    @Body() body: { code: string; encryptedData: string; iv: string }
  ) {
    const { code, encryptedData, iv } = body;

    if (!code || !encryptedData || !iv) {
      return this.fail('参数不完整，需要 code, encryptedData, iv');
    }

    const result = await this.bizWxService.authorizeAndSign(
      code,
      encryptedData,
      iv
    );
    return this.ok(result);
  }

  @CoolTag(TagTypes.IGNORE_TOKEN)
  @Post('/phone/mock', { summary: 'Mock手机号授权并获取盒子签名（前端联调）' })
  async mockAuthorizePhone(
    @Body() body: { phone?: string; boxUrl?: string; boxUuid?: string }
  ) {
    const result = await this.bizWxService.mockAuthorizeAndSign(body || {});
    return this.ok(result);
  }
}
