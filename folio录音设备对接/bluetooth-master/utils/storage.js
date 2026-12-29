const UUID = "uuid_key";
const ACCESS_TOKEN = "access_token";
const DATE_CACH = "date_cach"; 
const REFRESH_TOKEN = "refresh_token";
const USER_INFO = "user_info_obj";
const NST_USER_INFO = "nst_user_info_obj";  
const HAS_LOGIN = "has_login_key";
const ROLE_LOGIN = "role_login_key";
const APP_ID = "app_id";
const SESSION_KEY = "session_key";
const OPEN_ID = "open_id"
const USER_NAME = "user_name"
const PASSWORD = "password"
const PHONE = "phone"
const HEAD = "head"
const NICKNAME = "nickname"
const USERPOWER = "userPower" //表示当前登录的是会员还是员工 0会员 1员工

const CACHEGOODS = "cachegoods"

const createUUID = () => {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
    var r = Math.random() * 16 | 0,
      v = c == 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
}
module.exports = {
  // 写入uuid
  setUuid(val) {
    wx.setStorageSync(UUID, val);
  },
  // 获取uuid
  getUuid() {
    let uuid = wx.getStorageSync(UUID)
    if (!uuid) {
      uuid = createUUID()
      wx.setStorageSync(UUID, uuid);
    }
    return uuid;
  },
  //设置token
  setDataCach(val) {
    wx.setStorageSync(DATE_CACH, val);
  },
   //获取token
  getDataCach() {
    return wx.getStorageSync(DATE_CACH)
  },
   //获取token
   getAccessToken() {
    return wx.getStorageSync(ACCESS_TOKEN)
  },
  //获取token
  getAccessToken() {
    return wx.getStorageSync(ACCESS_TOKEN)
  },
  //设置账号
  setUserName(val) {
    wx.setStorageSync(USER_NAME, val);
  },
  //获取账号
  getUserName() {
    return wx.getStorageSync(USER_NAME)
  },
  //设置登录员工还是会员
  setUserPower(val) {
    wx.setStorageSync(USERPOWER, val);
  },
  //获取员工还是会员
  getUserPower() {
    return wx.getStorageSync(USERPOWER)
  },  
  //设置密码
  setPassword(val) {
    wx.setStorageSync(PASSWORD, val);
  },
  //获取密码
  getPassword() {
    return wx.getStorageSync(PASSWORD)
  },
  //设置token
  setAccessToken(val) {
    wx.setStorageSync(ACCESS_TOKEN, val);
  },
  //获取token
  getAccessToken() {
    return wx.getStorageSync(ACCESS_TOKEN)
  },
  // 设置用户信息
  setUserInfo(val) {
    wx.setStorageSync(USER_INFO, JSON.stringify(val));
    // console.log("JSON.stringify(val)=" + JSON.stringify(val))
  },
  // 设置用户信息 getUserInfo
  updateUserInfo(key, value1, key2, value2, key3, value3) {
    try {
      var obj = wx.getStorageSync(USER_INFO)

      if (obj) {
        var objp = JSON.parse(obj)
        objp[`${key}`] = value1;
        objp[`${key2}`] = value2;
        objp[`${key3}`] = value3;
        wx.setStorageSync(USER_INFO, JSON.stringify(objp));
      }
    } catch (e) {
      Toast.info('连接超时！')
    }
  },
  // 设置用户信息
  updateUserInfo2(key, value1) {
    try {
      var obj = wx.getStorageSync(USER_INFO)

      if (obj) {
        var objp = JSON.parse(obj)
        objp[`${key}`] = value1;
        wx.setStorageSync(USER_INFO, JSON.stringify(objp));
      }
    } catch (e) {
      Toast.info('连接超时！')
    }
  },
  // 获取用户信息
  getUserInfo(key) { 
    try {
      var obj = wx.getStorageSync(USER_INFO)
      if (obj) {
        return JSON.parse(obj)[`${key}`];
      }
    } catch (e) {
      Toast.info('连接超时！')
    }

    return ''
  }, 
  // 农商通设置用户信息
  setNstUserInfo(val) {
    wx.setStorageSync(NST_USER_INFO, JSON.stringify(val));
  }, 
  // 农商通设置用户信息
  updateNstUserInfo(key, value1) {
    try {
      var obj = wx.getStorageSync(NST_USER_INFO) 
      if (obj) {
        var objp = JSON.parse(obj)
        objp[`${key}`] = value1;
        wx.setStorageSync(NST_USER_INFO, JSON.stringify(objp));
      }
    } catch (e) {
      Toast.info('连接超时！')
    }
  },
  // 农商通设置用户信息
  getNstUserInfo(key) { 
    try {
      var obj = wx.getStorageSync(NST_USER_INFO)
      if (obj) {
        return JSON.parse(obj)[`${key}`];
      }
    } catch (e) {
      Toast.info('连接超时！')
    } 
    return ''
  }, 
  // 写入登录
  setHasLogin(val) {
    wx.setStorageSync(HAS_LOGIN, val);
  },
  // 获取是否登录
  getHasLogin() {
    return wx.getStorageSync(HAS_LOGIN);
  },
  // 写入手机号
  setPhone(val) {
    wx.setStorageSync(PHONE, val);
  },
  // 获取是否登录
  getPhone() {
    return wx.getStorageSync(PHONE);
  },
  // 写入角色
  setLoginRole(val) {
    wx.setStorageSync(ROLE_LOGIN, val);
  },
  // 获取角色
  getLoginRole() {
    return wx.getStorageSync(ROLE_LOGIN);
  },
  // 写入appid
  setAppId(val) {
    wx.setStorageSync(APP_ID, val);
  },
  // 写入sessionKey
  setSessionKey(val) {
    wx.setStorageSync(SESSION_KEY, val);
  },
  // 获取sessionKey
  getSessionKey() {
    return wx.getStorageSync(SESSION_KEY);
  },
  // 写入openID
  setOpenID(val) {
    wx.setStorageSync(OPEN_ID, val);
  },
  // 获取写入openID
  getOpenID() {
    return wx.getStorageSync(OPEN_ID);
  },
  // 写入头像
  setHead(val) {
    wx.setStorageSync(HEAD, val);
  },
  // 获取头像
  getHead() {
    return wx.getStorageSync(HEAD);
  },
  // 写入昵称
  setNickname(val) {
    wx.setStorageSync(NICKNAME, val);
  },
  // 获取昵称
  getNickname() {
    return wx.getStorageSync(NICKNAME);
  },
  // 写入商品缓存
  setCachegoods(val) {
    var arrList = []
    const jsonStr = wx.getStorageSync(CACHEGOODS);
    if (jsonStr != '') {
      arrList = JSON.parse(jsonStr)
    }
    // 插入新数据到数组头部
    arrList.unshift(val);
    // 如果长度超过 10，移除最后一项
    if (arrList.length > 10) {
      arrList.pop();
    }
    wx.setStorageSync(CACHEGOODS, JSON.stringify(arrList));
  },
  // 获取商品缓存
  getCachegoods() {
    var arrList = []
    const jsonStr = wx.getStorageSync(CACHEGOODS);
    console.log('jsonStr=' + jsonStr)
    if (jsonStr != '') {
      arrList = JSON.parse(jsonStr)
    }
    return arrList;
  },
  // 字符串格式化(%s )

};