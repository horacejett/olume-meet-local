let log = null;
//#ifdef MP-WEIXIN  
log = wx.getRealtimeLogManager ? wx.getRealtimeLogManager() : null
//#endif  

function info() {
  if (!log) return
  console.log(arguments[0], arguments[1])
  log.info.apply(log, arguments)
}

module.exports = {
  info: info,
  // warn() {  
  //   if (!log) return  
  //   log.warn.apply(log, arguments)  
  // },  
  // error() {  
  //   if (!log) return  
  //   log.error.apply(log, arguments)  
  // },  
  // setFilterMsg(msg) { // 从基础库2.7.3开始支持  
  //   if (!log || !log.setFilterMsg) return  
  //   if (typeof msg !== 'string') return  
  //   log.setFilterMsg(msg)  
  // }  
}