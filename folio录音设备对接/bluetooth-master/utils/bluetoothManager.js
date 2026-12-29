// utils/bluetoothManager.js - 蓝牙连接管理工具类 

class BluetoothManager {
  constructor() {
    // 蓝牙状态
    this.state = {
      deviceId: null, // 连接成功的设备ID（系统内部ID，非MAC地址）
      deviceName: null, // 设备名称
      macAddress: null, // 目标设备的物理地址（MAC地址）
      serviceId: null, // 服务UUID
      characteristicId: null, // 特征值UUID
      connected: false, // 连接状态
      discovering: false, // 扫描状态
      connecting: false // 连接中状态
    };

    // 事件监听器
    this.listeners = {
      stateChange: new Set(), // 状态变化监听
      dataReceived: new Set(), // 数据接收监听
      dataOnlineReceived: new Set(), // 在线数据接收监听
      dataOffReceived: new Set(), // 离线数据接收监听
      deviceFound: new Set() // 设备发现监听 
    };

    // 设备缓存（按MAC地址缓存）
    this.deviceCache = new Map();
  }

  /**
   * 初始化蓝牙适配器
   */
  init() {
    return new Promise((resolve, reject) => {
      wx.openBluetoothAdapter({
        success: (res) => {
          console.log('蓝牙适配器初始化成功');
          // this._watchAdapterState();
          resolve(res);
        },
        fail: (err) => {
          console.error('蓝牙适配器初始化失败:', err);
          reject(err);
        }
      });
    });
  }

  /**
   * 监听蓝牙适配器状态变化
   */
  // _watchAdapterState() {
  //   wx.onBluetoothAdapterStateChange((res) => {
  //     console.log('蓝牙适配器状态变化111:', res);
  //     // this._emitStateChange();
  //   });
  // }

  /**
   * 根据MAC地址查找并连接设备
   * @param {string} macAddress - 目标设备的物理地址
   * @param {string} serviceId - 服务UUID
   * @param {string} characteristicId - 特征值UUID
   */
  async connectByMacAddress(macAddress, serviceId, characteristicId) {
    if (this.state.connecting) {
      throw new Error('正在连接中，请稍后');
    }

    this.state.connecting = true;
    this.state.macAddress = macAddress;
    this._emitStateChange();

    try {
      // 1. 检查蓝牙适配器状态
      await this.init();

      // 2. 开始扫描设备
      // await this._startDiscovery();

      // 3. 等待找到目标设备（设置超时）
      const deviceInfo = await this._waitForDevice(macAddress, 10000);
      console.log('deviceInfo=:', JSON.stringify(deviceInfo));
      // 4. 连接设备
      await this._connectDevice(deviceInfo);

      // 5. 获取服务
      const services = await this._getServices(deviceInfo.deviceId);
      // console.log('serviceId=:'+ serviceId);
      console.log('获取服务:', JSON.stringify(services));
      // const targetService = serviceId ?
      //   services.find(s => s.uuid.toLowerCase() === serviceId.toLowerCase()) :
      //   services[0];

      const targetService = services.find(service =>
        service.uuid && service.uuid.includes('EBE0')
      );
      // console.log('targetService=:', JSON.stringify(targetService));
      // console.log('targetService.uuid=:', targetService.uuid );
      if (!targetService) {
        throw new Error('未找到指定服务');
      }
      // 6. 获取特征值
      const characteristics = await this._getCharacteristics(
        deviceInfo.deviceId,
        targetService.uuid
      );

      console.log('获取到特征值列表:', JSON.stringify(characteristics));

      // 私有协议-收指令
      const targetChar2 = characteristics.find(c =>
        c.uuid && c.uuid.includes('EBE2')
      );
      // 收实实时音频数据 
      const targetCharE3 = characteristics.find(c =>
        c.uuid && c.uuid.includes('EBE3')
      );
      // 收离线文件数据
      const targetCharE4 = characteristics.find(c =>
        c.uuid && c.uuid.includes('EBE4')
      );
      // 私有协议-写指令
      const targetCharE1 = characteristics.find(c =>
        c.uuid && c.uuid.includes('EBE1')
      );
      // console.log('targetChar2=' + JSON.stringify(targetChar2))
      // console.log('targetCharE1=' + JSON.stringify(targetCharE1))
      // console.log('targetCharE1=' + JSON.stringify(targetCharE1))
      if (!targetChar2) {
        throw new Error('未找到可用特征值');
      }

      // 7. 保存连接信息
      this.state.deviceId = deviceInfo.deviceId;
      this.state.deviceName = deviceInfo.name;
      this.state.serviceId = targetService.uuid;
      this.state.characteristicId1 = targetCharE1.uuid;
      this.state.characteristicIdE2 = targetChar2.uuid;
      this.state.characteristicIdE3 = targetCharE3.uuid;
      this.state.characteristicIdE4 = targetCharE4.uuid;

      this.state.connected = true;
      getApp().globalData.informationObj = this.state

      console.log(' 启用特征值通知=' + JSON.stringify(getApp().globalData.informationObj))
      // 8. 启用通信特征值通知（如果需要）
      if (targetChar2.properties.notify) {
        await this._enableNotify(deviceInfo.deviceId, targetService.uuid, targetChar2.uuid, 'EBE2');
      }
      // 8. 启用通信特征值在线通知（如果需要）
      if (targetCharE3.properties.notify) {
        await this._enableNotify(deviceInfo.deviceId, targetService.uuid, targetCharE3.uuid, 'EBE3');
      }
      // 8. 启用通信特征值离线通知（如果需要）
      if (targetCharE4.properties.notify) {
        await this._enableNotify(deviceInfo.deviceId, targetService.uuid, targetCharE4.uuid, 'EBE4');
      }

      // this._emitStateChange();

      return {
        deviceId: deviceInfo.deviceId,
        deviceName: deviceInfo.name,
        serviceId: targetService.uuid,
        characteristicIdE1: targetCharE1.uuid,
        characteristicIdE2: targetChar2.uuid,
        characteristicIdE4: targetCharE4.uuid
      };

    } catch (error) {
      console.error('连接失败:', error);
      this.state.connecting = false;
      this._emitStateChange();
      throw error;
    } finally {
      // 停止扫描
      if (this.state.discovering) {
        wx.stopBluetoothDevicesDiscovery();
        this.state.discovering = false;
      }
    }
  }

  /**
   * 开始扫描设备
   */
  _startDiscovery() {
    return new Promise((resolve, reject) => {
      wx.startBluetoothDevicesDiscovery({
        allowDuplicatesKey: false, // 不允许重复上报
        success: (res) => {
          this.state.discovering = true;
          this._emitDeviceFound(res);

          console.log('开始扫描蓝牙设备...');
          resolve();
        },
        fail: reject
      });
    });
  }
  _stopDiscovery() {
    // 停止扫描
    if (this.state.discovering) {
      wx.stopBluetoothDevicesDiscovery();
      this.state.discovering = false;
    }
  }
  /**
   * 等待找到目标设备
   * @param {string} macAddress - 目标MAC地址
   * @param {number} timeout - 超时时间（毫秒）
   */
  _waitForDevice(macAddress, timeout) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        wx.offBluetoothDeviceFound(onDeviceFound);
        reject(new Error(`未找到MAC地址为 ${macAddress} 的设备`));
      }, timeout);

      // 监听设备发现事件
      const onDeviceFound = (res) => {
        const devices = res.devices || [];

        for (const device of devices) {
          // 打印设备信息用于调试
          if (device.localName || device.name) {
            console.log(`发现设备: ${device.name || device.localName}, MAC: ${device.deviceId}`);
          }

          // 缓存设备信息
          if (device.deviceId) {
            this.deviceCache.set(device.deviceId, device);
          }

          // 检查是否为目标设备
          // 注意：微信小程序中deviceId就是MAC地址
          if (device.deviceId.toLowerCase() === macAddress.toLowerCase() ||
            device.deviceId.replace(/:/g, '').toLowerCase() === macAddress.replace(/:/g, '').toLowerCase()) {

            clearTimeout(timer);
            wx.offBluetoothDeviceFound(onDeviceFound);

            console.log(`找到目标设备: ${device.name || '未知'}, MAC: ${device.deviceId}`);
            this._emitDeviceFound(device);
            resolve(device);
            return;
          }
        }
      };

      wx.onBluetoothDeviceFound(onDeviceFound);

      // 同时检查已发现的设备
      wx.getBluetoothDevices({
        success: (res) => {
          const devices = res.devices || [];
          for (const device of devices) {
            if (device.deviceId.toLowerCase() === macAddress.toLowerCase() ||
              device.deviceId.replace(/:/g, '').toLowerCase() === macAddress.replace(/:/g, '').toLowerCase()) {

              clearTimeout(timer);
              wx.offBluetoothDeviceFound(onDeviceFound);

              console.log(`从已发现设备中找到目标: ${device.name || '未知'}`);
              this._emitDeviceFound(device);
              resolve(device);
              return;
            }
          }
        }
      });
    });
  }

  /**
   * 连接设备
   */
  _connectDevice(deviceInfo) {
    const _this = this
    return new Promise((resolve, reject) => {
      wx.createBLEConnection({
        deviceId: deviceInfo.deviceId,
        timeout: 10000, // 连接超时时间
        success: (res) => {
          console.log('设备连接建立成功');
          // 注册连接状态监听
          wx.onBLEConnectionStateChange(function (res) {
            // 该方法回调中可以用于处理连接意外断开等异常情况
            if (res.deviceId === deviceInfo.deviceId && !res.connected) {
              _this.state.connecting = false;
              _this._emitStateChange(); 
            }
          })
          wx.setBLEMTU({
            deviceId: deviceInfo.deviceId,
            mtu: 512,
            success(res) {
              console.log('最大传输单元=' + JSON.stringify(res))
            }
          })
          resolve(res);
        },
        fail: (err) => {
          reject(new Error(`设备连接失败: ${err.errMsg}`));
        }
      });
    });
  }
  /**
   * 获取设备服务
   */
  _getServices(deviceId) {
    return new Promise((resolve, reject) => {
      wx.getBLEDeviceServices({
        deviceId: deviceId,
        success: (res) => {
          // console.log('获取到服务列表:', res.services);
          resolve(res.services);
        },
        fail: reject
      });
    });
  }

  /**
   * 获取特征值
   */
  _getCharacteristics(deviceId, serviceId) {
    return new Promise((resolve, reject) => {
      wx.getBLEDeviceCharacteristics({
        deviceId: deviceId,
        serviceId: serviceId,
        success: (res) => {
          resolve(res.characteristics);
        },
        fail: reject
      });
    });
  }

  /**
   * 启用特征值通知
   */
  _enableNotify(deviceId, serviceId, characteristicId, str) {
    return new Promise((resolve, reject) => {
      wx.notifyBLECharacteristicValueChange({
        deviceId: deviceId,
        serviceId: serviceId,
        characteristicId: characteristicId,
        state: true,
        type: 'notification',
        success: () => {
          // 监听特征值变化 
          wx.onBLECharacteristicValueChange((res) => {
            // console.log('..res..=' + JSON.stringify(res));
            if (res.characteristicId === '0000EBE3-0000-1000-8000-00805F9B34FB') {
              // 触发在线数据接收事件 
              this._emitOnlineDataReceived(res.value);
            } else if (res.characteristicId === '0000EBE4-0000-1000-8000-00805F9B34FB') {
              // 触发离线数据接收事件  
              this._emitOffDataReceived(res.value);
            } else {
              this._handleReceivedData(res.value);
            }
          });
          resolve();
        },
        fail: (err) => {
          console.log(JSON.stringify(err))
          reject()
        }
      });
    });
  }

  /**
   * 发送数据到设备
   * @param {ArrayBuffer} data - 要发送的数据（ArrayBuffer格式）
   */
  sendData(data) {
    if (!this.state.connected) {
      return Promise.reject(new Error('设备未连接'));
    }
    // console.log("this.state=" + JSON.stringify(this.state))
    return new Promise((resolve, reject) => {
      wx.writeBLECharacteristicValue({
        deviceId: this.state.deviceId,
        serviceId: this.state.serviceId,
        characteristicId: this.state.characteristicId1,
        value: data,
        success: resolve,
        fail: reject
      });
    });
  }

  /**
   * 发送字符串数据（自动转换为ArrayBuffer）
   * @param {string} str - 要发送的字符串
   * @param {string} encoding - 编码方式，默认utf-8
   */
  sendString(testHex) {
    // 测试 
    console.log('发送命令=' + testHex)
    const buffer = this.hexToArrayBuffer(testHex);
    // console.log('转换成功，字节长度:', buffer.byteLength);
    // 验证转换结果
    // const view = new Uint8Array(buffer);
    // console.log('字节数组:', Array.from(view));
    // console.log('16进制:', Array.from(view).map(b => b.toString(16).padStart(2, '0')).join(' '));

    return this.sendData(buffer);
  }

  /**
   * 16进制字符串转ArrayBuffer（优化版）
   * 支持格式: "01 23 45", "0x012345", "012345", "01-23-45"
   * @param {string} hex 
   * @returns {ArrayBuffer}
   */
  hexToArrayBuffer(hex) {
    // 移除所有空格，转换为大写
    const cleanHex = hex.replace(/\s/g, '').toUpperCase();

    // 验证是否为有效16进制
    if (!/^[0-9A-F]+$/.test(cleanHex)) {
      throw new Error('无效的十六进制字符串');
    }

    // 确保长度为偶数（如果不是，前面补0）
    let hexStr = cleanHex;
    if (hexStr.length % 2 !== 0) {
      hexStr = '0' + hexStr;
    }

    // 创建ArrayBuffer
    const byteLength = hexStr.length / 2;
    const buffer = new ArrayBuffer(byteLength);
    const view = new Uint8Array(buffer);

    // 填充数据
    for (let i = 0; i < byteLength; i++) {
      const byte = hexStr.substr(i * 2, 2);
      view[i] = parseInt(byte, 16);
    }

    return buffer;
  }

  /**
   * 处理接收到的数据
   */
  _handleReceivedData(arrayBuffer) {
    // 转换为16进制字符串
    const hexArray = Array.from(new Uint8Array(arrayBuffer));
    const hexString = hexArray.map(b => b.toString(16).padStart(2, '0')).join('');

    // let uint8; 
    // if (arrayBuffer instanceof ArrayBuffer) {
    //   console.log('11111')
    //   uint8 = new Uint8Array(arrayBuffer);
    // } else if (arrayBuffer.buffer) {
    //   console.log('222222')
    //   // iOS DataView 情况
    //   uint8 = new Uint8Array(
    //     arrayBuffer.buffer,
    //     arrayBuffer.byteOffset,
    //     arrayBuffer.byteLength
    //   );
    // } 
    // const hexString = Array.from(uint8).map(b => b.toString(16).padStart(2, '0')).join('');

    // const frames = parser.parse(arrayBuffer).join('');
    if (hexString) {
      // 同时提供ArrayBuffer和字符串格式
      const data = {
        raw: arrayBuffer,
        hex: hexString
      };
      // 触发数据接收事件
      this._emitDataReceived(data);
    }
  }

  /**
   * 断开连接
   */
  disconnect() {
    return new Promise((resolve, reject) => {
      if (!this.state.connected || !this.state.deviceId) {
        resolve();
        return;
      }

      wx.closeBLEConnection({
        deviceId: this.state.deviceId,
        success: () => {
          this._resetState();
          console.log('设备已断开连接');
          resolve();
        },
        fail: reject
      });
    });
  }

  /**
   * 重置状态
   */
  _resetState() {
    this.state = {
      deviceId: null,
      deviceName: null,
      macAddress: this.state.macAddress, // 保留MAC地址，方便重连
      serviceId: null,
      characteristicId: null,
      connected: false,
      discovering: false,
      connecting: false
    };
    this._emitStateChange();
  }

  /**
   * 事件发射器
   */
  _emitStateChange(res) {
    this.listeners.stateChange.forEach(callback => {
      try {
        callback({
          ...this.state
        });

      } catch (err) {
        console.error('状态变化监听器执行错误:', err);
      }
    });
  }

  _emitDataReceived(data) {
    this.listeners.dataReceived.forEach(callback => {
      try {
        callback(data);
        console.error('data:', JSON.stringify(data));
      } catch (err) {
        console.error('数据接收监听器执行错误:', err);
      }
    });
  }

  _emitOffDataReceived(data) {
    this.listeners.dataOffReceived.forEach(callback => {
      try {
        callback(data);
        // console.error('data:', JSON.stringify(data));
      } catch (err) {
        console.error('数据接收监听器执行错误:', err);
      }
    });
  }

  _emitOnlineDataReceived(data) {
    this.listeners.dataOnlineReceived.forEach(callback => {
      try {
        callback(data);
        console.error('data:', JSON.stringify(data));
      } catch (err) {
        console.error('数据接收监听器执行错误:', err);
      }
    });
  }

  _emitDeviceFound(device) {
    this.listeners.deviceFound.forEach(callback => {
      try {
        callback(device);
        console.log('device=:', JSON.stringify(device));
      } catch (err) {
        console.error('设备发现监听器执行错误:', err);
      }
    });
  }

  /**
   * 添加事件监听
   */
  on(event, callback) {
    if (this.listeners[event] && typeof callback === 'function') {
      this.listeners[event].add(callback);
    }
  }

  /**
   * 移除事件监听
   */
  off(event, callback) {
    if (this.listeners[event]) {
      this.listeners[event].delete(callback);
    }
  }

  /**
   * 获取当前状态
   */
  getState() {
    return {
      ...this.state
    };
  }

  /**
   * 关闭蓝牙适配器
   */
  closeAdapter() {
    return new Promise((resolve, reject) => {
      wx.closeBluetoothAdapter({
        success: resolve,
        fail: reject
      });
    });
  }

}

// 创建单例实例
const bluetoothManager = new BluetoothManager();

// 导出单例
export default bluetoothManager;