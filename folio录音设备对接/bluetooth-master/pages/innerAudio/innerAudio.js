// pages/innerAudio/innerAudio.js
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
var eventbus = require('../../utils/eventbus.js')

var _this
import {
  t
} from 'mini-i18n'
const app = getApp();
Page({

  data: {
    audioChunks: [], // 存放蓝牙数据片段
    informationObj: {},
    isPlaying: false,
    isPaused: false,
    duration: 0,
    currentTime: 0,
    filename: '',
    comdFile: 'aa55 01 810E 0012 0000', // 获取离线数据
    fileNameHex: '',
    offset: '00000000',
    aFile: '',

    currentTime: '00:00',
    totalTime: '00:00',
    progressPercent: 0,

    isRecording: false,
    transcriptList: [],        // 实时展示的文本列表，每句或每段
    lastItemId: ''             // 用于滚动到底部
  },

  onLoad(op) {
    _this = this
    this.setData({
      informationObj: app.globalData.informationObj,
      filename: op.filename,
      fileNameHex: op.fileNameHex
    })
    /**
     * ******************************
     */
    // 初始化变量
    this.audioCtx = null; // WebAudio 上下文
    this.analyser = null; // 分析器节点
    this.source = null; // 音频源节点
    // this.isPlaying = false; // 播放状态
    this.animationFrame = null; // 动画帧 ID
    this.canvas = null; // canvas 节点
    this.canvasContext = null; // canvas 2d 上下文
    this.dataArray = null; // 频谱数据数组
    this.canvasWidth = 0; // 画布宽度
    this.canvasHeight = 0; // 画布高度
    /**
     * ******************************
     */

    // this.audio = wx.createInnerAudioContext();
    // this.audio.onPlay(() => {
    //   this.setData({
    //     isPlaying: true
    //   });
    // }); 
    // this.audio.onPause(() => {
    //   this.setData({
    //     isPlaying: false
    //   });
    // }); 
    // this.audio.onTimeUpdate(() => {
    //   this.setData({
    //     currentTime: this.audio.currentTime,
    //     duration: this.audio.duration
    //   });
    // });

    // 监听接收到的数据 
    app.globalData.bluetooth.on('dataOffReceived', this.handleOffDataReceived.bind(this));

    eventbus.sub('innerAudio', _this, function (data) {
      // 收到结束命令，合并文件 
      const comdStr = data.comdStr
      if (comdStr == '010e') {
        // 开始接收文件
        wx.showLoading({
          title: "正在下载文件",
          mask: true
        });
      } else if (comdStr == '4105') {
        // 停止接收文件
        wx.hideLoading()
        Toast.info('文件下载成功！')
        // 合并生成音频文件
        _this.saveAudioFile(_this.data.audioChunks)
      }
    })
  },

  onReady() {
    const p = `${this.data.comdFile} ${this.data.fileNameHex} ${this.data.offset}`
    this.sendCommand(p)
  },

  // 发送数据  
  sendCommand(str) {
    this.setData({
      audioChunks: []
    })
    // 根据命令计算crc值  
    const crc = common.crc16Modbus(str)
    // console.log(str)
    // console.log(crc)
    // 发送16进制数据
    app.globalData.bluetooth.sendString(`${str} ${crc}`)
      .then(() => {
        console.log('指令发送成功');
      })
      .catch(err => {
        console.error('发送失败:', err);
      });
  },
  handleOffDataReceived(data) {
    this.data.audioChunks.push(data);
  },
  // 播放暂停
  togglePlay() {
    if (this.data.isPlaying) {
      this.audio.pause();
    } else {
      this.audio.src = this.data.aFile
      this.audio.play();
    }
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

  /**
   * **********************************************
   */
  // 加载并播放音乐（需用户手势触发）
  async loadAndPlayMusic() {
    if (this.data.isPlaying && !this.data.isPaused) {
      // 暂停
      this.pauseMusic();
      return
    }
    if (!this.data.isPlaying && this.data.isPaused) {
      // 恢复播放
      this.resumeMusic();
      return
    }
    // 2. 初始化 WebAudio 上下文（必须在用户手势中创建或恢复）
    if (!this.audioCtx) {
      this.audioCtx = wx.createWebAudioContext();
      console.log("this.audioCtx.state=" + this.audioCtx.state)
    } else {
      // 如果上下文已存在但被挂起，尝试恢复
      if (this.audioCtx.state === 'suspended') {
        await this.audioCtx.resume();
      }
    }

    // 3. 初始化 Canvas
    await this.initCanvas();

    // 4. 读取文件内容并解码播放
    this.readAndDecodeAudio(this.data.aFile);
  },
  // 初始化 canvas
  initCanvas() {
    return new Promise((resolve) => {
      const query = this.createSelectorQuery();
      query.select('#musicCanvas')
        .node()
        .exec((res) => {
          if (!res[0] || !res[0].node) {
            console.error('canvas 节点获取失败');
            return;
          }
          this.canvas = res[0].node;
          this.canvasContext = this.canvas.getContext('2d');

          // 设置 canvas 的实际像素尺寸（适配高分屏）
          const dpr = wx.getSystemInfoSync().pixelRatio;
          this.canvas.width = 750 * dpr; // 根据实际需求设置宽度（逻辑像素 300）
          this.canvas.height = 150 * dpr; // 逻辑像素 150
          this.canvasContext.scale(dpr, dpr);

          // 保存逻辑尺寸供绘制使用
          this.canvasWidth = 750;
          this.canvasHeight = 150;

          resolve();
        });
    });
  },
  // 读取文件并解码
  readAndDecodeAudio(filePath) {
    wx.showLoading({
      title: '读取文件中'
    });

    const fs = wx.getFileSystemManager();
    fs.readFile({
      filePath: filePath,
      success: (res) => {
        // res.data 是 ArrayBuffer 格式
        const audioData = res.data;
        wx.hideLoading();

        if (!this.audioCtx) {
          console.error('audioCtx 未初始化');
          return;
        }
        this.audioCtx.decodeAudioData(
          audioData,
          async (buffer) => { // 这里也加上 async
              await this.playBuffer(buffer); // 等待播放准备完成
            },
            (err) => {
              console.error('解码失败', err);
              wx.showToast({
                title: '音频格式不支持',
                icon: 'none'
              });
            }
        );
      },
      fail: (err) => {
        wx.hideLoading();
        console.error('读取文件失败', err);
        wx.showToast({
          title: '文件读取失败',
          icon: 'none'
        });
      }
    });
  },

  // 播放解码后的音频 buffer 
  async playBuffer(buffer) {
    this.stopMusic();

    // 检查并等待上下文恢复（如果状态不是 running）
    if (this.audioCtx.state !== 'running') {
      console.log('尝试恢复音频上下文，当前状态：', this.audioCtx.state);
      await this.audioCtx.resume(); // 必须等待恢复完成
      console.log('恢复后状态：', this.audioCtx.state);
    }

    // 创建 source
    this.source = this.audioCtx.createBufferSource();
    this.source.buffer = buffer;

    // 初始化时间显示
    const totalSec = buffer.duration;
    this.setData({
      totalTime: common.formatTime(totalSec),
      currentTime: '00:00',
      progressPercent: 0
    });
    this.startTime = this.audioCtx.currentTime;

    // 监听播放结束事件
    this.source.onended = () => {
      console.log('音频播放结束，停止动画');
      this.setData({
        isPlaying: false,
        isPaused: false,
        currentTime: '00:00',
        progressPercent: 0
      })

      // 取消动画帧（兼容低版本）
      const caf = wx.cancelAnimationFrame || function (id) {
        clearTimeout(id);
      };
      if (this.animationFrame) {
        caf(this.animationFrame);
        this.animationFrame = null;
      }

      // 可选：清空画布
      if (this.canvasContext) {
        this.canvasContext.clearRect(0, 0, this.canvasWidth, this.canvasHeight);
      }
    };
    // 创建 analyser
    this.analyser = this.audioCtx.createAnalyser();
    this.analyser.fftSize = 256;
    this.dataArray = new Uint8Array(this.analyser.frequencyBinCount);

    // 正确连接
    this.source.connect(this.analyser);
    this.analyser.connect(this.audioCtx.destination);

    // 可选：预取一次数据激活分析器
    this.analyser.getByteFrequencyData(this.dataArray);

    // 开始播放
    this.source.start();
    this.setData({
      isPlaying: true,
      isPaused: false
    })
    this.startDrawing();
  },

  startDrawing() {
    console.log('analyser:', this.analyser);
    if (!this.data.isPlaying) return;

    // 兼容低版本：优先使用 wx.requestAnimationFrame，否则降级为 setTimeout
    const raf = wx.requestAnimationFrame || function (cb) {
      return setTimeout(cb, 1000 / 60); // 约 60fps
    };

    // ===== 可调节参数 =====
    const VERTICAL_SCALE = 0.9; // 柱子最大高度占画布高度的比例 (90%)
    const HORIZONTAL_MARGIN_RATIO = 0.2; // 左右边距占画布宽度的比例 (各10%)
    const BAR_WIDTH_RATIO = 0.7; // 柱子宽度占每个格子宽度的比例 (0.8 较宽)
    const MIN_BAR_HEIGHT = 2; // 最小柱子高度（像素）
    const ACTIVE_RATIO = 1 / 3; // 取频谱数据的前多少比例进行绘制（例如 1/3）
    // ====================

    const draw = () => {
      if (!this.data.isPlaying) return;
      console.log('音频上下文状态:', this.audioCtx.state);
      this.analyser.getByteFrequencyData(this.dataArray);
      console.log('频谱数据前10个:', Array.from(this.dataArray).slice(0, 10));
      this.canvasContext.clearRect(0, 0, this.canvasWidth, this.canvasHeight);

      const totalPoints = this.dataArray.length; // 总数据点数（如 512）
      const activePoints = Math.floor(totalPoints * ACTIVE_RATIO); // 要绘制的点数（取前 ACTIVE_RATIO 部

      // 有效绘制区域宽度（左右留边后）
      const margin = this.canvasWidth * HORIZONTAL_MARGIN_RATIO;
      const effectiveWidth = this.canvasWidth - 2 * margin;

      // 每个柱子的宽度基于 activePoints 计算，使柱子填满有效宽度
      const unitWidth = effectiveWidth / activePoints; // 每个柱子占的总宽度（含间隙）
      const barWidth = unitWidth * BAR_WIDTH_RATIO; // 柱子实际宽度
      const gap = unitWidth * (1 - BAR_WIDTH_RATIO); // 间隙宽度
      const maxBarHeight = this.canvasHeight * VERTICAL_SCALE;

      for (let i = 0; i < activePoints; i++) {
        const value = this.dataArray[i];
        // 映射高度
        let barHeight = (value / 255) * maxBarHeight;
        if (barHeight < MIN_BAR_HEIGHT) barHeight = MIN_BAR_HEIGHT;

        // x 坐标：从左边距开始，加上 i 个单元宽度
        const x = margin + i * unitWidth;
        const y = this.canvasHeight - barHeight;

        // 渐变色
        const gradient = this.canvasContext.createLinearGradient(x, y, x + barWidth, this.canvasHeight);
        gradient.addColorStop(0, '#ff4e50');
        gradient.addColorStop(1, '#f9d423');

        this.canvasContext.fillStyle = gradient;
        this.canvasContext.fillRect(x, y, barWidth, barHeight);
      }

      // 更新时间
      if (this.startTime !== undefined) {
        let elapsed = this.audioCtx.currentTime - this.startTime;
        const total = this.source?.buffer?.duration || 0;
        if (elapsed > total) elapsed = total;
        this.setData({
          currentTime: common.formatTime(elapsed),
          progressPercent: total > 0 ? (elapsed / total) * 100 : 0
        });
      }
      // 使用兼容的 raf 进行下一帧
      this.animationFrame = raf(draw);
      // this.animationFrame = wx.requestAnimationFrame(draw);
    };

    draw();
  },

  stopMusic() {
    if (this.source) {
      try {
        this.source.stop();

      } catch (e) {}
      this.source.disconnect();
      this.source = null;
    }
    if (this.analyser) {
      this.analyser.disconnect();
      this.analyser = null;
    }
    if (this.animationFrame) {
      const caf = wx.cancelAnimationFrame || function (id) {
        clearTimeout(id);
      };
      caf(this.animationFrame);
      this.animationFrame = null;
    }
    this.setData({
      isPlaying: false,
      isPaused: false
    })

    if (this.canvasContext) {
      this.canvasContext.clearRect(0, 0, this.canvasWidth, this.canvasHeight);
    }
  },
  pauseMusic() {
    if (!this.audioCtx || this.audioCtx.state !== 'running') return;
    this.audioCtx.suspend().then(() => {
      this.setData({
        isPaused: true,
        isPlaying: false
      });

      const caf = wx.cancelAnimationFrame || (id => clearTimeout(id));
      if (this.animationFrame) {
        caf(this.animationFrame);
        this.animationFrame = null;
      }
    });
  },

  resumeMusic() {
    if (!this.audioCtx || this.audioCtx.state !== 'suspended') return;
    this.audioCtx.resume().then(() => {
      this.setData({
        isPaused: false,
        isPlaying: true
      });
      this.startDrawing();
    });
  },
  /**
   * 
   */
  onUnload() {
    // 移出所有监听 
    app.globalData.bluetooth.off('dataOffReceived', () => {});
    eventbus.cancel('innerAudio', this)

    this.stopMusic();
    if (this.audioCtx) {
      this.audioCtx.close();
    }

  }
});