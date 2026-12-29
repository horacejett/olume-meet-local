// pageO/pages/myInfo/myInfo.js
import {
  getUserInfo,
  getNickname,
  getHead
} from '../../utils/storage.js'
Page({

  /**
   * 页面的初始数据
   */
  data: {
    type: '0',
    imageSrc: '../../image/emp_per_icon3.png',
    nickName: '',
    mobilePhoneNo: '',
    isVip: false, // 是否完成实名认证
    vName:'' // 实名认证人
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    this.setData({
      type: options.type
    })
  },

  /**
   * 生命周期函数--监听页面初次渲染完成
   */
  onReady() {
    this.setData({
      imageSrc: getHead(),
      nickName: getUserInfo('nickName'),
      mobilePhoneNo: getUserInfo('mobilePhoneNo'),
      isVip: getUserInfo('isAuthenticated') ,
      vName: getUserInfo('customerCname')
    })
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
  onShareTimeline(){

  },
  onShareAppMessage() {

  }
})