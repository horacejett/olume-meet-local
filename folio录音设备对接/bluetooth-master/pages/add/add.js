// pages/add/add.js
import {
  setHasLogin,
  getHasLogin,
  setUserPower,
  getOpenID,
  setUserName,
  getNstUserInfo,
  getUserInfo
} from '../../utils/storage.js'
import {
  Debounce
} from '../../utils/validate.js'
import {
  devicdInfo,
  getNoticeLists,
  getAppletChartList
} from '../../utils/servce'
import Toast from '../../utils/toast'
import logs from '../../utils/logs'
import common from '../../utils/common'
import md5 from '../../utils/md5'
import BluetoothPermission from '../../utils/bluetoothPermission.js';

var eventbus = require('../../utils/eventbus.js')
var _this
Page({

  /**
   * 页面的初始数据
   */
  data: {
    menus: [{
        id: '1',
        icon: 'translate',
        name: '实时翻译'
      },
      {
        id: '2',
        icon: 'audio',
        name: '录音'
      },
      {
        id: '3',
        icon: 'assignment-code',
        name: '实时转写'
      },
      {
        id: '4',
        icon: 'assignment-user',
        name: 'AI名片'
      }
    ]
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    _this = this

  },

  /**
   * 生命周期函数--监听页面初次渲染完成
   */
  onReady() {

  },

  /**
   * 生命周期函数--监听页面显示
   */
  onShow() {

  },
  onClick(e) {
    const informationObj = getApp().globalData.informationObj
    if (!informationObj || !informationObj.deviceName) {
      Toast.info('请先连接蓝牙设备！')
      return
    }
    const id = e.currentTarget.dataset.index
    switch (id) { 
      case '1': // 实时翻译
      Toast.info('待开发') 
        // wx.navigateTo({
        //   url: '/pagezj/pages/translates/translates',
        // })
        break;
      case '2': // 录音
        wx.navigateTo({
          url: '/pagezj/pages/recording/recording',
        })
        break;
      case '3': // 实时转写
      
      Toast.info('待开发') 
        // wx.navigateTo({
        //   url: '/pagezj/pages/transfer/transfer',
        // })
        break;
      case '4': // AI名片
      
      Toast.info('待开发') 
        // wx.navigateTo({
        //   url: '/pagezj/pages/aicard/aicard',
        // })
        break;
    }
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