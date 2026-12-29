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
import {
  t
} from 'mini-i18n'
const app = getApp();

Page({
  data: {
    navTop: 0,
    wssUrl: '',
    muUrl: 'https://zjdrzsl.oss-cn-hangzhou.aliyuncs.com/uploads/2026/02/10/0dd66581-e74c-426a-ac2e-17759a0cc9d5', //gif图
    informationObj: {},
    deviceList: [], //搜索到的蓝牙设备
    deviceObj: {}, //当前连接的蓝牙设备
    fileList: [], // 获取到的文件列表
    mList: [], // 获取到的文件列表
    temfileList: [],
    hexToDecimal: 0,
    doStr: '1',
    scStr: '1',
    searStr: '',
    selvisible: false,
    ready: false,
    loadvisible: false,
    privacyVisible: false,
    statusBarHeight: '',
    connectionState: '未连接',
    comTime: 'aa55 01 8104 0006 0000 ', //设置当前时间
    comd: 'aa55 01 8105 0000 0000', // 获取设备信息
    comdSum: 'aa55 01 811a 0004 0001 00000000', // 获取录音文件数量
    comdFile: 'aa55 01 8109 0008 0001', // 获取录音文件，后面要拼接分页数量
    comDelFile: 'aa55 01 810a 0001 0000 02' //删除所有数据
  },
  onLoad(options) {
    _this = this

    eventbus.sub('disconnect', _this, function (data) {
      _this.disconnectDevice()
    })
    eventbus.sub('upFileList', _this, function (data) {
      // 获取文件列表 
      this.setData({
        fileList: [], // 获取到的文件列表
        mList: [], // 获取到的文件列表
      })
      _this.sendCommand(_this.data.comdSum)
    })

    const menuButtonInfo = wx.getMenuButtonBoundingClientRect();
    this.setData({
      navTop: menuButtonInfo.top
    })
    console.log(JSON.stringify(menuButtonInfo))

  },
  onReady() {
    // i18n 实例化 
    wx.getPrivacySetting({
      success: res => {
        console.log(res)
        // 返回结果为: res = { needAuthorization: true/false, privacyContractName: '《xxx隐私保护指引》' }
        if (res.needAuthorization) {
          // 需要弹出隐私协议
          this.setData({
            privacyVisible: true
          })
        } else {
          _this.getBluetoConnect()
        }
      },
      fail: (e) => {
        console.log(e)
      },
      complete: (e) => {
        console.log(e)
      }
    })
    app.globalData.websocket.init(this.data.wssUrl, {
      heartCheck: true,
      isReconnection: true,
      heartbeatInterval: 5000,
      maxReconnectAttempts: 15
    });
  },
  onSelClick() {
    this.setData({
      selvisible: true
    })
  },
  // 跳转播放页面
  audioClick(e) {
    const item = e.currentTarget.dataset.item
    wx.navigateTo({
      url: `../innerAudio/innerAudio?filename=${item.fileName}&fileNameHex=${item.fileNameHex}`,
    })

    // _this.sendCommand('aa55 01 810E 0012 0000 3230323630323235313534313034 00000000 2e3f')
  },
  delAffirm(e) {
    _this.sendCommand(this.data.comDelFile)
  },
  doAffirm(e) {
    console.log(e.detail)
    // 来源
    const xmlist = this.filterAndSort(this.data.searStr, this.data.mList, e.detail, 'fileName', this.data.scStr)
    this.setData({
      doStr: e.detail,
      fileList: xmlist
    })
  },
  scAffirm(e) {
    // 排序
    const xmlist = this.filterAndSort(this.data.searStr, this.data.mList, this.data.doStr, 'fileName', e.detail)
    this.setData({
      scStr: e.detail,
      fileList: xmlist
    })
  },
  searchAffirm(e) {
    // 排序
    const xmlist = this.filterAndSort(e.detail, this.data.mList, this.data.doStr, 'fileName', e.detail)
    this.setData({
      searStr: e.detail,
      fileList: xmlist
    })
  },
  async getBluetoConnect() {
    // 1. 检查权限并初始化适配器
    const ready = await BluetoothPermission.checkAndRequest();
    if (!ready) {
      wx.showToast({
        title: '蓝牙未就绪：权限不足或适配器未开启',
        icon: "none"
      })
      return
    }
    // 监听蓝牙状态变化
    app.globalData.bluetooth.on('stateChange', this.handleStateChange.bind(this));

    // 监听接收到的数据
    app.globalData.bluetooth.on('dataReceived', this.handleDataReceived.bind(this));

    // 监听设备发现
    app.globalData.bluetooth.on('deviceFound', this.handleDeviceFound.bind(this));

    // 订阅语音识别文本事件
    app.globalData.websocket.on('open', this.handleOpenFound.bind(this));

    this.setData({
      ready: true
    })
  },
  connectClick() {
    // wx.navigateTo({
    //   url: '/pagezj/pages/information/information',
    // })
    // return

    if (this.data.informationObj.deviceName) {
      //跳转设备信息页面
      wx.navigateTo({
        url: '/pagezj/pages/information/information',
      })
    } else {
      // 可以在这里预初始化蓝牙适配器（可选）
      app.globalData.bluetooth.init().then((res) => {
        this.setData({
          loadvisible: true
        })
        // 开始扫码设备
        app.globalData.bluetooth._startDiscovery()
      }).catch(err => {
        if (err.errno === 1500102) {
          Toast.info('请先打开蓝牙！')
        }
        // console.log('蓝牙预初始化失败，可在需要时手动初始化');
      });
    }
  },
  // 取消
  onCancel() {
    // 停止扫码设备
    app.globalData.bluetooth._stopDiscovery()
    this.setData({
      deviceList: []
    })
  },
  // 链接设备
  onLoadClick(e) {
    console.log("设备info=" + JSON.stringify(e.detail))
    this.setData({
      deviceList: [],
      deviceObj: e.detail
    })
    this.connectDevice(e.detail.deviceId, e.detail.advertisServiceUUIDs)
  },
  agress() {
    this.setData({
      privacyVisible: false
    })
    _this.getBluetoConnect()
  },
  unAgerss() {
    wx.exitMiniProgram({
      success: (res) => {
        console.log('退出成功');
      },
      fail: (err) => {
        console.log('退出失败', err);
      }
    });
  },
  // 处理状态变化
  handleStateChange(res) {
    console.log('蓝牙状态变化:', JSON.stringify(res));
    if (!res.connecting) {
      this.disconnectDevice()
    }
  },
  // 处理接收到的数据
  handleDataReceived(data) {
    // console.log('收到蓝牙数据:', JSON.stringify(data));
    const hecStr = data.hex
    if (common.isNull(hecStr)) {
      return
    }
    const comdStr = common.safeSubstring(hecStr, 6, 10)
    if (comdStr == '0104') {
      console.log('设置设备时间:', JSON.stringify(data));
      // 链接成功获取设备号
      _this.sendCommand(_this.data.comd)
    } else if (comdStr == '010e' || comdStr == '4105') {
      eventbus.pub('innerAudio', {
        comdStr: comdStr
      })
    } else if (comdStr == '0105' || comdStr == '4102') {
      console.log('收到设备信息:', JSON.stringify(data));
      // 获取设备信息
      const infoStr = common.safeSubstring(hecStr, 18, hecStr.length - 4)
      const infoObj = common.parseDeviceData(infoStr)
      const temObj = {
        ...getApp().globalData.informationObj,
        ...infoObj
      }
      console.log('infoObj' + JSON.stringify(temObj))

      getApp().globalData.informationObj = temObj
      this.setData({
        // 更新页面状态
        informationObj: temObj
      })
      // 表示第一次，加载文件，后续状态变化无需加载
      if (comdStr == '0105') {
        // 获取文件列表 
        _this.sendCommand(_this.data.comdSum)
      }
    } else if (comdStr == '010a') {
      // Toast.info('文件已删除')
      this.setData({
        fileList: [], // 获取到的文件列表
        mList: [], // 获取到的文件列表
      })
    } else if (comdStr == '011a') {
      // console.log('文件数量=' + JSON.stringify(data))
      // 获取设备信息
      const infoStr = common.safeSubstring(hecStr, 18, hecStr.length - 4)

      const sum = common.hexToDecimal(infoStr)
      this.setData({
        hexToDecimal: sum
      })
      console.log('文件数量值=' + sum)
      if (sum > 0) {
        // 获取文件列表
        _this.sendCommand(`${_this.data.comdFile} 00000000${infoStr}`)
      }
    } else if (comdStr == '0109') {
      console.log('文件列表=' + JSON.stringify(data))
      const infoStr = common.safeSubstring(hecStr, 18, hecStr.length - 4)
      // console.log('文件列表值=' + infoStr)
      const result = common.parseProtocol(infoStr);
      // console.log(JSON.stringify(result));

      if (result.status === 1) {
        _this.data.temfileList.unshift(result)
      } else if (result.status === 2) {
        // console.log('///=' + JSON.stringify(_this.data.temfileList))
        const mlist = _this.data.mList.concat(_this.data.temfileList)
        console.log('mlist.length=' + mlist.length)
        console.log('this.data.hexToDecimal=' + this.data.hexToDecimal)
        // 获取完最后一条数据后再处理
        if (mlist.length == this.data.hexToDecimal) {
          const xmlist = _this.filterAndSort(_this.data.searStr, mlist, _this.data.doStr, 'fileName', _this.data.scStr)
          // 表示文件正常，
          this.setData({
            mList: mlist,
            fileList: xmlist,
            temfileList: []
          })
        }
      }
    }
  },
  // 处理设备发现
  handleDeviceFound(res) {
    wx.onBluetoothDeviceFound((res) => {
      console.log('发现设备=' + JSON.stringify(res));
      const devices = res.devices || [];
      devices.forEach(device => {
        if (device.name && device.name.includes('Folio')) {
          const exists = common.isDeviceIdExist(this.data.deviceList, device.deviceId)
          if (!exists) {
            // console.log('发现新设备:', JSON.stringify(device));
            this.setData({
              deviceList: this.data.deviceList.concat(device)
            })
          }
        }
      });
    });
  },
  handleOpenFound(res) {
    console.log('已连接大模型')
  },
  // 连接设备 
  connectDevice(deviceMac, advertisServiceUUIDs) {
    // 停止扫码设备
    app.globalData.bluetooth._stopDiscovery()
    // 移除之前的监听器（避免重复）
    wx.offBluetoothDeviceFound();
    // 连接设备（如果不指定UUID，将自动使用第一个可用的服务和特征值）
    app.globalData.bluetooth.connectByMacAddress(deviceMac)
      .then(info => {
        wx.showToast({
          title: '连接成功'
        });
        console.log('连接信息:', info);
        // 开启websocket
        if (!app.globalData.websocket.isConnected()) {
          app.globalData.websocket.connect();
        }
        // 设置时间
        _this.sendCommand(_this.data.comTime + common.getTimeCommand())
      })
      .catch(err => {
        wx.showToast({
          title: '连接失败',
          icon: 'error'
        });
        console.error('连接错误:', err);
      });
  },
  // 发送数据  
  sendCommand(str) {
    // 根据命令计算crc值 
    // console.log('str='+str)
    const crc = common.crc16Modbus(str)

    // console.log('crc='+crc)
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${str} ${crc}`)
      .then(() => {
        console.log('指令发送成功');
      })
      .catch(err => {
        console.error('发送失败:', err);
      });
  },
  // 断开连接
  disconnectDevice() {
    app.globalData.bluetooth.disconnect().then(() => {
      wx.showToast({
        icon: 'error',
        title: '已断开'
      });
      // 删除mList中的设备音频信息
      // 构建过滤函数
      const filtered = _this.data.mList.filter(item => item.doStr !== '1');
      const xmlist = _this.filterAndSort('', filtered, '0', 'fileName', _this.data.scStr)
      // 表示文件正常，
      this.setData({
        mList: filtered,
        fileList: xmlist,
        doStr: '1',
        scStr: '1',
        temfileList: [],
        informationObj: {}
      })
    }, (err) => {
      console.log('err=' + JSON.stringify(err))
    });
  },
  filterAndSort(searStr, arr, typeValue, timeField, order) {
    if (!Array.isArray(arr) || arr.length === 0) {
      return [];
    }
    // 构建过滤函数
    const filtered = arr.filter(item => {
      // 先检查 doStr 条件
      if (item.doStr !== typeValue) return false;
      // 如果有搜索字符串，检查 fileName 包含
      if (!common.isNull(searStr) && !item.fileName.includes(searStr)) return false;
      return true;
    });
    // 排序
    const compareFn = (a, b) => {
      const timeA = a[timeField];
      const timeB = b[timeField];
      const compare = typeof timeA === 'string' ? timeA.localeCompare(timeB) : timeA - timeB;
      return order === '0' ? compare : -compare;
    };
    return filtered.sort(compareFn);
  },
  onUnload() {
    // 页面销毁时务必移除监听，避免内存泄漏
    // 移除所有监听
    app.globalData.bluetooth.off('stateChange', this.handleStateChange);
    app.globalData.bluetooth.off('dataReceived', this.handleDataReceived);
    app.globalData.bluetooth.off('deviceFound', this.handleDeviceFound);
    app.globalData.websocket.off('open', this.handleOpenFound);

    eventbus.cancel('disconnect', this)
    eventbus.cancel('upFileList', this)

  },
})