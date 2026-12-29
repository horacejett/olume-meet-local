// pageT/pages/notice/notice.js
var eventbus = require('../../utils/eventbus.js')
import {
  setHasLogin,
  setPhone,
  setUserName,
  setLoginRole,
  setUserPower,
  getUserInfo,
  getUserPower
} from '../../utils/storage.js'
import {
  getNoticeLists

} from '../../utils/servce'
import Toast from '../../utils/toast'
import logs from '../../utils/logs'
import common from '../../utils/common'
import {
  Debounce
} from '../../utils/validate.js'

const app = getApp();
var _this 
Page({

  /**
   * 页面的初始数据
   */
  data: {
    audioChunks: [],
    informationObj: {},
    aFile: '',
    comdstart: 'aa55 01 8106 0001 0000 01', // 开始录音
    comdend: 'aa55 01 8107 0000 0000', // 结束录音
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    _this = this

    this.setData({
      informationObj: app.globalData.informationObj
    })
    // 监听接收到的数据
    app.globalData.bluetooth.on('dataOnlineReceived', this.handleOnlineDataReceived.bind(this));

    this.audio = wx.createInnerAudioContext();
    this.audio.onPlay(() => {
      console.log('开始播放')
      // this.setData({
      //   isPlaying: true
      // });
      // this.startWave();
    });

    this.audio.onPause(() => {
      console.log('结束播放')
      // this.setData({
      //   isPlaying: false
      // });
    });
    this.audio.onError((err) => {
      console.error("播放错误", err);
    });
  },

  /**
   * 生命周期函数--监听页面初次渲染完成
   */
  onReady() {
    if (this.data.informationObj.characteristicIdE3) {
      app.globalData.bluetooth._enableNotify(this.data.informationObj.deviceId, this.data.informationObj.serviceId, this.data.informationObj.characteristicIdE3, 'EBE3');
    }
  },
  audioStartClick() {
    // 发送 
    const crc = common.crc16Modbus(this.data.comdstart)
    console.log('1111111111')
    this.setData({
      audioChunks: []
    })
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${this.data.comdstart} ${crc}`)
      .then(() => {
        console.log('指令发送成功');

      })
      .catch(err => {
        console.error('发送失败:', err);
      });
  },
  audioEndClick() {
    // 发送 
    const crc = common.crc16Modbus(this.data.comdend)
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${this.data.comdend} ${crc}`)
      .then(() => {
        console.log('指令发送成功');

        // 延时1秒执行
        setTimeout(() => {
          console.log('1秒后执行');
          // 合并生成音频文件
          _this.saveAudioFile(this.data.audioChunks) 
        }, 1000);
 
      })
      .catch(err => {
        console.error('发送失败:', err);
      });
  },
  audioPalyClick() {
    this.audio.src = this.data.aFile;
    this.audio.play();
  },
  saveAudioFile(audioChunks) {
    const fileSystemManager = wx.getFileSystemManager();

    const finalBuffer = common.mergeArrayBuffers(audioChunks);

    const filePath = `${wx.env.USER_DATA_PATH}/record_${Date.now()}.ogg`;

    fileSystemManager.writeFile({
      filePath: filePath,
      data: finalBuffer,
      encoding: 'binary',
      success: () => {
        console.log("音频文件生成成功:", filePath); 
        // 可以直接播放测试 
        this.setData({
          aFile: filePath
        })
      },
      fail: (err) => {
        console.error("写入失败", err);
      }
    });
  },
  // 在线数据处理
  handleOnlineDataReceived(data) {
    this.data.audioChunks.push(data);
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
    if (this.audio) {
      this.audio.destroy();
      this.audio = null;
    }
    // 移出所有监听
    wx.onBLEConnectionStateChange()
    //页面销毁的重新开启EBE2 特性
    if (this.data.informationObj && this.data.informationObj.characteristicIdE2) {
      app.globalData.bluetooth._enableNotify(this.data.informationObj.deviceId, this.data.informationObj.serviceId, this.data.informationObj.characteristicIdE2, 'EBE2');
    }
  },

  /**
   * 用户点击右上角分享
   */
  onShareAppMessage() {

  }
})