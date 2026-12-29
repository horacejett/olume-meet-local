<script>
import { reconcileAuthState } from '@/utils/request'

export default {
  onLaunch() {
    // token 与 runtime boxUrl 必须共存亡：
    //   - 未登录（两者皆无）→ 继续走游客模式，无需操作
    //   - 已登录（两者都在）→ 保持现状，直接复用之前换取到的盒子地址
    //   - 状态不一致（缺任一方）→ 一键清理回游客，避免把本盒子 JWT 发往错的盒子
    const result = reconcileAuthState()
    if (result === 'cleaned_orphan_token') {
      // 仅做日志，避免打扰用户：下次用户触发需要鉴权的动作时会走既有的授权引导
      console.info('[auth] token 与 boxUrl 状态不一致，已回落游客模式')
    } else if (result === 'cleaned_orphan_base') {
      console.info('[auth] 清理了无 token 支撑的孤立 boxUrl')
    }
  },
  onShow() {},
  onHide() {
    // noop
  },
}
</script>

<style>
page {
  font-family: -apple-system, BlinkMacSystemFont, 'Helvetica Neue', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
  font-size: 28rpx;
  color: #0f172a;
  background-color: #f0f4f8;
  /* 仅允许上下滚动，禁止页面左右滑动（装饰元素溢出导致的横向偏移） */
  max-width: 100%;
  overflow-x: hidden;
}
</style>
