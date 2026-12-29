import common from '../../utils/common'
import Toast from '../../utils/toast'
Component({
  /**
   * 组件的属性列表
   */
  properties: {
    visible: {
      type: Boolean,
      value: false
    }, 
    deviceList: {
      type: Array,
      value:[]
    }
  },
  data: { 
    url: 'https://zjdrzsl.oss-cn-hangzhou.aliyuncs.com/uploads/2026/02/10/66c4f364-4a2b-4537-92cd-9983006699a8',
    current:0
  },
  /**
   * 组件的方法列表
   */
  methods: {
    onSwiperChange(e){ 
      console.log(e.detail.current)
      this.setData({
        current: e.detail.current
      })
    },
    onCancel() {
      this.triggerEvent("cancel", {})
      this.setData({
        visible: false,
      })
    },
    onAffirm(e) {
      const p = this.data.deviceList[this.data.current]
      this.triggerEvent("chAffirm", p)
      this.setData({
        visible: false,
      })
    }
  }
})