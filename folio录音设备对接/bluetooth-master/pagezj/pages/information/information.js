// pagezj/pages/information/information.js
var eventbus = require('../../../utils/eventbus.js')
import {
  setHasLogin,
  setPhone,
  setUserName,
  setLoginRole,
  setUserPower,
  getUserInfo,
  getAccessToken,
  getNstUserInfo
} from '../../../utils/storage.js'
import {
  getTransactionListNew,
  getGoodsList
} from '../../../utils/servce'
import Toast from '../../../utils/toast'
import logs from '../../../utils/logs'
import common from '../../../utils/common'
import md5 from '../../../utils/md5'

const app = getApp();

Page({

  /**
   * 页面的初始数据
   */
  data: {
    obj: {},
    // 样式字符串
    percent: 0,
    comdFile: 'aa55 01 810C 0001 0000', // 获取离线数据
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    this.setData({
      obj: getApp().globalData.informationObj
    })
    this.calculatePercent();
  },
  // 发送数据  
  sendCommand(str) {
    // 根据命令计算crc值  
    const crc = common.crc16Modbus(str)
    console.log(crc)
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${str} ${crc}`)
      .then(() => {
        console.log('指令发送成功');
      })
      .catch(err => {
        console.error('发送失败:', err);
      });
  },
  handleChange(e) {  
    getApp().globalData.informationObj.ledStatus = e.detail.value;
    if(e.detail.value ){
      this.sendCommand(this.data.comdFile+' 01');
      Toast.info('录音蓝灯已开启')
    }else{
      this.sendCommand(this.data.comdFile+' 00');
      Toast.info('录音蓝灯已隐藏') 
    } 
  },
  // 更新所有样式 
  calculatePercent() {
    const total = this.data.obj.totalMemoryBytes
    const used = this.data.obj.freeMemoryBytes

    // 计算百分比（四舍五入到整数）
    const percent = Math.round(((total - used) / total) * 100);

    // 更新数据
    this.setData({
      percent: percent,
    });
  },
  // 设置百分比（外部调用）
  setPercent(value) {
    const percent = Math.max(0, Math.min(100, value));
    this.setData({
      percent
    });
  },
  disconnectClick() {
    Toast.info('正在断开连接...')
    eventbus.pub('disconnect', {})
    setTimeout(() => {
      wx.navigateBack({
        delta: 1
      })
    }, 1000)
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