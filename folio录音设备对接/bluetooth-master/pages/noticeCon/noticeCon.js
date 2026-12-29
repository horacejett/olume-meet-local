// pageT/pages/noticeCon/index.js

var eventbus = require('../../utils/eventbus.js')
import { 
} from '../../utils/storage.js'
import {
  getNoticeDetails 
} from '../../utils/servce'
import Toast from '../../utils/toast'
import logs from '../../utils/logs'
import common from '../../utils/common'
import {
  Debounce
} from '../../utils/validate.js'
var _this
Page({

    /**
     * 页面的初始数据 
     */
    data: {
      noticeId: '',
      obj:{}
    },

    /**
     * 生命周期函数--监听页面加载
     */
    onLoad(options) {
      this.setData({
        obj: getApp().globalData.object,
        noticeId: options.noticeId
      }) 
    },

    /**
     * 生命周期函数--监听页面初次渲染完成
     */
    onReady() {
      // this.getNoticeDetails()
    },

    /**
     * 生命周期函数--监听页面显示
     */
    onShow() {

    },
    getNoticeDetails() { 
      var prm = {
        noticeId: this.data.noticeId
      }
      logs.info('公告详情参数=' + JSON.stringify(prm))
      getNoticeDetails(prm).then((json) => { 
        logs.info('公告-详情返回=' + JSON.stringify(json))
        if (json.code === 200) {
           this.setData({
            obj: json.data
           })
        } else {
          Toast.info(json.msg);
        }
      }).catch((res) => { 
        Toast.info('连接超时！')
      });
    },
    /**
     * 生命周期函数--监听页面隐藏
     */
    onHide() {

    },

    /**
     * 生命周期函数--监听页面卸载
     */
    onUnload() {

    },

    /**
     * 页面相关事件处理函数--监听用户下拉动作
     */
    onPullDownRefresh() {

    },

    /**
     * 页面上拉触底事件的处理函数
     */
    onReachBottom() {

    },

    /**
     * 用户点击右上角分享
     */
    onShareAppMessage() {

    }
})