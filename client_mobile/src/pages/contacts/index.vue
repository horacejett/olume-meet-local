<template>
  <view class="page-bg">
    <view class="contacts-container">
      <!-- 头部 -->
      <view class="page-header">
        <view class="back-btn" @tap="goBack">
          <text class="back-icon">‹</text>
        </view>
        <text class="page-title">通讯录</text>
        <view class="add-btn" @tap="onAdd">
          <text class="add-icon">+</text>
        </view>
      </view>

      <!-- 搜索框 -->
      <view class="search-wrapper">
        <input
          class="search-input"
          v-model="searchKeyword"
          placeholder="搜索成员 / 部门"
          placeholder-class="search-placeholder"
        />
      </view>

      <view v-if="currentUser" class="self-card">
        <text class="self-label">当前账号</text>
        <view class="contact-item self-item">
          <view class="contact-left">
            <view class="contact-avatar" :style="{ background: selfBg }">
              <text class="contact-avatar-text" :style="{ color: selfFg }">{{ selfInitial }}</text>
            </view>
            <view class="contact-info">
              <text class="contact-name">{{ currentUser.displayName || currentUser.username }}</text>
              <text class="contact-role">{{ currentUser.email || currentUser.role || '已登录' }}</text>
            </view>
          </view>
          <text class="contact-status status-online">在线</text>
        </view>
      </view>

      <text class="hint-text">以下为示例成员，企业通讯录接口就绪后可替换为真实数据。</text>

      <!-- 联系人列表 -->
      <view class="contact-list-card">
        <view class="contact-list">
          <view v-for="(contact, idx) in filteredContacts" :key="idx" class="contact-item">
            <view class="contact-left">
              <view class="contact-avatar" :style="{ background: contact.bgColor }">
                <text class="contact-avatar-text" :style="{ color: contact.textColor }">{{ contact.name[0] }}</text>
              </view>
              <view class="contact-info">
                <text class="contact-name">{{ contact.name }}</text>
                <text class="contact-role">{{ contact.role }}</text>
              </view>
            </view>
            <text class="contact-status" :class="contact.statusClass">{{ contact.statusText }}</text>
          </view>
        </view>
      </view>
    </view>
  </view>
</template>

<script>
import { getCurrentUser } from '@/api/auth'

const DEMO = [
  { name: '李明', role: '算法负责人', statusText: '在线', statusClass: 'status-online', bgColor: '#dbeafe', textColor: '#1d4ed8' },
  { name: '王工', role: '离线引擎架构', statusText: '忙碌', statusClass: 'status-busy', bgColor: '#e0e7ff', textColor: '#4338ca' },
  { name: '陈雨', role: '客户成功经理', statusText: '在线', statusClass: 'status-online', bgColor: '#d1fae5', textColor: '#047857' },
  { name: '周婷', role: '项目运营', statusText: '离线', statusClass: 'status-offline', bgColor: '#fef3c7', textColor: '#b45309' },
]

export default {
  data() {
    return {
      searchKeyword: '',
      currentUser: null,
      contacts: DEMO,
    }
  },
  computed: {
    filteredContacts() {
      const q = (this.searchKeyword || '').trim().toLowerCase()
      if (!q) return this.contacts
      return this.contacts.filter(
        (c) =>
          (c.name && c.name.toLowerCase().includes(q)) ||
          (c.role && c.role.toLowerCase().includes(q))
      )
    },
    selfInitial() {
      const n = this.currentUser && (this.currentUser.displayName || this.currentUser.username)
      return (n && n[0]) || '?'
    },
    selfBg() {
      return '#dbeafe'
    },
    selfFg() {
      return '#1d4ed8'
    },
  },
  onLoad() {
    getCurrentUser()
      .then((u) => {
        this.currentUser = u
      })
      .catch(() => {})
  },
  methods: {
    goBack() {
      uni.navigateBack({ fail: () => uni.switchTab({ url: '/pages/mine/index' }) })
    },
    onAdd() {
      uni.showToast({ title: '功能开发中', icon: 'none' })
    },
  },
}
</script>

<style scoped>
.page-bg {
  min-height: 100vh;
  background: linear-gradient(135deg, #E8EDFF 0%, #DFF1FF 50%, #E2FAF2 100%);
}
.contacts-container {
  max-width: 750rpx;
  margin: 0 auto;
  padding: 0 32rpx;
  padding-top: calc(env(safe-area-inset-top) + 96rpx);
  padding-bottom: 60rpx;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16rpx;
}
.back-btn {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4rpx 12rpx rgba(0, 0, 0, 0.05);
}
.back-icon {
  font-size: 44rpx;
  color: #334155;
  font-weight: 300;
}
.page-title {
  font-size: 36rpx;
  font-weight: 600;
  color: #0f172a;
}
.add-btn {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: #2563eb;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4rpx 12rpx rgba(37, 99, 235, 0.3);
}
.add-icon {
  font-size: 40rpx;
  color: #fff;
  font-weight: 300;
}

/* 搜索 */
.search-wrapper {
  border-radius: 56rpx;
  background: #fff;
  padding: 12rpx 24rpx;
  box-shadow: 0 4rpx 12rpx rgba(0, 0, 0, 0.04);
  margin-bottom: 24rpx;
}
.search-input {
  width: 100%;
  padding: 20rpx 0;
  font-size: 28rpx;
  background: transparent;
}
.search-placeholder {
  color: #94a3b8;
}

.self-card {
  margin-bottom: 16rpx;
}
.self-label {
  font-size: 24rpx;
  color: #64748b;
  display: block;
  margin-bottom: 12rpx;
  padding-left: 8rpx;
}
.self-item {
  border: 2rpx solid rgba(37, 99, 235, 0.2);
}
.hint-text {
  font-size: 22rpx;
  color: #94a3b8;
  display: block;
  margin-bottom: 16rpx;
  padding: 0 8rpx;
  line-height: 1.5;
}

/* 联系人列表 */
.contact-list-card {
  background: #fff;
  border-radius: 56rpx;
  padding: 32rpx;
  box-shadow: 0 4rpx 12rpx rgba(0, 0, 0, 0.04);
}
.contact-list {
  display: flex;
  flex-direction: column;
  gap: 20rpx;
}
.contact-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24rpx;
  border-radius: 32rpx;
  background: #f8fafc;
}
.contact-left {
  display: flex;
  align-items: center;
  gap: 20rpx;
}
.contact-avatar {
  width: 88rpx;
  height: 88rpx;
  border-radius: 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.contact-avatar-text {
  font-size: 32rpx;
  font-weight: 600;
}
.contact-name {
  font-size: 28rpx;
  font-weight: 500;
  color: #0f172a;
  display: block;
}
.contact-role {
  font-size: 22rpx;
  color: #94a3b8;
  display: block;
  margin-top: 4rpx;
}
.contact-status {
  font-size: 22rpx;
}
.status-online {
  color: #059669;
}
.status-busy {
  color: #94a3b8;
}
.status-offline {
  color: #94a3b8;
}
</style>
