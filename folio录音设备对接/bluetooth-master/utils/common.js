const sm2 = require('miniprogram-sm-crypto').sm2
const sm3 = require('miniprogram-sm-crypto').sm3
const sm4 = require('miniprogram-sm-crypto').sm4
import base64 from './lib/base64';
var AES = require('./cryptojs').AES;
var DES = require('./cryptojs').DES;
const CryptoJS = require('./crypto-js');

const cipherMode = 1; // 1 - C1C3C2，0 - C1C2C3，默认为1
 
const publicKey = "";
const privateKey = ""
const sm4Key = ''; // 可以为 16 进制串或字节数组，要求为 128 比特
 
function readDeviceKey() {
  const key = wx.getStorageSync('folio.protocolAesKey');
  if (!key) throw new Error('请配置 Folio 设备协议密钥');
  return key;
}
// 初始向量
const desIv = "0123456789ABCDEF";
module.exports = {
  // sm2加密
  sm2Encrypt(text) {
    return sm2.doEncrypt(text, publicKey, cipherMode)
  },
  // sm2解密
  sm2Decrypt(text) {
    return sm2.doDecrypt(text, privateKey, cipherMode)
  },
  // sm3加密不可逆 
  sm3Encrypt(text) {
    return sm3(text)
  },
  // sm4加密
  sm4Encrypt(text) {
    return sm4.encrypt(text, sm4Key)
  },
  // sm4解密
  sm4Decrypt(encryptData) {
    return sm4.decrypt(encryptData, sm4Key)
  },
  // 加密
  base64Encrypt(text) {
    let base64 = new Base64();
    return base64.encode(text);
  },
  // 解密
  base64Decrypt(base) {
    let base64 = new Base64();
    return base64.decode(base);
  },
 
  encrypt(message) {
    const keyUtf8 = CryptoJS.enc.Utf8.parse(readDeviceKey());
    const ivUtf8 = keyUtf8; // 这里iv可以和key相同，也可以设定其他值
    const encrypted = CryptoJS.AES.encrypt(message, keyUtf8, {
      iv: ivUtf8,
      mode: CryptoJS.mode.CBC,
      padding: CryptoJS.pad.Pkcs7
    });
    return encrypted.toString();
  }, 
  decrypt(encryptedMessage) {
    var encryptedHexStr = CryptoJS.enc.Hex.parse(encryptedMessage);
    var srcs = CryptoJS.enc.Base64.stringify(encryptedHexStr);
    console.log('srcs=' + srcs);
    const keyUtf8 = CryptoJS.enc.Utf8.parse(readDeviceKey());
    const ivUtf8 = keyUtf8; // 这里iv可以和key相同，也可以设定其他值
    const decrypted = CryptoJS.AES.decrypt(srcs, keyUtf8, {
      iv: ivUtf8,
      mode: CryptoJS.mode.CBC,
      padding: CryptoJS.pad.Pkcs7
    });
    var decryptedStr = decrypted.toString(CryptoJS.enc.Utf8);
    return decryptedStr.toString();
  },

  /**
   * 模拟后端的 key 处理
   * @param {string} key base64 字符串
   * @returns {CryptoJS.lib.WordArray} 8字节密钥
   */
  processKey(key) {
    // 1. toUtf8
    if (!key || key.length < 8) {
      throw new Error("秘钥长度不够: " + key);
    }
    if (key.length < 16) {
      throw new Error("秘钥长度不足16位，无法截取前8+后8: " + key);
    }
    const first8 = key.substring(0, 8);
    const last8 = key.substring(key.length - 8);
    return first8 + last8;
  },

  /**
   * 加密
   * @param {string} text 明文
   * @param {string} key Base64 key
   * @param {string} charset 字符集, 支持utf-8
   */
  desEncrypt(text, desKeyStr, charset = 'utf-8') {
    const keyUtf8 = this.processKey(desKeyStr);
    console.log('desKey=' + keyUtf8)
    // 2. base64 解码 key
    const keyWords = CryptoJS.enc.Base64.parse(keyUtf8);

    // 3. 只取前8字节
    const key8Bytes = CryptoJS.lib.WordArray.create(keyWords.words.slice(0, 2), 8);

    // 4. 明文处理
    let textWords;
    if (charset.toLowerCase() === 'utf-8') {
      textWords = CryptoJS.enc.Utf8.parse(text);
    } else {
      throw new Error('Only utf-8 supported');
    }

    // 5. DES 加密 (ECB + Pkcs7Padding)
    const encrypted = CryptoJS.DES.encrypt(textWords, key8Bytes, {
      mode: CryptoJS.mode.ECB,
      padding: CryptoJS.pad.Pkcs7
    });


    return encrypted.toString(); // Base64
  },

  /**
   * 解密
   * @param {string} cipherText 密文（Base64）
   * @param {string} key Base64 key
   * @param {string} charset 字符集, 支持utf-8
   */
  desDecrypt(cipherText, desKeyStr, charset = 'utf-8') {
    const desKey = this.processKey(desKeyStr);
    const decrypted = CryptoJS.DES.decrypt({
      ciphertext: CryptoJS.enc.Base64.parse(cipherText)
    }, desKey, {
      mode: CryptoJS.mode.ECB,
      padding: CryptoJS.pad.Pkcs7
    });

    return charset.toLowerCase() === 'utf-8' ?
      CryptoJS.enc.Utf8.stringify(decrypted) :
      (() => {
        throw new Error('只支持UTF-8');
      })();
  },
  convertDate(dateStr) {
    return dateStr.replace(/\//g, '-');
  },

  getProfileContent(str) {
    var parts = str.split('29181'); //生产29181  测试29282
    switch (getApp().globalData.envVersion) {
      case 'release': //正式版
        parts = str.split('29181');
        break;
      default:
        parts = str.split('29282');
        break;
    }
    if (parts.length > 1) {
      return parts[1]; // 返回"profile"之后的部分
    }
    return ''; // 如果没有找到"profile"，返回空字符串
  },
  /**
   * 字符为空返回“”
   * @returns {Boolean} true：是；false：不是；
   */
  isNullStr(val) {
    if (val == null || typeof (val) == "undefined" || val == '') {
      return ""
    }
    return val
  },
  /**
   * 判断对象数组中某些字段是否为空
   * @param {*} obj ：待判断的对象数组
   * @param {*} fields ：需要校验的字段数组
   */
  areFieldsEmpty(array, fields) {
    return array.every(obj => fields.every(field => obj[field] && obj[field].toString().trim() !== ''));
  },
  /**
   * 判断对象中多个字段是否为空
   * @param {*} obj 
   * @param {*} fields 
   */
  areFieldsObjEmpty(obj, fields) {
    return fields.every(field => this.isNullF(obj[field]));
  },

  /**
   * 非空校验
   */
  isNull(val) {
    // 数字0 过滤
    if (typeof val === "number") {
      return false
    }

    if (val == null || typeof (val) == "undefined" || val == '') {
      return true
    }
    return false
  },
  isNullF(val) {
    if (typeof val === "number") {
      return true
    }
    if (val == null || typeof (val) == "undefined" || val == '') {
      return false
    }
    return true
  },
  getNickName(val) {
    if (val == null || typeof (val) == "undefined" || val == '') {
      return generateRandomCode(12)
    }
    return val
  },
  /**
   * 对象非空检验
   */
  isObjectEmpty(obj) {
    if (obj == null || typeof (obj) == "undefined" || Object.keys(obj).length === 0) {
      return true
    }
    return false
  },
  /**
   * 数组非空校验
   */
  isArrayEmpty(arr) {
    if (arr == null || typeof (arr) == "undefined" || !Array.isArray(arr) || arr.length < 1) {
      return true
    }
    return false
  },
  /**
   * 字符串分隔
   * @param {*} str : 待分割字符
   * @param {*} type : 分隔符 
   */
  getSplit(str, type) {
    if (str == null || typeof (str) == "undefined" || str == '') {
      return []
    }
    return str.split(type || ',');
  },
  /**
   * 将数组换成一个字符串,用分隔符隔开
   * @param {*} arr 
   */
  getJoin(arr, type) {
    if (this.isArrayEmpty(arr)) {
      return ''
    }
    return arr.join(type || ",");
  },
  //获取当前时：分：秒
  getTime() {
    var date = new Date()
    var hour = date.getHours() < 10 ? "0" + date.getHours() : date.getHours()
    var minute = date.getMinutes() < 10 ? "0" + date.getMinutes() : date.getMinutes()
    var second = date.getSeconds() < 10 ? "0" + date.getSeconds() : date.getSeconds()
    return `${hour}:${minute}:${second}`
  },
  // 获取当前年-月-日
  getDayData() {
    const dateObj = new Date();
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}-${month}-${day}`; // 格式化日期
  },
  /**
   * 根据参考日期，获取dayCount天后的年-月-日
   * @param {*} date : 参考日期
   * @param {*} dayCount : 多少天后
   */
  getDateDayCount(date, dayCount) {
    var dateObj = new Date(date);
    dateObj.setDate(dateObj.getDate() + dayCount);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}-${month}-${day}`; // 格式化日期
  },
  /**
   * 根据参考日期，获取monthCount月后的年-月
   * @param {*} date : 参考日期
   * @param {*} monthCount : 多少月后
   */
  getDateMontheCount(date, monthCount) {
    var dateObj = new Date(date);
    dateObj.setMonth(dateObj.getMonth() + monthCount);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    return `${year}-${month}`; // 格式化日期
  },

  /**
   * 获取当前年月日
   */
  getDayDataNo() {
    const dateObj = new Date();
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}${month}${day}`; // 格式化日期
  },
  /**
   * 获取当前dayCount天后的年-月-日
   * @param {*} date : 参考日期
   * @param {*} dayCount : 多少天后
   */
  getDayDataCount(dayCount) {
    const dateObj = new Date();
    dateObj.setDate(dateObj.getDate() + dayCount); //获取AddDayCount天后的日期 
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}-${month}-${day}`; // 格式化日期
  },
  /**
   * 获取当前dayCount天后的年月日（返回格式无-）
   * @param {*} date : 参考日期
   * @param {*} dayCount : 多少天后
   */
  getDayDataCountNo(dayCount) {
    const dateObj = new Date();
    dateObj.setDate(dateObj.getDate() + dayCount); //获取AddDayCount天后的日期 
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}${month}${day}`; // 格式化日期
  },
  /**
   * 获取当前dayCount天后的月日（返回格式无-）
   * @param {*} date : 参考日期
   * @param {*} dayCount : 多少天后
   */
  getMDDataCount(dayCount) {
    const dateObj = new Date();
    dateObj.setDate(dateObj.getDate() + dayCount); //获取AddDayCount天后的日期 
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${month}月${day}日`; // 格式化日期
  },

  /**
   * 获取当前年-月-日 时:分:秒 
   */
  getDatetime() {
    const dateObj = new Date();
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    const hour = dateObj.getHours() < 10 ? "0" + dateObj.getHours() : dateObj.getHours()
    const minute = dateObj.getMinutes() < 10 ? "0" + dateObj.getMinutes() : dateObj.getMinutes()
    const second = dateObj.getSeconds() < 10 ? "0" + dateObj.getSeconds() : dateObj.getSeconds()
    return `${year}-${month}-${day} ${hour}:${minute}:${second}`; // 格式化日期
  },
  /**
   * 获取当前年月日 时:分:秒 
   */
  getDatetimeNo() {
    const dateObj = new Date();
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    const hour = dateObj.getHours() < 10 ? "0" + dateObj.getHours() : dateObj.getHours()
    const minute = dateObj.getMinutes() < 10 ? "0" + dateObj.getMinutes() : dateObj.getMinutes()
    const second = dateObj.getSeconds() < 10 ? "0" + dateObj.getSeconds() : dateObj.getSeconds()
    return `${year}${month}${day} ${hour}:${minute}:${second}`; // 格式化日期
  },
  /**
   * 获取当前月份
   */
  getMonthe() {
    const dateObj = new Date();
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    return month; // 格式化日期
  },
  /**
   * 获取当前年-月
   */
  getDateMonthe() {
    const dateObj = new Date();
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    return `${year}-${month}`; // 格式化日期
  },
  /**
   * 获取当前年月日数组形式
   */
  getYearMouth() {
    let today = new Date();
    let dateObj = new Date(today.getFullYear(), today.getMonth(), 1);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return [year, month, day]
  },
  /**
   * 获取当前月第一天，返回用formt分隔符
   * @param formt ：分隔符
   */
  getFirstDay(formt) {
    let today = new Date();
    let dateObj = new Date(today.getFullYear(), today.getMonth(), 1);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}${formt}${month}${formt}${day}`
  },
  /**
   * 获取当前月最后一天，返回用formt分隔符
   * @param formt ：分隔符
   */
  getLastDay(formt) {
    let today = new Date();
    let dateObj = new Date(today.getFullYear(), today.getMonth() + 1, 0);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}${formt}${month}${formt}${day}`
  },
  /**
   * 获取当前月份，monthCount月后的年月日
   * @param monthCount ：分隔符
   */
  getMonthNo(monthCount) {
    const dateObj = new Date();
    dateObj.setMonth(dateObj.getMonth() + monthCount);
    const year = dateObj.getFullYear(); // 获取当前年份
    const month = ("0" + (dateObj.getMonth() + 1)).slice(-2);
    const day = ("0" + dateObj.getDate()).slice(-2); // 获取当前日期
    return `${year}${month}${day}`; // 格式化日期
  },
  /**
   * 金额分转元 
   */
  fToy(amount) {
    const amt = Number(amount) / 100
    if (amt <= 0) {
      return '0.00'
    }
    return amt.toFixed(2)
  },
  /**
   * 金额元转分
   */
  yTof(amount) {
    // 假设 Price 已经是以元为单位的字符串
    const price = parseFloat(amount); // 转换为浮点数  
    // 将浮点数金额转换为以分为单位的整数
    const priceInCents = Math.round(price * 100)
    return priceInCents.toFixed(0)
  },
  isTenMinutesFromNow(timestamp) {
    if (timestamp == null || typeof (timestamp) == "undefined" || timestamp == '') {
      return false
    }
    const now = Date.now();
    const tenMinutesMs = 10 * 60 * 1000; // 10分钟毫秒数

    // 计算绝对差值
    const diff = Math.abs(now - timestamp);

    return diff <= tenMinutesMs;
  },
  /**
   * 将yyyymmdd格式转化为yyyy年mm月dd日
   * @param {*} value 
   */
  formatYYYYMMDD(value) {
    const s = String(value || '').trim();
    // 必须是 8 位数字
    if (!/^\d{8}$/.test(s)) return ''; // 或抛错： throw new Error('invalid date format')
    const y = s.slice(0, 4);
    const m = s.slice(4, 6);
    const d = s.slice(6, 8);
    // 简单校验月份/天数范围（不做闰年复杂判断可选）
    const mi = Number(m),
      di = Number(d);
    if (mi < 1 || mi > 12) return '';
    if (di < 1 || di > 31) return '';
    return `${y}年${m}月${d}日`;
  },
  /**
   * 计算两个日期时间差多少天时分
   */
  getDifference(date1Str, date2Str) {
    // 两个日期字符串
    // 将日期字符串转换为 JavaScript Date 对象
    const date1 = new Date(date1Str.replace(/-/g, '/'));
    const date2 = new Date(date2Str.replace(/-/g, '/'));

    // 计算时间差（毫秒）
    const timeDiff = Math.abs(date1 - date2);

    // 计算天、小时和分钟
    const days = Math.floor(timeDiff / (1000 * 60 * 60 * 24));
    const hours = Math.floor((timeDiff % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60));
    const minutes = Math.floor((timeDiff % (1000 * 60 * 60)) / (1000 * 60));

    // 格式化输出
    const output = `${days}天${hours}小时${minutes}分钟`;

    return output;
  },
  /**
   * 计算两个日期时间差多少月
   */
  monthsBetween(date1, date2) {

    if (date1 == null || typeof (date1) == "undefined" || date1 == '' ||
      date2 == null || typeof (date2) == "undefined" || date2 == '') {
      return ""
    }
    // 将输入日期转换为Date对象
    var startDate = new Date(date1);
    var endDate = new Date(date2);

    // 获取起始年份和月份
    var startYear = startDate.getFullYear();
    var startMonth = startDate.getMonth();

    // 获取结束年份和月份
    var endYear = endDate.getFullYear();
    var endMonth = endDate.getMonth();

    // 计算年份差异和月份差异
    var yearsDifference = endYear - startYear;
    var monthsDifference = endMonth - startMonth;

    // 如果月份差异为负数，则年份减1
    if (monthsDifference < 0) {
      yearsDifference--;
      monthsDifference += 12;
    }

    // 返回年份差异乘以12加上月份差异
    return yearsDifference * 12 + monthsDifference;
  },

  /**
   * 比较两个日期的大小, date1Str>=date2Str 返回true，否则反正true
   */
  getCompare(date1Str, date2Str) {
    // 将日期字符串转换为 JavaScript Date 对象
    const date1 = new Date(date1Str.replace(/-/g, '/'));
    const date2 = new Date(date2Str.replace(/-/g, '/'));

    // 比较两个时间
    if (date1 >= date2) {
      return true;
    } else {
      return false;
    }
  },
  /**
   * 计算两个日期时间差多少天
   */
  daysBetween(date1, date2) {
    const oneDay = 24 * 60 * 60 * 1000; // 每天的毫秒数
    const firstDate = new Date(date1);
    const secondDate = new Date(date2);

    // 计算时间差的绝对值
    const differenceMs = Math.abs(firstDate - secondDate);

    // 计算差多少天
    return Math.round(differenceMs / oneDay) + 1;
  },

  /**
   * 字符串去除空格
   */
  formatEmty(card) {
    return card.replace(/\s/g, '');
  },
  /**
   * 银行卡格式化,每四位加一个空格 
   */
  formatCardNumber(card) {
    let cardNumber = '';
    cardNumber = card.replace(/\s/g, ''); // 去除之前可能存在的空格
    cardNumber = cardNumber.replace(/(\d{4})(?=\d)/g, '$1 '); // 每四位数字后添加一个空格
    return cardNumber
  },
  getLastFourChars(str) {
    return str.slice(-4);
  },

  /**
   * 手机号简单校验 
   */
  validatePhoneNumber(phoneNumber) {
    const regex = /^1[3456789]\d{9}$/;
    return regex.test(phoneNumber);
  },

  /**
   * 银行卡格式校验
   */
  validateCardNumber(card) {
    // 银行卡号正则表达式
    const cardNumberRegex = /^(\d{16}|\d{19})$/;
    if (cardNumberRegex.test(card)) {
      // 银行卡号格式正确
      return true;
    } else {
      // 银行卡号格式不正确
      return false;
    }
  },

  /**
   * 身份证校验-最后一位正确性校验
   */
  validateIdCardNumber(val) {
    var p = /^[1-9]\d{5}(18|19|20)\d{2}((0[1-9])|(1[0-2]))(([0-2][1-9])|10|20|30|31)\d{3}[0-9Xx]$/;
    var factor = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2];
    var parity = [1, 0, 'X', 9, 8, 7, 6, 5, 4, 3, 2];
    var code = val.substring(17);
    if (p.test(val)) {
      var sum = 0;
      for (var i = 0; i < 17; i++) {
        sum += val[i] * factor[i];
      }
      if (parity[sum % 11] == code.toUpperCase()) {
        return true;
      }
    }
    return false;
  },
  /**
   * 金额校验
   */
  isValidAmount(amount) {
    // 检查是否为数值
    if (amount == null || typeof (amount) == "undefined" || amount == '') {
      return false;
    }
    // 检查是否包含除了数字和小数点以外的字符
    if (amount.toString().trim().match(/^\d+(\.\d{1,2})?$/) === null) {
      return true;
    }
    // 检查小数点后是否有多余的位数
    const decimalPart = amount.toString().split('.')[1];
    if (decimalPart && decimalPart.length > 2) { // 假设小数点后最多有两位
      return true;
    }
    // 检查是否为正数或零
    return amount < 0;
  },
  /**
   * 校验文件是否为图片，后缀是否为png和jpg
   */
  isPngOrJpg(filename) {
    // 正则表达式匹配文件后缀名为png或jpg
    const regex = /\.(png|jpg)$/;
    return regex.test(filename.toLowerCase());
  },
  // 校验是否正整数
  checkPositiveInteger(num) {
    return /^\d+$/.test(num);
  },
  /**
   * 车牌校验 
   */
  validateLicensePlate(plateNumber) {
    let reg = /^(([京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-Z](([0-9]{5}[DF])|([DF]([A-HJ-NP-Z0-9])[0-9]{4})))|([京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-Z][A-HJ-NP-Z0-9]{4}[A-HJ-NP-Z0-9挂学警港澳使领]))$/
    return reg.test(plateNumber);
  },

  /**
   * 把若干数组按指定的字段名进行分组
   */
  groupBy(list, propName) {
    return list.reduce((acc, item) => {
      const key = item[propName];
      if (!acc[key]) {
        acc[key] = [];
      }
      acc[key].push(item);
      return acc;
    }, {});
  },
  /**
   * 提取若干数组中指定字段组合成一个新数组
   */
  extractProps(arr, prop) {
    return arr.map((item) => item[prop]);
  },
  getFileName() {
    var date = new Date();

    var year = date.getFullYear();
    var month = date.getMonth() + 1;
    var strDate = date.getDate();
    if (month >= 1 && month <= 9) {
      month = "0" + month;
    }
    if (strDate >= 0 && strDate <= 9) {
      strDate = "0" + strDate;
    }

    var s = [];
    var hexDigits = "0123456789abcdef";
    for (var i = 0; i < 36; i++) {
      s[i] = hexDigits.substr(Math.floor(Math.random() * 0x10), 1);
    }
    s[14] = "4"; // bits 12-15 of the time_hi_and_version field to 0010
    s[19] = hexDigits.substr((s[19] & 0x3) | 0x8, 1); // bits 6-7 of the clock_seq_hi_and_reserved to 01
    s[8] = s[13] = s[18] = s[23] = "-";

    return year + '/' + month + '/' + strDate + '/' + s.join("")
  },
  /**
   * 给数组中某个元素求和
   */
  sumField(arr, field) {
    return arr.reduce((total, item) => total + (item[field] || 0), 0);
  },
  /**
   * 判断是否登录
   */
  isLogin(obj) {
    if (!getApp().globalData.isLogin) {
      uni.navigateTo({
        url: '/pages/login/login'
      })
      return
    }
    uni.navigateTo(obj)
  },
  validateEmail(email) {
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    return emailRegex.test(email);
  },
  safeSubstring(str, start, end) {
    // 输入验证
    if (typeof str !== 'string') {
      console.warn('safeSubstring: 第一个参数必须是字符串');
      return '';
    }

    // 确保 start 和 end 是数字
    start = parseInt(start, 10);
    end = parseInt(end, 10);

    // 检查是否有效数字
    if (isNaN(start) || isNaN(end)) {
      console.warn('safeSubstring: 起始或结束位置必须是有效数字');
      return '';
    }

    // 边界检查
    const length = str.length;

    if (start < 0) start = 0;
    if (start > length) start = length;

    if (end < 0) end = 0;
    if (end > length) end = length;

    // 确保 start <= end
    if (start > end) {
      [start, end] = [end, start]; // 交换
    }

    // 执行截取
    return str.substring(start, end);
  },
  /**
   * 判断数组中是否存在指定deviceId的设备
   * @param {Array} deviceArray - 设备数组
   * @param {string} targetDeviceId - 要查找的deviceId
   * @returns {boolean} - 是否存在
   */
  isDeviceIdExist(deviceArray, targetDeviceId) {
    // 基本安全检查
    if (!Array.isArray(deviceArray) || !targetDeviceId) {
      return false;
    }

    // 使用some()方法判断是否存在
    return deviceArray.some(device => {
      // 处理可能的undefined或null
      if (!device || !device.deviceId) {
        return false;
      }
      // 精确匹配
      return device.deviceId === targetDeviceId;
    });
  },
  parseDeviceData(hexString) {
    // 去掉空格
    hexString = hexString.replace(/\s+/g, '');

    // 转成字节数组
    const bytes = [];
    for (let i = 0; i < hexString.length; i += 2) {
      bytes.push(parseInt(hexString.substr(i, 2), 16));
    }

    // 读取4字节大端整数
    function readUInt32BE(start) {
      return (
        (bytes[start] << 24) |
        (bytes[start + 1] << 16) |
        (bytes[start + 2] << 8) |
        (bytes[start + 3])
      ) >>> 0; // 转无符号
    }

    // ===== 解析字段 =====
    const totalMemory = readUInt32BE(0);
    const freeMemory = readUInt32BE(4);
    console.log('freeMemory/totalMemory='+freeMemory+'/'+totalMemory)

    const chargeStatusMap = {
      0x00: "未充电",
      0x01: "充电中",
      0x02: "已充满"
    };

    const recordStatusMap = {
      0x00: "未录音",
      0x01: "录音中",
      0x02: "暂停中"
    };

    const totalMemoryKB = (totalMemory / 1024).toFixed(2);
    const freeMemoryKB = (freeMemory / 1024).toFixed(2);

    const result = {
      // 重点字段
      totalMemoryBytes: totalMemory,
      totalMemoryKB: totalMemoryKB,

      freeMemoryBytes: freeMemory,
      freeMemoryKB: freeMemoryKB,

      chargeStatus: chargeStatusMap[bytes[8]] || "未知状态",
      batteryPercent: bytes[9],

      recordStatus: recordStatusMap[bytes[10]] || "未知状态",

      version: `${bytes[11] || '0'}.${bytes[12]|| '0'}.${bytes[13]|| '0'}`,

      // 其他字段（可选）
      usbSupport: bytes[14] === 0x01,
      currentMode: bytes[15] === 0x01 ? "普通模式" : "电话模式",
      ledStatus: bytes[16] === 0x01 ? true : false
    };

    return result;
  },
  /**
   * CRC16-Modbus
   * @param {Uint8Array | number[]} data 字节数组
   * @returns {number} 16位CRC结果（已按小端序交换）
   */
  crc16Modbus(hex) {
    let crc = 0xFFFF;
    const data = this.hexToBytes(hex)
    for (let i = 0; i < data.length; i++) {
      crc ^= (data[i] & 0xFF);

      for (let j = 0; j < 8; j++) {
        if ((crc & 0x0001) !== 0) {
          crc = (crc >> 1) ^ 0xA001;
        } else {
          crc = crc >> 1;
        }
      }
    }
    // // 保证16位
    crc &= 0xFFFF;
    // // 交换高低字节（小端序）
    // crc = ((crc << 8) & 0xFF00) | ((crc >> 8) & 0x00FF);
    // return crc;

    return crc.toString(16).padStart(4, '0');
  },

  hexToBytes(hex) {
    hex = hex.replace(/\s+/g, '');
    const bytes = [];
    for (let i = 0; i < hex.length; i += 2) {
      bytes.push(parseInt(hex.substr(i, 2), 16));
    }
    return bytes;
  },

  /**
   * 微信小程序兼容版：解析协议数据
   * 状态(1B) + 文件大小(4B大端) + 文件名(UTF-8)
   */
  parseProtocol(hexStr) {
    // 1. 十六进制 → 字节数组
    const fileNameHex = this.safeSubstring(hexStr, 10, hexStr.length - 2)
    const bytes = [];
    for (let i = 0; i < hexStr.length; i += 2) {
      bytes.push(parseInt(hexStr.substr(i, 2), 16));
    }

    // 2. 状态
    const status = bytes[0];

    // 3. 文件大小（4字节大端，手动移位）
    let fileSize = (bytes[1] << 24) | (bytes[2] << 16) | (bytes[3] << 8) | bytes[4];
    fileSize = fileSize >>> 0; // 转为无符号32位
    let fileSizeStr = this.formatFileSize(fileSize)
    // 4. 文件名（以0x00结尾）
    const fileNameBytes = bytes.slice(5);
    let nullIndex = -1;
    for (let j = 0; j < fileNameBytes.length; j++) {
      if (fileNameBytes[j] === 0x00) {
        nullIndex = j;
        break;
      }
    }
    const nameBytes = nullIndex === -1 ? fileNameBytes : fileNameBytes.slice(0, nullIndex);

    // 5. UTF-8解码（关键！必须包含此函数）
    const fileName = this.decodeUTF8(nameBytes);

    return {
      doStr: '1',
      status,
      fileNameHex,
      fileSize,
      fileSizeStr,
      fileName
    };
  },
  formatTime(seconds) {
    if (isNaN(seconds) || seconds < 0) return '00:00';
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  },
  formatFileSize(bytes) {
    if (bytes === 0) return '0 B';

    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const k = 1024;

    const i = Math.floor(Math.log(bytes) / Math.log(k));
    const size = bytes / Math.pow(k, i);

    return size.toFixed(2) + ' ' + units[i];
  },
  hexToDecimal(hexString) {
    // 移除可能的0x或0X前缀，以及空格
    const cleanHex = hexString.replace(/^0x/i, '').trim();
    // 解析为十进制整数
    return parseInt(cleanHex, 16);
  },
  /**
   * UTF-8 字节数组 → 字符串（兼容微信小程序及所有旧环境）
   * @param {number[]} bytes 
   */
  decodeUTF8(bytes) {
    let encoded = '';
    for (let i = 0; i < bytes.length; i++) {
      let hex = bytes[i].toString(16);
      if (hex.length === 1) hex = '0' + hex;
      encoded += '%' + hex;
    }
    return decodeURIComponent(encoded);
  },

  mergeArrayBuffers(buffers) {
    let totalLength = 0;

    console.log(JSON.stringify(buffers));
    buffers.forEach(buffer => {
      totalLength += buffer.byteLength;
    });
    
    const result = new Uint8Array(totalLength);
    
    // console.log(JSON.stringify(result));
    let offset = 0;

    buffers.forEach(buffer => {
      result.set(new Uint8Array(buffer), offset);
      offset += buffer.byteLength;
    });

    return result.buffer;
  },
  saveAudioFile(audioChunks) {
    const fileSystemManager = wx.getFileSystemManager();

    const finalBuffer = this.mergeArrayBuffers(audioChunks);

    const filePath = `${wx.env.USER_DATA_PATH}/record_${Date.now()}.ogg`;

    fileSystemManager.writeFile({
      filePath: filePath,
      data: finalBuffer,
      encoding: 'binary',
      success: () => {
        console.log("音频文件生成成功:", filePath);
        // 可以直接播放测试
        return filePath
      },
      fail: (err) => {
        console.error("写入失败", err);
      }
    });
  },
  /**
   * 生成时间同步命令
   * 命令格式：命令字(2B) + 数据长度(2B) + 流水号(2B) + 数据内容(6B)
   * 数据内容：年偏移(1B) + 月(1B) + 日(1B) + 时(1B) + 分(1B) + 秒(1B)
   * @returns {ArrayBuffer} 包含完整命令的 ArrayBuffer
   */
  getTimeCommand(serial = 0) {
    const now = new Date();

    // 计算年偏移：当前年份 - 1970
    const yearOffset = now.getFullYear() - 1970;
    // 月份需要加1，因为 getMonth() 返回 0-11
    const month = now.getMonth() + 1;
    const day = now.getDate();
    const hour = now.getHours();
    const minute = now.getMinutes();
    const second = now.getSeconds();

    // 将流水号拆分为高8位和低8位（大端序）
    // const serialHigh = (serial >> 8) & 0xFF;
    // const serialLow = serial & 0xFF;

    // 构建字节数组
    const bytes = [
      yearOffset, month, day, hour, minute, second
    ];

    // 转换为十六进制字符串，每个字节补零成两位
    return bytes.map(b => b.toString(16).padStart(2, '0').toUpperCase()).join('');
  }

}

function generateRandomCode(length) {
  var chars = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz';
  var code = '';
  for (var i = 0; i < length; i++) {
    code += chars.charAt(Math.floor(Math.random() * chars.length));
  }
  return code;
}

// 定义Base64对象
function Base64() {

  // Base64字符集
  const base64Chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

  // 编码函数
  this.encode = function (str) {
    let result = '';
    for (let i = 0; i < str.length; i += 3) {
      let a = str.charCodeAt(i);
      let b = i + 1 < str.length ? str.charCodeAt(i + 1) : 0;
      let c = i + 2 < str.length ? str.charCodeAt(i + 2) : 0;

      let a1 = a >> 2,
        a2 = ((a & 3) << 4) | (b >> 4),
        a3 = ((b & 15) << 2) | (c >> 6),
        a4 = c & 63;

      result += base64Chars[a1] + base64Chars[a2] + (i + 1 < str.length ? base64Chars[a3] : '=') + (i + 2 < str.length ? base64Chars[a4] : '=');
    }
    return result;
  }

  // 解码函数
  this.decode = function (str) {
    let result = '';
    let i = 0;
    while (i < str.length) {
      let a = base64Chars.indexOf(str.charAt(i++));
      let b = base64Chars.indexOf(str.charAt(i++));
      let c = base64Chars.indexOf(str.charAt(i++));
      let d = base64Chars.indexOf(str.charAt(i++));

      let a1 = (a << 2) | (b >> 4);
      let a2 = ((b & 15) << 4) | (c >> 2);
      let a3 = ((c & 3) << 6) | d;

      result += String.fromCharCode(a1);
      if (c != 64) {
        result += String.fromCharCode(a2);
      }
      if (d != 64) {
        result += String.fromCharCode(a3);
      }
    }
    return result;
  }
}

function isValidAmount(input) {
  // 正则表达式解释：
  // ^ 表示字符串开始
  // [0-9]* 表示0个或多个数字
  // (\.[0-9]{1,2})? 表示一个小数点后跟1或2位数字，这个部分是可选的
  // $ 表示字符串结束
  const regex = /^\d*(\.\d{1,2})?$/;
  return regex.test(input);
}