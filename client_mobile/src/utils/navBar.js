/**
 * 微信小程序自定义导航栏尺寸（状态栏 + 胶囊按钮区域）
 */
export function getNavBarMetrics() {
  let statusBarHeight = 20
  let navBarHeight = 64
  let capsuleRightMargin = 0

  try {
    const sys = uni.getSystemInfoSync()
    if (sys && sys.statusBarHeight) statusBarHeight = sys.statusBarHeight
    navBarHeight = statusBarHeight + 44
  } catch (e) {
    /* ignore */
  }

  // #ifdef MP-WEIXIN || MP-BAIDU || MP-TOUTIAO || MP-QQ
  try {
    if (typeof uni.getMenuButtonBoundingClientRect === 'function') {
      const rect = uni.getMenuButtonBoundingClientRect() || {}
      if (rect.top && rect.height) {
        navBarHeight = (rect.top - statusBarHeight) * 2 + rect.height + statusBarHeight
        const sys = uni.getSystemInfoSync ? uni.getSystemInfoSync() : {}
        const screenWidth = Number(sys && sys.screenWidth) || rect.right + rect.left
        capsuleRightMargin = Math.max(0, screenWidth - rect.left + 8)
      }
    }
  } catch (e) {
    /* ignore */
  }
  // #endif

  return { statusBarHeight, navBarHeight, capsuleRightMargin }
}
