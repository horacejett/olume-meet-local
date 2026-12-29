import {
  get,
  getf,
  post,
  postCard,
  postx,
  postf,
  postfx,
  del,
  request,
  METHOD
} from './http'
import {
  setAccessToken,
  setUserInfo
} from "./storage"
import logs from './logs'
import commonUtils from './common'

const APP_URL = {
 
  common: " ", //   生产 
  ossUrl: " ", // oss文件预览地址
}
 
const APP_ID = {
  pro: 'wx6e9bc99639c95d43', 
  debug: "wx7e0e00d4945795bf", 
}
const getUrl = (urlName) => {
  return APP_URL['common']
}
const getOssUrl = () => {
  return APP_URL['ossUrl']
}
const getAppId = () => {
  return APP_ID['pro']
}
module.exports = {
  getUrl: getUrl,
  getAppId: getAppId,
  getOssUrl: getOssUrl,
  // 获取openid
  getCode: (data) => post(APP_URL.common + '/business/wechat/getOpenId', data).then(res => {
    return res
  }),
  // 获取token
  getToken: (data) => post(APP_URL.common + '/business/applet/getToken', data).then(res => {
    return res
  }), 
}