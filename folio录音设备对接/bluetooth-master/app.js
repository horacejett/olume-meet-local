//app.js
import {
  i18n
} from "mini-i18n"
import locales from "./i18n/index"
import common from './utils/common'
import {
  setNstUserInfo,
  setAccessToken,
  getNstUserInfo,
  updateNstUserInfo,
  getPhone,
  getOpenID,
  setUserInfo,
} from './utils/storage'
import updateManager from './utils/updateManager';

import {
  getQryDicInfo,
  getDictTypes,
  getToken,
  getUserInfos,
  getRelationship,
  getMerchAppLogin,
  getCardList
} from './utils/servce'
import Toast from './utils/toast'
import md5 from './utils/md5'
var eventbus = require('./utils/eventbus.js')
import logs from './utils/logs'
import bluetoothManager from './utils/bluetoothManager.js'
import websocketManager from './utils/webSockets.js'

App({
  globalData: {
    informationObj:{},  
    // commd:{
    //   cmd1:'aa55 01 8105 0000 0000' //获取设备信息
    // },
    hsaLogin: false,
    cacheData: {},
    object: {},
    array: [],
    array2: [],
    envVersion: '',
    versionName: '1.2.4',
    certList: null, //字典-证件类型   
    bluetooth: null, // 挂载到全局，方便访问
    websocket: null // 挂载到全局，方便访问
  },
  onLaunch(options) {
    logs.info('~^_^~欢迎使用小程序框架~^_^~')

    const accountInfo = wx.getAccountInfoSync()
    this.globalData.envVersion = accountInfo.miniProgram.envVersion
    console.log('this.globalData.envVersion = ' + this.globalData.envVersion)
    // console.log('getTimeCommand='+common.getTimeCommand())
    // console.log('parseProtocol = ' + JSON.stringify(common.parseProtocol('02000106a0323032363032313131383136303900')))
    
    // 将蓝牙管理器挂载到全局
    this.globalData = {
      bluetooth: bluetoothManager, 
      websocket: websocketManager
    }; 
 
    // 一下是测试加解密
    this.defaultPage()
    i18n.init({
      locales,
      lang: 'zh_CN',
      defualtLang: 'zh_CN',
      isHint: true,
    })
    // this.getDictType('cert_type', 'certList') // 证件类型的字典  

    //判断之前是否登录，如果登录获取token和更新用户和一卡通信息
    const openId = getOpenID()
    const userPhone = getPhone()
    if (openId && userPhone) {
      this.getToken(userPhone)
    }
  },
  onShow() {
    updateManager();
  },
  onHide() {},
  onError(msg) {},
  // 设置全局默认分享
  defaultPage() {
    (function () {
      var PageTmp = Page;
      Page = function (pageConfig) {
        // 设置全局默认分享
        pageConfig = Object.assign({
          onShareAppMessage() {
            return {
              title: '智能录音小程序',
              path: '/pages/index/index'
            };
          },
          onShareTimeline() {
            return {
              title: '智能录音小程序',
              path: '/pages/index/index'
            };
          }
        }, pageConfig);
        PageTmp(pageConfig);
      };
    })();
  },
  //字典
  getDictType(dictName, temList) {
    getDictTypes({
      dictType: dictName
    }).then((json) => {
      logs.info(`字典${dictName}返回=` + JSON.stringify(json))
      if (json && json.length > 0) {
        var temFeeArr = json 
        const temArray = temFeeArr.map(item => ({
          label: item.dictLabel,
          value: item.dictValue
        }));
        this.globalData[temList] = temArray
      }
    }).catch((res) => {
      Toast.info('连接超时！')
    });
  }
})