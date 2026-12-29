// components/privacy-dialong/privacy-dialong.js
import logs from '../../utils/logs'
import Toast from '../../utils/toast'
Component({
  /**
   * 组件的属性列表
   */
  properties: {
    visible: {
      type: Boolean,
      value: false
    }
  },

  /**
   * 组件的初始数据
   */
  data: {

  },

  /**
   * 组件的方法列表
   */
  methods: {
    openPrivacyContract() {
      wx.openPrivacyContract({
        success: res => {},
        fail: res => {}
      })
    },
    handleAgreePrivacyAuthorization() {
      // 用户同意隐私协议事件回调
      // 用户点击了同意，之后所有已声明过的隐私接口和组件都可以调用了
      this.triggerEvent("agress", '')
    },
    onCancel() {
      this.triggerEvent("unAgerss", "")
      this.setData({
        visible: false,
      })
    },
    // onAffirm() {
    //   this.setData({
    //     visible: false,
    //   })
    // }
  }
})