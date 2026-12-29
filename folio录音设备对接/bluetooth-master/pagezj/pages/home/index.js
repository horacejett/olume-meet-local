 var eventbus = require('../../../utils/eventbus.js')
 import {
   setHasLogin,
   setPhone,
   setUserName,
   setLoginRole,
   setUserPower,
   getUserInfo,
   getAccessToken,
   getNstUserInfo
 } from '../../../utils/storage.js'
 import {
   getTransactionListNew,
   getGoodsList
 } from '../../../utils/servce'
 import Toast from '../../../utils/toast'
 import logs from '../../../utils/logs'
 import common from '../../../utils/common'
 import md5 from '../../../utils/md5'

 let query
 Page({

   /**
    * 页面的初始数据
    */
   data: {
     dateVisible: false,
     dataValue: '',
     listVisible: false,
     dialogInfo: {
       title: '',
       msg: '该功能需要先登录，是否前往?'
     },
     searchInfo: '',
     pId: '',
     pName: '全部',
     proList: [],
     // 刷新
     baseRefresh: {
       value: false,
     },
     tabHPx: 0,
     pageNumber: 1,
     pageSize: 10,
     total: 0,
     navbarHeight: 0,
     mList: [],
     isCheck: false,
     showTextAndTitle: false,
     contentStr: '',
     confirmBtn: {
       content: '关闭',
       variant: 'base'
     },
     checkState:[]
   },

   /**
    * 生命周期函数--监听页面加载
    */
   onLoad(options) {
     this.setData({
       checkState: getApp().globalData.checkState
     })
     eventbus.sub('loginBus', this, function (content) {
       this.setData({
         dataValue: common.getDayData(),
       })
      //  this.getGoods()
       this.getTransactionList()
     })
   },

   /**
    * 生命周期函数--监听页面初次渲染完成
    */
   onReady() {
     var _this = this
     query = wx.createSelectorQuery();
     // TODO 你需要执行的任务
     query.select('#sticky').boundingClientRect(rect => {
       console.log(JSON.stringify(rect));
       _this.setData({
         tabHPx: rect.height
       })
     }).exec();

     this.setData({
       dataValue: common.getDayData(),
     })
    //  this.getGoods()
     this.getTransactionList()
   },

   /**
    * 生命周期函数--监听页面显示
    */
   onShow() {

   },
   // 选择日期
   dataClick() {
     this.setData({
       dateVisible: true
     })
   },
   // 选择字典
   dictClick() {
     this.setData({
       listVisible: true
     })
   },
   // 日期弹窗回调
   onConfirm(e) {
     const {
       value
     } = e?.detail;
     this.setData({
       dataValue: value,
       dateVisible: false,
       total: 0,
       pageNumber: 1,
       pageSize: 10
     }, () => {
       this.getTransactionList()
     });
   },
   // 前往登录
   loginClick() {
     wx.navigateTo({
       url: '/pages/login/login',
     })
   },
   // 品类回调
   proAffirm(e) {
     const obj = this.data.proList.find(item => item.value == e.detail)
     //  console.log('e=' + JSON.stringify(obj)) 
     this.setData({
       pId: obj.value,
       pName: obj.label,
       total: 0,
       pageNumber: 1,
       pageSize: 10
     }, () => {
       this.getTransactionList()
     });
   },
   // 报告
   bgClick(e) {
     getApp().globalData.transferOData = e.detail
     wx.navigateTo({
       url: '../management/management',
     })
     if (e.detail.isCheck == '1') {
       getApp().globalData.transferOData = e.detail
       wx.navigateTo({
         url: '../management/management',
       })
     }
   },
   // 详情
   detailsClick(e) {
     getApp().globalData.transferOData = e.detail
     wx.navigateTo({
       url: '../details/details',
     })
   },
   //查看承诺达标合格证
   isClick(e) {
     const qualifiedUrl = e.detail.qualifiedUrl
     console.log('qualifiedUrl=' + qualifiedUrl)
     var contentStr = `商户已上传"承诺达标合格证"`
     var isCheck = true
     if (common.isNull(qualifiedUrl)) {
       contentStr = `商户暂未上传`
       isCheck = false
     }
     this.setData({
       isCheck: isCheck,
       showTextAndTitle: true,
       contentStr: contentStr,
     })
   },

   closeDialog() {
     this.setData({
       showTextAndTitle: false,
       contentStr: '',
     })
   },
   searchChange(e) {
     const str = e.detail.value;
     this.setData({
       searchInfo: str
     });
   },
   getGoods() {
     // 发起网络请求
     getGoodsList({}).then(json => {
       // var json = res.data
       logs.info("//获取品类返回=" + JSON.stringify(json))
       if (json.code == 200) {
         Toast.info(json.msg)
         var temList = json.data
         temList.unshift({
           zslId: "",
           zslGoodsCode: "",
           zslGoodsName: "全部"
         });
         const temArray = temList.map(item => ({
           zslId: item.zslId,
           label: item.zslGoodsName,
           value: item.zslGoodsCode
         }));
         this.setData({
           proList: temArray,
         })
       } else {
         Toast.info(json.msg)
       }
     }, err => {
       logs.info(err)
     })
   },
   queryClick() {
     this.onPullDownRefresh()
   },
   /**
    * 页面相关事件处理函数--监听用户下拉动作
    */
   onPullDownRefresh() {
     var _this = this
     this.setData({
       total: 0,
       pageNumber: 1,
       pageSize: 10
     }, () => {
       _this.getTransactionList()
     });
   },
   onScrolltolower() {
     var _this = this
     if (this.data.mList.length >= this.data.total) {
       return
     }
     this.setData({
       pageNumber: this.data.pageNumber + 1,
       pageSize: 10
     }, () => {
       _this.getTransactionList()
     });
   },
   getTransactionList() {
     this.setData({
       'baseRefresh.value': true
     });
     var tranTime = common.getTime()
     var tranDate = common.getDayDataNo()
     const prm = {
       merchCode: getNstUserInfo('merchcode'),
       goodsCode: this.data.searchInfo, 
       orderTime: '',
       pageNum: this.data.pageNumber,
       pageSize: this.data.pageSize,
       md5value: md5(getApp().globalData.openId + tranTime + tranDate + getApp().globalData.nskey)
     }
     logs.info("//获取列表参数=" + JSON.stringify(prm))
     getTransactionListNew(prm).then(json => {
       this.setData({
         'baseRefresh.value': false
       });
       logs.info("//获取列表返回=" + JSON.stringify(json))
       if (json.code == 200) {
         if (this.data.pageNumber > 1) {
           this.setData({
             total: json.total,
             mList: [...this.data.mList, ...json.rows]
           })
         } else {
           this.setData({
             total: json.total,
             mList: json.rows
           })
         }
       } else {
         Toast.info(json.msg)
         this.setData({
           total: 0,
           mList: []
         })
       }
     }, err => {
       logs.info(err)
       this.setData({
         'baseRefresh.value': false
       });
     })
   },
   /**
    * 生命周期函数--监听页面卸载
    */
   onUnload() {
     eventbus.cancel('loginBus', this)
   },
   /**
    * 用户点击右上角分享
    */
   onShareAppMessage() {
     
   }
 })