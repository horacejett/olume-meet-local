// pages/login.js
import WXBizDataCrypt from '../../utils/RdWXBizDataCrypt.js'
var eventbus = require('../../utils/eventbus.js')
import {
  setHasLogin,
  setPhone,
  setSessionKey,
  getSessionKey,
  setOpenID,
  setNstUserInfo,
  setUserName,
  setAccessToken,
  setUserInfo,
  setUserPower,
  getUserInfo,
  getUserPower,
} from '../../utils/storage.js'
import {
  getAppId,
  getCode,
  getToken,
  getUserInfos,
  getRelationship,
  getMerchAppLogin,
  getCardList
} from '../../utils/servce'
import Toast from '../../utils/toast'
import logs from '../../utils/logs'
import common from '../../utils/common'
import md5 from '../../utils/md5'

var _this

Page({

  /**
   * 页面的初始数据
   */
  data: {
    type: '',
    roles: '1', // 0:微信一键登录 1：手机验证码登录
    isAggerss: false, // 是否同意
    isDisabled: true,
    nickName: '',
    isLogin: false,
    disableGetCode: false, //是否显示验证码
    phoneError: false,
    passwordType: "password",
    passwordIcon: "browse",
    username: "",
    password: "",
    getCodeText: '获取验证码',
    countdown: 60,
    isChecked: false,
    visible: false,
    result: 0, // 用于区分事件
    pAcc: true,
    dialogInfo: {
      title: '重要提示',
      msg: ''
    },
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    _this = this
    this.setData({
      type: options.type
    })
  },

  /**
   * 生命周期函数--监听页面初次渲染完成
   */
  onReady() {
    this.getOpenId()
  },
  onGoBack() {
    wx.redirectTo({
      url: '/pageF/pages/home/index',
    })
  },
  getPhoneAcc() {
    this.setData({
      visible: true
    })
  },
  onDialogChange() {
    this.setData({
      pAcc: true
    })
  },
  userClick() {
    wx.navigateTo({
      url: '../agreement/agreement?type=0',
    })
  },
  arrgClick() {
    wx.navigateTo({
      url: '../agreement/agreement?type=1',
    })
  },
  getToggle(e) {
    this.setData({
      roles: e.currentTarget.dataset.type
    })
  },
  sendCodeClick() {
    if (this.data.disableGetCode) {
      return
    }
    if (common.isNull(this.data.username)) {
      Toast.info("请输入手机号！")
      return
    }

    if (!common.validatePhoneNumber(this.data.username)) {
      Toast.info("手机号有误！")
      return
    }

    // 禁用按钮
    this.setData({
      disableGetCode: true
    });
    this.getSmsCode()
  },
  // 开始倒计时
  startCountdown: function () {
    let countdown = this.data.countdown;
    const timer = setInterval(() => {
      countdown--;
      if (countdown <= 0) {
        // 倒计时结束，恢复按钮状态
        clearInterval(timer);
        this.setData({
          disableGetCode: false,
          getCodeText: '获取短信验证码',
          countdown: 60 // 重置倒计时
        });
      } else {
        // 更新按钮文本显示剩余时间
        this.setData({
          getCodeText: countdown + '秒后重新发送'
        });
      }
    }, 1000);
  },
  onChangUser(e) {
    logs.info("e=" + e.detail.value)
    this.setData({
      username: e.detail.value,
    });
  },
  onChangPsw(e) {
    logs.info("e=" + e.detail.value)
    this.setData({
      password: e.detail.value,
    });
  },
  onRadioChange(e) {
    logs.info("onRadioChange=" + e.detail.checked)
    this.setData({
      isChecked: e.detail.checked,
    });
  },
  btnClick() {
    if (this.data.isChecked) {
      return
    }
    Toast.info("请阅读并勾选用户协议！")
  },
  getPhoneNumber(e) {
    logs.info("e=" + JSON.stringify(e))
    if (e.detail.errMsg == "getPhoneNumber:ok") {
      var appId = getAppId();
      var sessionKey = getSessionKey();
      var encryptedData = e.detail.encryptedData;
      var iv = e.detail.iv;
      logs.info('appId: ' + appId);
      logs.info('sessionKey: ' + sessionKey);

      var pc = new WXBizDataCrypt(appId, sessionKey);
      var data = pc.decryptData(encryptedData, iv);
      // logs.info('解密后 data: ' + JSON.stringify(data));

      var phone = data.phoneNumber;
      logs.info('解密后 phone: ' + phone);

      if (common.isNull(phone)) {
        Toast.info('获取手机号失败！', 'none');
        return;
      }
      setPhone(phone); //保存手机号 
      this.getToken(phone)

    } else {
      Toast.info('授权失败,无法使用系统');
    }
  },
  /**
   *  获取openId
   */
  getOpenId() {
    wx.login({
      success: (res) => {
        if (res.code) {
          logs.info("//微信OpenId参数=" + JSON.stringify({
            code: res.code
          }))
          getCode({
            code: res.code
          }).then(json => {
            logs.info("//微信OpenId=" + JSON.stringify(json))
            if (json.code === 200) {
              try {
                if (json.data) {
                  setSessionKey(json.data.sessionKey) //保存sessionKey到本地
                  setOpenID(json.data.openId) //保存openId到本地 
                  this.setData({
                    isDisabled: false
                  })
                }
              } catch (e) {
                Toast.info('数据解析出错！')
              }
            } else {
              Toast.info(json.msg)
            }
          }, err => {
            logs.info(err)
          })
        } else {
          logs.info("err=" + res.errMsg)
          Toast.info('登录失败！' + res.errMsg)
        }
      },
      fail: (e) => {
        logs.info("err=" + JSON.stringify(e))
      }
    })
  },
  getToken(userPhone) {
    getToken({
      userPhone: userPhone
    }).then(json => {
      logs.info("//token返回=" + JSON.stringify(json))
      if (json.code === 200) {
        setAccessToken(json.data.token)
        // 获取token后，获取用户信息和一卡通绑定状态  
        getApp().globalData.hsaLogin = true
        eventbus.pub("loginEvent", {})
        this.getUserInfos(userPhone)
      } else {
        Toast.info(json.msg)
      }
    }, err => {
      logs.info(err)
    })
  },
  getUserInfos(userPhone) {
    // 发起网络请求
    var parem = {
      username: userPhone
    }
    logs.info("//获取用户信息参数=" + JSON.stringify(parem))
    getUserInfos(parem).then(json => {
      logs.info("//获取用户信息返回=" + JSON.stringify(json))
      if (json.code === 200) {
        if (json.data) {
          setUserInfo(json.data)
        }
      } else {
        Toast.info(json.msg)
      }
      this.getRelationship()
    }, err => {
      logs.info(err)
    })
  },
  getRelationship() {
    // 发起网络请求  
    logs.info("//检测是否绑卡")
    getRelationship({}).then(json => {
      logs.info("//检测是否绑卡返回=" + JSON.stringify(json))
      if (json.code === 200) {
        const cardNo = json.data.cardNo
        const operln = json.data.operln
        if (!common.isNull(cardNo) && !common.isNull(operln)) { // 有值，表示当前用户已绑卡   
          this.getMerchAppLogin(cardNo, operln)
          return
        }
        wx.navigateBack({
          delta: 1
        })
      } else {
        Toast.info(json.msg)
      }
    }, err => {
      logs.info(err)
    })
  },
  getMerchAppLogin(cardNo, operln) {
    // 发起网络请求  
    const tranTime = common.getTime()
    logs.info("//获取加密密钥")
    const md5value = md5(`am.merchapp.login${operln}${tranTime}${getApp().globalData.key}`)
    getMerchAppLogin({
      trantime: tranTime,
      md5value: md5value
    }).then(json => {
      logs.info("//获取加密密钥返回=" + JSON.stringify(json))
      if (json.retcode == '000000') {
        getApp().globalData.nskey = json.transactionk
        this.getCardList(cardNo, operln)
      } else {
        Toast.info(json.retmsg)
      }  
    }, err => {
      logs.info(err)
    })
  },
  getCardList(cardno, operln) {
    const tranTime = common.getTime()
    const tranDate = common.getDayDataNo()
    const md5value = md5(`am.counter.qryCardAccInfo${operln}${tranTime}${getApp().globalData.nskey}`)
    // 获取一卡通信息 
    getCardList({
      trantime: tranTime,
      trandate: tranDate,
      cardno: cardno,
      operln: operln,
      md5value: md5value
    }).then(json => {
      logs.info("//获取一卡通信息返回=" + JSON.stringify(json))
      if (json.retcode == '000000') {
        getApp().globalData.isBindCard = true
        setNstUserInfo(json) 
        Toast.info('登录成功')
        eventbus.pub("loginEvent", {})
        setTimeout(() => { 
          wx.navigateBack({
            delta: 1
          })
        }, 1000)
      } else {
        Toast.info(json.retmsg)
      } 
    }, err => {
      logs.info(err)
    })
  }, 
  /**
   * 生命周期函数--监听页面显示
   */
  onShow() {},

  /**
   * 生命周期函数--监听页面隐藏
   */
  onHide() {},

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
  onShareTimeline() {

  },
  onShareAppMessage() {

  }
})