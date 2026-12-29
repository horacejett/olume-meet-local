// components/empty/index.js

Component({
  /**
   * 组件的属性列表
   */
  properties: {
    obj: {
      type: Object,
      value: {}
    },
    checkState: {
      type: Array,
      value: []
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
    bgClick() {
      this.triggerEvent("bgClick", this.data.obj)
    },
    detailsClick(e) {
      this.triggerEvent("detailsClick", this.data.obj)
    },
    isClick() {
      this.triggerEvent("isClick", this.data.obj)
    },
  }
})
