/**
 * 全局 WebSocket 服务（单例）
 * 支持多页面共享连接、事件监听、心跳重连
 */
class WebSocketService {
  constructor() {
    // 单例
    if (WebSocketService.instance) return WebSocketService.instance;
    WebSocketService.instance = this;

    this.socketTask = null;          // WebSocket 任务对象
    this.isLogin = false;            // 是否已登录（连接成功并认证）
    this.isClosed = false;           // 是否人为关闭
    this.netWork = true;             // 网络状态
    this.connectNum = 0;             // 重连次数
    this.heartbeatTimer = null;      // 心跳定时器
    this.reconnectTimer = null;      // 重连定时器
    this.url = '';                   // WebSocket 地址
    this.options = {
      heartCheck: true,              // 启用心跳
      isReconnection: true,          // 启用重连
      heartbeatInterval: 3000,       // 心跳间隔
      maxReconnectAttempts: 10,      // 最大重连次数
    };

    // 事件监听器存储（发布订阅）
    this.eventHandlers = {
      message: [],     // 普通消息
      voiceText: [],   // 语音识别文本（可自定义）
      open: [],
      close: [],
      error: [],
    };
  }

  /**
   * 初始化服务（在 App 中调用）
   */
  init(url, customOptions = {}) {
    this.url = url;
    Object.assign(this.options, customOptions);
    this._initNetworkListener();
    this._initSocketListeners();
  }

  /**
   * 连接 WebSocket
   */
  connect() {
    if (this.isLogin) {
      console.warn('WebSocket 已连接，无需重复连接');
      return;
    }
    wx.getNetworkType({
      success: (res) => {
        if (res.networkType === 'none') {
          this.netWork = false;
          this._triggerEvent('error', { type: 'network', msg: '网络不可用' });
          return;
        }
        this.netWork = true;
        wx.connectSocket({
          url: this.url,
          success: () => {
            console.log('WebSocket 连接发起成功');
          },
          fail: (err) => {
            console.error('连接失败', err);
            this._triggerEvent('error', err);
            this._reconnect();
          }
        });
      }
    });
  }

  /**
   * 初始化 Socket 监听器（只需绑定一次）
   * @private
   */
  _initSocketListeners() {
    wx.onSocketOpen(() => {
      console.log('WebSocket 已打开');
      this.isLogin = true;
      this.connectNum = 0; // 重置重连次数
      this._triggerEvent('open');
      if (this.options.heartCheck) {
        this._startHeartbeat();
      }
    });

    wx.onSocketMessage((res) => {
      // 尝试解析 JSON，并触发对应事件
      try {
        const data = JSON.parse(res.data);
        // 根据消息类型触发不同事件
        if (data.type === 'voice_text') {
          this._triggerEvent('voiceText', data);
        } else {
          this._triggerEvent('message', data);
        }
      } catch (e) {
        // 非 JSON 格式，当作普通消息触发
        this._triggerEvent('message', res.data);
      }
    });

    wx.onSocketClose((err) => {
      console.log('WebSocket 关闭', err);
      this.isLogin = false;
      this._stopHeartbeat();
      this._triggerEvent('close', err);
      if (!this.isClosed && this.options.isReconnection) {
        this._reconnect();
      }
    });

    wx.onSocketError((err) => {
      console.error('WebSocket 错误', err);
      this._triggerEvent('error', err);
    });
  }

  /**
   * 监听网络变化
   * @private
   */
  _initNetworkListener() {
    wx.onNetworkStatusChange((res) => {
      console.log('网络状态:', res.isConnected ? '已连接' : '断开');
      this.netWork = res.isConnected;
      if (res.isConnected && !this.isLogin && !this.isClosed && this.options.isReconnection) {
        this._reconnect();
      }
    });
  }

  /**
   * 开始心跳
   * @private
   */
  _startHeartbeat() {
    this._stopHeartbeat();
    this.heartbeatTimer = setInterval(() => {
      if (!this.isLogin) return;
      wx.sendSocketMessage({
        data: JSON.stringify({ type: 'heartbeat' }),
        fail: (err) => {
          console.error('心跳发送失败', err);
          this._stopHeartbeat();
          // 可主动触发关闭重连
        }
      });
    }, this.options.heartbeatInterval);
  }

  /**
   * 停止心跳
   * @private
   */
  _stopHeartbeat() {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  /**
   * 重连机制（指数退避）
   * @private
   */
  _reconnect() {
    if (this.reconnectTimer) return; // 已有重连计划
    if (this.connectNum >= this.options.maxReconnectAttempts) {
      console.warn('达到最大重连次数，停止重连');
      return;
    }
    const delay = Math.min(3000 * Math.pow(1.5, this.connectNum), 60000); // 最大1分钟
    this.reconnectTimer = setTimeout(() => {
      this.connectNum++;
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  /**
   * 发送消息
   */
  send(data, success, fail) {
    if (!this.isLogin) {
      const err = new Error('WebSocket 未连接');
      if (fail) fail(err);
      else console.error(err);
      return;
    }
    wx.sendSocketMessage({
      data: typeof data === 'string' ? data : JSON.stringify(data),
      success,
      fail
    });
  }

  /**
   * 关闭连接（人为关闭）
   */
  close() {
    this.isClosed = true;
    wx.closeSocket();
    this._stopHeartbeat();
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this.isLogin = false;
  }

  /**
   * 注册事件监听
   * @param {string} event - 事件名（message, voiceText, open, close, error）
   * @param {Function} handler - 处理函数
   * @returns {Function} 取消监听的函数
   */
  on(event, handler) {
    if (!this.eventHandlers[event]) {
      console.warn(`未知事件类型: ${event}`);
      return () => {};
    }
    this.eventHandlers[event].push(handler);
    // 返回取消订阅函数
    return () => {
      this.off(event, handler);
    };
  }

  /**
   * 移除事件监听
   */
  off(event, handler) {
    if (!this.eventHandlers[event]) return;
    const index = this.eventHandlers[event].indexOf(handler);
    if (index !== -1) this.eventHandlers[event].splice(index, 1);
  }

  /**
   * 触发事件 
   * @private
   */
  _triggerEvent(event, data) {
    if (!this.eventHandlers[event]) return;
    this.eventHandlers[event].forEach(handler => {
      try {
        handler(data);
      } catch (e) {
        console.error(`执行事件 ${event} 的回调时出错`, e);
      }
    });
  }

  /**
   * 获取连接状态
   */
  isConnected() {
    return this.isLogin;
  }
}

// 导出单例
const instance = new WebSocketService();
export default instance;