module.exports = {
    info(msg, duration = 1500) {
      wx.showToast({ title: msg, icon: "none", duration })
    },
    infoLong(msg, duration = 2000) {
      wx.showToast({ title: msg, icon: "none", duration })
    },
    error(msg, duration = 1500) {
      wx.showToast({ title: msg, icon: "error", duration })
    },
    loading(msg, duration = 1500) {
      wx.showToast({ title: msg, icon: "loading", duration })
    },
    success(msg, duration = 1500) {
      wx.showToast({ title: msg, icon: "success", duration })
    },
    infoFun(msg, duration = 1500, callback) {
      wx.showToast({ title: msg, icon: "none", duration ,success: callback})
    },  
    hideToast() {
      wx.hideToast()
    },
    hideLoading() {
      wx.hideLoading()
    }
  }