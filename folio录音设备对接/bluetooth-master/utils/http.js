import {
  getUuid,
  getAccessToken,
  getLoginRole,
  getOpenID

} from './storage'
import Toast from './toast'
import logs from './logs'
import common from './common'
const METHOD = {
  GET: 'GET',
  POST: 'POST',
  PUT: 'PUT',
  FORM: 'FORM',
  DELETE: 'DELETE',
}
const retries = 1 // 失败重连次数
const TIMEOUT = 30000
const request = (method, url, data, options) => {

  wx.showLoading({
    title: "加载中",
    mask: true
  });
  const headers = options ? options.header : {
    'Content-Type': 'application/json;charset=UTF-8'
  }
  // headers.uuid = getUuid()
  headers.Authorization = getAccessToken() // 不需要Token时，注销掉
  // headers.OpenID = getOpenID() // 不需要openid时，注销掉

  // ****************加密***********
  data['openId'] = getOpenID()
  const encryptStr =  common.sm2Encrypt(JSON.stringify(data))
  var dataJson = {data: encryptStr}
  // console.log('encryptStr=============='+JSON.stringify(dataJson))
  // ****************加密***********
  return new Promise((resolve, reject) => {
    const attemptRequest = (remainingRetries) => {
      wx.request({
        url: url,
        method: method,
        timeout: options ? options.timeout : TIMEOUT,
        data: dataJson,
        header: headers,
        success(res) {
          wx.hideLoading()
    
          if (res.statusCode === 200) {
            if (res.data.code === 401) {
              Toast.info("登录已过期,请重新登录！")
            } else {
              // ****************加密***********
              var jsonStr = common.sm2Decrypt(res.data.data)
              const json = JSON.parse(jsonStr)
              /**
               * ************ 这里是专门判断 两个微信绑同一张卡 时加密密钥会变情况 ************
               */ 
              // console.log('res'+JSON.stringify(json))
              if (json && json.retmsg) { 
                if (json.retmsg.includes("请求数据非法")) { 
                  Toast.error("一卡通在其他账号绑定，请重新登录!")
                  return 
                } 
              } 
              resolve(json);
            }
          } else {
            Toast.error("网络服务异常!")
          }
        },
        fail(err) {
          wx.hideLoading()
          logs.info('eeee=' + JSON.stringify(err))
          // 网络异常不通时可继续调3次
          if (remainingRetries > 0) {
            setTimeout(() => {
              attemptRequest(remainingRetries - 1);
            }, 200);
          } else {
            reject('网络异常，请联系管理员！')
          }
          // logs.info('eeee=' + JSON.stringify(err))
          // Toast.error("网络异常，请联系管理员")
        }
      })
    }
    attemptRequest(retries)
  })
}
 
const requestFile = (url, data, tempFilePaths, nameType) => {
  wx.showLoading({
    title: "上传中",
    mask: true
  });
  const headers = {
    'Content-Type': 'multipart/form-data'
  }
  headers.uuid = getUuid()
  headers.Authorization = getAccessToken() // 不需要Token时，注销掉

  // logs.info('data='+JSON.stringify(data))
  // logs.info('getAccessToken()='+getAccessToken())
  return new Promise(function (resolve, reject) {
    wx.uploadFile({
      url: url, //仅为示例，非真实的接口地址
      filePath: tempFilePaths,
      name: nameType, // 
      formData: data,
      header: headers,
      success(res) {
        // console.log('res'+JSON.stringify(res))
        wx.hideLoading()
        if (res.statusCode === 200) {
          if (res.data.code === 401) {
            Toast.info("登录已过期,请重新登录！")
          } else {
            // logs.info('res='+JSON.stringify(res.data))
            resolve(res.data);
          }
        } else {
          reject(res);
          //用户退出登录需要重新登录
          logs.info('res=' + JSON.stringify(res.data))
          if (res.data && res.data.meg) {
            Toast.error(res.data.meg)
          } else {
            Toast.error("服务器异常")
          }
        }
      },
      fail(err) {
        wx.hideLoading()
        reject(err)
        Toast.error("服务器异常")
      }
    })
  })
}
const postCard = (url, data) => {
  data.marketcode = 'W100000035'
  data.channel = '02'
  data.producttype = '1'
  data.rtucode = 'APP00001'
  data.terminalid = getApp().globalData.openId | 'xcx'  //'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36'//
  data.userip="192.168.0.1"
  return request(METHOD.POST, url, data, {
    header: {
      'content-type': 'application/json;charset=UTF-8',
    }
  })
}
const post = (url, data) => {
  return request(METHOD.POST, url, data, {
    header: {
      'content-type': 'application/json;charset=UTF-8',
    }
  })
}
const postx = (url, data) => {
  return request(METHOD.POST, url, data, {
    header: {
      'content-type': 'application/x-www-form-urlencoded',
    }
  })
}
const postf = (url, data, fileUrl) => {
  console.log('1data1=' + JSON.stringify(data))
  const businessTypeJSOn = {
    businessType: 'DD'
  };
  const s = {
    ...data,
    ...businessTypeJSOn
  }
  return requestFile(url, s, fileUrl, 'file')
}
const postfx = (url, data, fileUrl) => {
  const businessTypeJSOn = {
    businessType: 'DD'
  };
  const s = {
    ...data,
    ...businessTypeJSOn
  }
  return requestFile(url, s, fileUrl, 'imageData')
}
const json = (url, data) => {
  return request(METHOD.POST, url, data, null)
}

const get = (url, data) => {
  return request(METHOD.GET, url, data, null)
}

const getf = (url, data) => {
  return request(METHOD.GET, url, data, {
    header: {
      'content-type': 'application/x-www-form-urlencoded',
    }
  })
}

const put = (url, data) => {
  return request(METHOD.PUT, url, data, null)
}

const del = (url, data) => {
  return request(METHOD.DELETE, url, data, {
    header: {
      'content-type': 'application/x-www-form-urlencoded',
    }
  })
}



module.exports = {
  request,
  post,
  postCard,
  postx,
  postf,
  postfx,
  get,
  getf,
  json,
  put,
  del,
  METHOD
}