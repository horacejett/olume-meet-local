export default {
  //发送给朋友
  onShareAppMessage(res) { 
    return {
      title: '裕隆',
      path: '/pages/login/login'
    }
  },

  //分享到朋友圈
  onShareTimeline(res) { 
    return {
      title: '裕隆',
      path: '/pages/login/login'
    }
  }
}