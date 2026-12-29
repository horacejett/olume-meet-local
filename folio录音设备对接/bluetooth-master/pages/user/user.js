// pages/user/user.js

var eventbus = require('../../utils/eventbus.js')
import {
  getHasLogin,
  getHead,
  setHead,
  getPhone,
  getNstUserInfo,
  getUserInfo,
  setNstUserInfo,
  setUserInfo,
  updateUserInfo2,
  setPhone,
  setOpenID
} from '../../utils/storage.js'
import {
  getVerifyPassword
} from '../../utils/servce'
import Toast from '../../utils/toast'
import logs from '../../utils/logs'
import common from '../../utils/common'
import md5 from '../../utils/md5'
import {
  Debounce,
  throttle
} from '../../utils/validate'

Page({

  /**
   * 页面的初始数据
   */
  data: { 
    imageSrc: '',
    isVip: '0', 
    avatarUrl: '',
    nickName: '', // 0:未登录 1:已登录 
    inputInfo: false,
    // 弹窗
    dialogInfo: {
      msg: '退出后您的个人数据将被清除，请确认！'
    },
    visible: false,
    gridData: [{
      title: '菜单1',
      icon: '../../images/vip_home_btn1.png',
      type: '0'
    }, {
      title: '菜单2',
      icon: '../../images/vip_home_btn1.png',
      type: '1'
    }, {
      title: '菜单3',
      icon: '../../images/vip_home_btn1.png',
      type: '2'
    }, {
      title: '菜单4',
      icon: '../../images/vip_home_btn1.png',
      type: '3'
    }],
    menuData: [
      // {
      //   title: '实名认证',
      //   tit: '',
      //   icon: 'verify',
      //   type: 'verify',
      //   bordered: true,
      //   arrow: true,
      //   disabled: true
      // },
      {
        title: '设备设置',
        tit: '',
        icon: 'terminal-window',
        type: 'terminal',
        bordered: true,
        arrow: true,
        disabled: true
      }, {
        title: '转写记录',
        tit: '',
        icon: 'git-repository-private',
        type: 'repository',
        bordered: true,
        arrow: true,
        disabled: false
      }, 
      {
        title: '用户协议',
        tit: '',
        icon: 'file-1',
        type: 'assigtuser',
        bordered: true,
        arrow: true,
        disabled: false
      }, {
        title: '隐私政策',
        tit: '',
        icon: 'assignment-error',
        type: 'assignment',
        bordered: true,
        arrow: true,
        disabled: false
      }, {
        title: '关于',
        tit: '',
        icon: 'error-circle',
        type: 'license',
        bordered: true,
        arrow: true,
        disabled: false
      },
      {
        title: '退出',
        tit: '',
        icon: 'poweroff',
        type: 'logout',
        bordered: true,
        arrow: true,
        disabled: false
      }
    ]
  },

  onLoad(options) {
    this.setData({
      hsaLogin: getApp().globalData.hsaLogin,
      isBindCard: getApp().globalData.isBindCard,
      nickName: getPhone(),
      avatarUrl: getHead()
    })
    eventbus.sub('loginEvent', this, function (data) {
      this.setData({
        hsaLogin: getApp().globalData.hsaLogin,
        isBindCard: getApp().globalData.isBindCard,
        nickName: getPhone()
        // ['menuData[1].tit']: common.isNull(cardno) ? '未绑定' : '已绑定'
      })
    })
    eventbus.sub('addCertificate', this, function (data) {
      const cardId = getNstUserInfo('zcardno')
      this.setData({
        // ['menuData[1].tit']: common.isNull(cardId) ? '未绑定' : '已绑定'
      })
    })
  },
  onChooseAvatar(e) {
    const avatarUrl = e.detail.avatarUrl 
    setHead(avatarUrl)
    this.setData({
      avatarUrl: avatarUrl,
    })
  },
  /**
   * 生命周期函数--监听页面初次渲染完成
   */
  onReady() {},

  /**
   * 生命周期函数--监听页面显示
   */
  onShow() {},
  // 跳转登录页面
  onLoginClick: Debounce(function (e) {
    wx.navigateTo({
      url: '/pages/login/login?type=1',
    })
  }),
  onClickGrid({
    currentTarget
  }) {
    const {
      type
    } = currentTarget.dataset;
    logs.info('currentTarget=' + type)
    // if(!getHasLogin()){
    //   Toast.info('使用该功能，请先登录!')
    //   return
    // }
    switch (type) {
      case '0':

        break;
      case '1':

        break;
      case '2':

        break;
      case '3':

        break;
    }
  },
  onClickCell: Debounce(function (e) {
    const type = e.currentTarget.dataset.type;
    logs.info('currentTarget=' + type)
    switch (type) {
      case 'bankCard':
        break;
      case 'notification':
        wx.navigateTo({
          url: '/pages/notice/notice',
        })
        break;

      case 'assigtuser':
        wx.navigateTo({
          url: '/pages/agreement/agreement?type=0',
        })
        break
      case 'assignment':
        wx.navigateTo({
          url: '/pages/agreement/agreement?type=1',
        })
        break
      case 'license':
        wx.navigateTo({
          url: '/pages/about/about',
        })
        break
      case 'certificate': 
        wx.navigateTo({
          url: '/pagenst/pages/certificate/certificate',
        })
        break
      case 'verify':
        wx.navigateTo({
          url: '/pages/validate/validate',
        })
        break
      case 'terminal':
        if (!getApp().globalData.hsaLogin) {
          Toast.info("请先登录！")
          return
        }
        if (!getApp().globalData.isBindCard) {
          Toast.info("您还未开户,请前往大厅开户！")
          return
        }
        wx.navigateTo({
          url: '/pagenst/pages/complaintsList/complaintsList',
        })
        break;
      case 'repository':
        if (!getApp().globalData.hsaLogin) {
          Toast.info("请先登录！")
          return
        }
        if (!getApp().globalData.isBindCard) {
          Toast.info("您还未开户,请前往大厅开户！")
          return
        }
        wx.navigateTo({
          url: '/pagenst/pages/applyList/applyList',
        })
        break;
      case 'logout':
        if (!getApp().globalData.hsaLogin) {
          Toast.info('您还未登录，请先登录!')
          return
        }
        this.setData({
          visible: true
        })
        break;
      default:
        break;
    }
  }),
  onDialogChange() {
    this.getRm()
  },
  getRm() {
    getApp().globalData.hsaLogin = false
    getApp().globalData.isBindCard = false
    setPhone("")
    setOpenID("")
    setNstUserInfo("")
    setUserInfo("")

    eventbus.pub("loginEvent", {})
    //退出小程序
    wx.navigateTo({ 
      url: '/pages/login/login?type=2',
    })
  },
  onPayChange(e) {
    console.log(JSON.stringify(e))
    const detail = e.detail
    this.getVerifyPassword(detail)
  },
  // 网络请求
  getVerifyPassword(paypassword) {
    const tranTime = common.getTime()
    const tranDate = common.getDayDataNo()
    const operln = getNstUserInfo('telnum')
    const md5value = md5(`am.wallet.checkpaypassword${operln}${tranTime}${getApp().globalData.nskey}`)
    var prm = {
      trandate: tranDate,
      trantime: tranTime,
      operln: operln,
      password: common.desEncrypt(paypassword, getApp().globalData.nskey),
      md5value: md5value
    }
    logs.info('验证密码参数=' + JSON.stringify(prm))
    getVerifyPassword(prm).then((res) => {
      logs.info('验证密码返回=' + JSON.stringify(res))
      if (res.retCode == '000000') {
        Toast.info('验证通过！')
        wx.navigateTo({
          url: `/pagenst/pages/setPsw/setPsw?oldpaypassword=${paypassword}`,
        })
      } else {
        Toast.info(res.retMsg);
      }
    }).catch((res) => {
      Toast.info('数据加速失败！')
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
    eventbus.cancel('addCertificate', this)
    eventbus.cancel('loginEvent', this)
    
  },

  /**
   * 用户点击右上角分享
   */
  onShareAppMessage() {

  }
})