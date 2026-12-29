// pagezj/pages/recording/recording.js 
var eventbus = require('../../../utils/eventbus.js')
import {
  setHasLogin,
  setPhone,
  setUserName,
  setLoginRole,
  setUserPower,
  getUserInfo,
  getUserPower
} from '../../../utils/storage.js'
import {
  getNoticeLists

} from '../../../utils/servce'
import Toast from '../../../utils/toast'
import logs from '../../../utils/logs'
import common from '../../../utils/common'
import {
  Debounce
} from '../../../utils/validate.js'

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
    maxPoints: 100,
    isRecording: false
  },

  /**
   * 生命周期函数--监听页面加载
   */
  onLoad(options) {
    _this = this

    this.setData({
      informationObj: app.globalData.informationObj
    })

    this.volumes = [],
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
    const query = wx.createSelectorQuery()
    query.select('#waveCanvas')
      .fields({
        node: true,
        size: true
      })
      .exec(res => {
        const canvas = res[0].node
        const ctx = canvas.getContext('2d')

        const dpr = wx.getWindowInfo().pixelRatio
        canvas.width = res[0].width * dpr
        canvas.height = res[0].height * dpr
        ctx.scale(dpr, dpr)

        this.canvas = canvas
        this.ctx = ctx
        this.canvasWidth = res[0].width
        this.canvasHeight = res[0].height

        this.volumes = []
      })
  },
  onClick(){
    if(this.data.isRecording){
      this.audioEndClick()
    }else{
      this.audioStartClick()
    }
  },
  audioStartClick() {
    // 发送 
    const crc = common.crc16Modbus(this.data.comdstart)
    this.setData({
      audioChunks: []
    })
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${this.data.comdstart} ${crc}`)
      .then(() => {
        console.log('指令发送成功');
        // 清空音量数组，重新开始 
        this.setData({
          isRecording: true
        })
        this._waveLoop()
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
        // 更新首页列表
        eventbus.pub('upFileList', {})
        // 停止后可以重置数组为0，让波形归零（可选） 
        this.setData({
          isRecording: false
        })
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
    console.log(Array.from(new Uint8Array(data)))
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
  _waveLoop() {
    if (!this.ctx) return

    // 生成随机高度
    // 生成明显波动的值
    const last = this.volumes[this.volumes.length - 1] || 0.5
    const base = Math.random() * 0.7 + 0.3 // 生成 0.3~1.0 的随机值
    const smooth = last * 0.6 + base * 0.4 // 平滑过渡
    this.volumes.push(smooth)

    if (this.volumes.length > 60) this.volumes.shift()

    this.drawWave()

    // 循环
    if (this.data.isRecording) {
      setTimeout(() => this._waveLoop(), 50) // 每 50ms 更新一次
    }
  },
  drawWave() {
    if (!this.ctx) return

    const ctx = this.ctx
    const width = this.canvasWidth
    const height = this.canvasHeight
    const centerY = height / 2

    ctx.clearRect(0, 0, width, height)

    const step = width / 60

    for (let i = 0; i < this.volumes.length; i++) {

      const x = width - i * step

      const volume = this.volumes[this.volumes.length - 1 - i]

      const waveHeight = volume * 100 // 放大

      ctx.fillStyle = '#4FC3F7'

      ctx.fillRect(
        x,
        centerY - waveHeight,
        3,
        waveHeight * 2
      )
    }
  },
  /**
   * 生命周期函数--监听页面卸载
   */
  onUnload() {
    if (this.audio) {
      this.audio.destroy();
      this.audio = null;
    }

    app.globalData.bluetooth.off('dataOnlineReceived', () => {});
  },

  /**
   * 用户点击右上角分享
   */
  onShareAppMessage() {

  }
})