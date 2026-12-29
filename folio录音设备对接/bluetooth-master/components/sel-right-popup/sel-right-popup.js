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
    navTop: {
      type: Number,
      value: 0
    },
  },
  data: { 
    daStr: '1', 
    scStr: '1', 
    goodsName:''
  },
  lifetimes: {
    created: function () {

    },
    attached: function () {

    },
    ready: function () {

    },
    detached: function () {

    },
    error: function (err) {

    }
  },
  /**
   * 组件的方法列表
   */
  methods: {
    colseClick(){
      this.setData({
        visible: false
      })
    }, 
    onVisibleChange(e){
      this.setData({
        visible: e.detail.visible
      })
    }, 
    doClick(e) {
      const index = e.currentTarget.dataset.index
      this.triggerEvent("doAffirm", index) 
      this.setData({
        daStr: index,
        visible: false
      })
    },  
    scClick(e) {
      const index = e.currentTarget.dataset.index
      this.triggerEvent("scAffirm", index) 
      this.setData({
        scStr: index,
        visible: false
      })
    },  
    delClick(e) { 
      this.triggerEvent("delAffirm", '') 
      this.setData({ 
        visible: false
      })
    },  
    onInputChang(e) {
      this.triggerEvent("searchAffirm",  e.detail.value) 
      this.setData({
        goodsName: e.detail.value
      })
    }, 
  }
})