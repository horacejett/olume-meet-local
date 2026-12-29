// utils/bluetoothPermission.js
class BluetoothPermission {
  /**
   * 检查并获取蓝牙权限（完整流程）
   * @returns {Promise<boolean>} 是否已授权并准备就绪
   */
  static async checkAndRequest() {
    try {
      // 1. 检查权限状态
      const authStatus = await this._checkAuthStatus();
      
      if (!authStatus) {
        // 2. 如果没有权限，则请求权限
        const granted = await this._requestAuth();
        const granted2 = await this._requestLocaAuth();
        if (!granted && !granted2) {
          // 3. 用户拒绝，引导去设置页
          await this._showGuideModal();
          return false;
        }

      }
      
      // 4. 检查蓝牙适配器状态
      const bluetoothReady = await this._checkBluetoothAdapter();
      return bluetoothReady;
      
    } catch (error) {
      console.error('蓝牙权限检查失败:', error);
      await this._showErrorModal(error);
      return false;
    }
  }

  /**
   * 检查蓝牙权限状态
   * @private
   */
  static _checkAuthStatus() {
    return new Promise((resolve, reject) => {
      wx.getSetting({
        success: (res) => {
          // 蓝牙需要scope.bluetooth权限 
          const hasAuth = res.authSetting['scope.bluetooth'] === true
          const hasAuth1 = res.authSetting['scope.userLocation'] === true
          const msg = '当前蓝牙权限状态:'+ hasAuth ? '已授权' : '未授权'
          
          wx.showToast({ title: msg, icon: "none" })
          resolve(hasAuth);
        },
        fail: reject
      });
    });
  }

  /**
   * 请求蓝牙权限
   * @private
   */
  static _requestAuth() {
    return new Promise((resolve) => {
      wx.authorize({
        scope: 'scope.bluetooth',
        success: () => { 
          wx.showToast({ title: '蓝牙权限请求: 用户同意', icon: "none" })
          resolve(true);
        },
        fail: (err) => { 
          wx.showToast({ title: '蓝牙权限请求: 用户拒绝或已拒绝过', icon: "none" })
          resolve(false);
        }
      });
    });
  }
  /**
   * 请求位置权限
   * @private
   */
  static _requestLocaAuth() {
    return new Promise((resolve) => {
      wx.authorize({
        scope: 'scope.userLocation',
        success: () => { 
          wx.showToast({ title: '位置权限请求: 用户同意', icon: "none" })
          resolve(true);
        },
        fail: (err) => { 
          wx.showToast({ title: '位置权限请求: 用户拒绝或已拒绝过', icon: "none" })
          resolve(false);
        }
      });
    });
  }
  /**
   * 检查蓝牙适配器状态并打开
   * @private
   */
  static _checkBluetoothAdapter() {
    return new Promise((resolve, reject) => {
      // 先检查蓝牙适配器是否可用
      wx.getSystemInfo({
        success: (sysInfo) => {
          if (!sysInfo.bluetoothEnabled) {
            // 系统蓝牙未打开，需要用户手动开启
            this._showOpenBluetoothModal();
            resolve(false);
            return;
          }
          
          // 系统蓝牙已打开，检查小程序适配器
          wx.openBluetoothAdapter({
            success: () => { 
              wx.showToast({ title: '蓝牙适配器初始化成功', icon: "none" })
              resolve(true);
            },
            fail: (err) => {  
              // 根据错误码提供更具体的提示
              let errorMsg = '蓝牙初始化失败';
              switch (err.errCode) {
                case 10001:
                  errorMsg = '当前蓝牙适配器不可用，请检查手机蓝牙是否开启';
                  break;
                case 10002:
                  errorMsg = '没有找到指定设备';
                  break;
                case 10003:
                  errorMsg = '连接超时，请重试';
                  break;
                case 10004:
                  errorMsg = '设备连接失败';
                  break;
                case 10005:
                  errorMsg = '设备已断开连接';
                  break;
                case 10009:
                  errorMsg = '系统版本过低，不支持蓝牙功能';
                  break;
              }
              
              wx.showToast({
                title: errorMsg,
                icon: 'none',
                duration: 3000
              });
              reject(err);
            }
          });
        },
        fail: reject
      });
    });
  }

  /**
   * 显示引导开启权限的弹窗
   * @private
   */
  static _showGuideModal() {
    return new Promise((resolve) => {
      wx.showModal({
        title: '需要蓝牙权限',
        content: '请在小程序设置中开启"使用蓝牙"权限，才能连接设备',
        confirmText: '去设置',
        cancelText: '取消',
        success: (res) => {
          if (res.confirm) {
            // 跳转到小程序设置页面
            wx.openSetting({
              success: (settingRes) => {
                console.log('设置页授权结果:', settingRes.authSetting);
                resolve(settingRes.authSetting['scope.bluetooth'] === true);
              }
            });
          } else {
            resolve(false);
          }
        }
      });
    });
  }

  /**
   * 显示打开手机蓝牙的引导
   * @private
   */
  static _showOpenBluetoothModal() {
    wx.showModal({
      title: '请打开手机蓝牙',
      content: '检测到手机蓝牙未开启，请先开启手机蓝牙功能',
      showCancel: false,
      confirmText: '知道了',
      success: () => {
        // 可以在这里跳转到系统蓝牙设置（部分安卓机支持）
        // wx.openBluetoothAdapter(); // 再次尝试
      }
    });
  }

  /**
   * 显示错误提示
   * @private
   */
  static _showErrorModal(error) {
    wx.showModal({
      title: '蓝牙初始化失败',
      content: `错误代码: ${error.errCode || '未知'}\n${error.errMsg || '未知错误'}`,
      showCancel: false,
      confirmText: '确定'
    });
  }

  /**
   * 关闭蓝牙适配器（在退出小程序时调用）
   */
  static closeBluetoothAdapter() {
    return new Promise((resolve) => {
      wx.closeBluetoothAdapter({
        success: () => {
          console.log('蓝牙适配器已关闭');
          resolve(true);
        },
        fail: (err) => {
          console.warn('关闭蓝牙适配器失败:', err);
          resolve(false);
        }
      });
    });
  }
}

export default BluetoothPermission;