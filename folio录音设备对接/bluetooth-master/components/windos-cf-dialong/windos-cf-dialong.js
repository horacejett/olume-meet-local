// distribution/components/purchase-dialog/index.js
import logs from '../../utils/logs'
Component({
  /**
   * 组件的属性列表
   */
  properties: {
    purchaseType: {
      type: Number,
      value: 0
    },
    visible: {
      type: Boolean,
      value: false
    },
    types: {
      type: Number,
      value: 0
    },
    info: {
      type: Object,
      value: {},
      observer(val) {
        logs.info('val.quantity', val)
        // this.setData({
        //   number: val.quantity
        // })
      }
    }
  },

  /**
   * 组件的初始数据
   */
  data: {
    isShow: false,
    click: "",
    number: 0
  },

  /**
   * 组件的方法列表
   */
  methods: {
    onCancel() {
      this.triggerEvent("chCancel", "cancel")
      this.setData({ visible: false, click: "cancel" })
    },
    onAffirm() {
      this.triggerEvent("chAffirm", this.data.types)
      this.setData({ visible: false, click: "affirm" })
    },
    handleChange(e) {
      const { value } = e.detail;
      this.setData({ number: value })
    }
  }
})
