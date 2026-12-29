
Component({
  /**
   * 组件的属性列表
   */
  properties: {

    info: {
      type: Array,
      value: []
    },
    selIndex:{
      type: Number,
      value: 0
    },
    pageType:{
      type: String,
      value: '0'
    }
    
  },
  /**
   * 组件的初始数据
   */
  data: {
  },

  lifetimes: {
    // 组件生命周期函数-在组件布局完成后执行
    ready() {
   
    },
    // 组件生命周期函数-在组件实例被从页面节点树移除时执行
    detached() {
  
    }
  },

  /**
   * 组件的方法列表
   */
  methods: {
    onClick(event) {
      // console.log(event.currentTarget.dataset.index)
      // this.setData({
      //   selIndex : event.currentTarget.dataset.index
      // })

      this.triggerEvent("onClick",  event.currentTarget.dataset.index)
    }
  }

})
