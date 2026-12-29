<template>
  <view v-if="visible" class="policy-mask" @tap="$emit('close')">
    <view class="policy-dialog" @tap.stop>
      <view class="policy-header">
        <text class="policy-header__title">{{ isPrivacy ? '《隐私政策》' : '《平台会员服务协议》' }}</text>
        <view class="policy-close" @tap="$emit('close')">
          <text class="policy-close__icon">×</text>
        </view>
      </view>

      <scroll-view class="policy-scroll" scroll-y>
        <view v-if="isPrivacy" class="policy-content">
          <text class="policy-date">生效日期：2026年7月9日</text>
          <text class="policy-date">更新日期：2026年7月9日</text>
          <text class="policy-paragraph">我们提供的是在线会议录音上传通道服务。用户在小程序中选择本机录音文件后，小程序会将该文件转发到用户所属组织指定的后台系统。我们不保存录音文件，不读取录音内容，也不对录音进行识别、转写、分析、训练或其他处理。</text>
          <text class="policy-paragraph">请你在使用前阅读本政策。你点击同意或继续使用本小程序，即表示你已了解并同意本政策。</text>
          <text class="policy-section">一、我们处理哪些信息</text>
          <text class="policy-subsection">1. 手机号码</text>
          <text class="policy-paragraph">小程序登录需要使用手机号码。我们获取手机号码的目的，是确认你是否属于对应组织，以及你是否有权使用该组织配置的上传通道。</text>
          <text class="policy-paragraph">我们不会基于手机号码建立独立的个人账号体系，不会用手机号码生成用户画像，也不会将手机号码用于营销推广。</text>
          <text class="policy-paragraph">如你的组织已经在后台配置了成员关系，我们可能会使用你的手机号码与组织授权名单进行匹配。匹配结果只用于判断你是否可以进入对应组织的上传页面。</text>
          <text class="policy-subsection">2. 组织关联信息</text>
          <text class="policy-paragraph">为保证录音能被转发到正确的后台系统，我们可能会处理你的组织标识、组织名称、通道配置、登录状态等必要信息。</text>
          <text class="policy-paragraph">这些信息只用于确认上传目标，不用于其他目的。</text>
          <text class="policy-subsection">3. 录音文件</text>
          <text class="policy-paragraph">录音文件由你主动选择并上传。文件来源于你的手机本地存储，是否上传由你自行决定。</text>
          <text class="policy-paragraph">我们对录音文件只做一件事：按照你所属组织的配置，将文件转发到该组织指定的后台系统。</text>
          <text class="policy-paragraph">我们不会做以下事情：</text>
          <text class="policy-list-item">（1）不会保存录音文件；</text>
          <text class="policy-list-item">（2）不会备份录音文件；</text>
          <text class="policy-list-item">（3）不会打开或人工查看录音内容；</text>
          <text class="policy-list-item">（4）不会对录音做语音识别、转写、摘要或分析；</text>
          <text class="policy-list-item">（5）不会提取录音中的说话人、文字、声纹或其他内容信息；</text>
          <text class="policy-list-item">（6）不会将录音用于广告、营销、用户画像；</text>
          <text class="policy-list-item">（7）不会将录音用于模型训练或算法训练；</text>
          <text class="policy-list-item">（8）不会向与你所属组织无关的第三方提供录音。</text>
          <text class="policy-paragraph">录音转发完成后，文件由接收该文件的组织后台系统负责保存、管理和使用。该后台系统不是由本小程序留存录音。</text>
          <text class="policy-subsection">4. 必要的运行日志</text>
          <text class="policy-paragraph">为保障小程序能正常运行、排查上传失败或接口异常，我们可能会记录必要的运行日志，例如登录时间、上传时间、文件大小、文件格式、转发状态、错误信息、设备类型、微信版本、网络状态等。</text>
          <text class="policy-paragraph">运行日志不包含录音内容。我们不会通过日志识别、还原或分析会议内容。</text>
          <text class="policy-section">二、我们不处理哪些信息</text>
          <text class="policy-paragraph">除非你主动提供，或法律法规另有要求，我们不会收集你的姓名、身份证号、通讯录、精确位置、订单信息、支付信息、收货地址、相册照片、会议内容文字、声纹信息或其他与上传通道无关的信息。</text>
          <text class="policy-section">三、录音上传前请你确认</text>
          <text class="policy-paragraph">录音可能包含会议参与人的声音、发言内容或其他信息。请你在上传前确认：</text>
          <text class="policy-list-item">1. 你有权上传该录音；</text>
          <text class="policy-list-item">2. 录音上传符合你所在组织的内部要求；</text>
          <text class="policy-list-item">3. 如法律法规或组织规则要求取得会议参与人的同意，你已完成相应告知或授权。</text>
          <text class="policy-section">四、信息保存</text>
          <text class="policy-paragraph">我们不保存你上传的录音文件。</text>
          <text class="policy-paragraph">手机号码、组织关联信息和必要运行日志，仅在提供服务、维护系统安全、排查问题或履行法律义务所需的范围内保存。超过必要期限后，我们会删除或匿名化处理。</text>
          <text class="policy-section">五、信息共享</text>
          <text class="policy-paragraph">我们不会出售你的个人信息。</text>
          <text class="policy-paragraph">我们仅在以下情况下使用或提供必要信息：</text>
          <text class="policy-list-item">1. 按你的操作，将录音转发到你所属组织指定的后台系统；</text>
          <text class="policy-list-item">2. 使用微信小程序提供的手机号授权登录能力；</text>
          <text class="policy-list-item">3. 根据法律法规、司法机关或行政机关的要求提供；</text>
          <text class="policy-list-item">4. 为排查故障、维护系统安全，在必要范围内由技术服务人员处理相关日志。</text>
          <text class="policy-section">六、你的权利</text>
          <text class="policy-paragraph">你可以要求查询、更正或删除我们处理的与你有关的信息，也可以撤回授权或停止使用本小程序。</text>
          <text class="policy-paragraph">撤回手机号授权后，你可能无法继续登录或使用上传通道。</text>
          <text class="policy-paragraph">如你需要处理个人信息相关问题，可以联系我们。</text>
          <text class="policy-section">七、政策更新</text>
          <text class="policy-paragraph">如果小程序功能发生变化，例如新增录音识别、转写、存储、会议纪要或其他数据处理功能，我们会先更新本政策，并在必要时重新取得你的授权。</text>
          <text class="policy-paragraph">在未另行告知并取得必要授权前，我们不会改变录音文件的处理方式。</text>
        </view>

        <view v-else class="policy-content">
          <text class="policy-date">生效日期：2026年7月9日</text>
          <text class="policy-date">更新日期：2026年7月16日</text>
          <text class="policy-paragraph">欢迎使用智能会议助手。本协议适用于你通过本小程序使用会议录音、音频文件上传、实时转写、会议纪要、待办提取、会议内容查询及导出等服务。实际可用功能以你所属组织已开通的服务和页面展示为准。</text>
          <text class="policy-section">一、服务内容</text>
          <text class="policy-paragraph">平台为组织用户提供会议内容记录与整理工具，帮助你完成会议录音采集、音频上传、语音转写、智能总结、待办事项整理、会议资料查看和导出等操作。</text>
          <text class="policy-paragraph">部分功能依赖网络、设备权限、音频质量、组织配置或第三方基础能力。平台会尽力保持服务稳定，但不承诺所有功能在任何时间、任何设备或任何网络环境下均可正常使用。</text>
          <text class="policy-section">二、账号、组织与使用权限</text>
          <text class="policy-paragraph">你通过微信手机号授权登录后，平台会根据你所属组织的成员关系、角色和权限配置向你提供相应服务。你应使用本人或经组织授权的账号，不得出租、出借、转让或以其他方式允许他人使用。</text>
          <text class="policy-paragraph">组织管理员可以依据组织管理需要配置成员、会议数据访问范围、模板和服务能力。因组织权限调整、成员关系变化或组织停用导致的服务变化，平台将按当前有效配置执行。</text>
          <text class="policy-section">三、会议内容与上传授权</text>
          <text class="policy-paragraph">你对上传、录制或提交至平台的音频、文字、附件及其包含的会议内容负责。你应确保自己有权处理相关内容，并已按照法律法规、所在组织制度和会议规则完成必要的告知、授权或审批。</text>
          <text class="policy-list-item">1. 不得上传违法违规、侵害他人合法权益或不应由你处理的内容；</text>
          <text class="policy-list-item">2. 不得绕过组织权限访问、下载、传播或导出他人的会议内容；</text>
          <text class="policy-list-item">3. 涉及个人信息、商业秘密、国家秘密或其他敏感内容时，应遵守适用的保密和数据管理要求。</text>
          <text class="policy-paragraph">在提供服务所必需的范围内，你授权平台及你所属组织对上述内容进行存储、传输、转写、总结、检索、展示和导出处理；内容的归属及后续使用权限仍依法律法规、组织制度和你与相关权利人的约定确定。</text>
          <text class="policy-section">四、智能转写与会议纪要</text>
          <text class="policy-paragraph">平台可基于会议音频或文字生成转写结果、会议纪要、待办事项、重点结论等辅助内容。该类内容受录音质量、说话人表达、上下文和模型能力影响，可能存在遗漏、误识别或理解偏差。</text>
          <text class="policy-paragraph">你应在使用、分享、导出或据此作出业务决策前进行必要核对。智能生成内容仅作为会议整理辅助，不构成法律、财务、医疗、安全生产或其他专业意见，也不替代人工确认、组织审批或现场处置。</text>
          <text class="policy-section">五、数据处理与保护</text>
          <text class="policy-paragraph">平台会按照《隐私权政策》处理个人信息。会议音频、转写文本、纪要及相关资料的存储位置、保存期限、访问范围和处理方式，以你所属组织的部署模式、服务配置和管理规则为准。</text>
          <text class="policy-paragraph">你应妥善保管登录状态和设备，不得通过攻击、逆向、爬取、干扰、批量调用或其他不正当方式影响平台安全、性能或其他用户的正常使用。</text>
          <text class="policy-section">六、服务变更与终止</text>
          <text class="policy-paragraph">平台可能基于产品迭代、组织配置、法律法规或安全需要调整、暂停或终止部分功能。涉及重要服务变化时，平台会通过小程序页面、组织通知或其他合理方式告知。</text>
          <text class="policy-paragraph">如你违反本协议、组织管理规则或适用法律法规，平台或组织有权在必要范围内限制、暂停或终止你的使用权限，并依法采取相应措施。</text>
          <text class="policy-section">七、知识产权与反馈</text>
          <text class="policy-paragraph">平台的软件、界面、标识、技术和服务内容受相关法律保护。未经授权，你不得复制、修改、出租、出售、传播或用于开发与平台构成实质竞争的产品或服务。</text>
          <text class="policy-paragraph">你向平台提交的使用建议、问题反馈，不影响你对原始内容享有的权利；平台可以在不披露你的个人信息和保密内容的前提下，用于改进产品和服务。</text>
          <text class="policy-section">八、协议更新与联系</text>
          <text class="policy-paragraph">平台可能根据服务变化更新本协议。更新后的协议将在小程序内公示；如法律法规要求或变更对你的权利有重大影响，平台会通过合理方式提示你重新阅读或确认。</text>
          <text class="policy-paragraph">如你对本协议、组织权限或会议内容处理有疑问，请优先联系你所属组织的管理员或通过小程序公示的渠道反馈。</text>
        </view>
      </scroll-view>
    </view>
  </view>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  type: { type: String, required: true },
  visible: { type: Boolean, default: false },
})

defineEmits(['close'])

const isPrivacy = computed(() => props.type === 'privacy')
</script>

<style scoped>
.policy-mask {
  position: fixed;
  inset: 0;
  z-index: 30;
  display: flex;
  align-items: flex-end;
  background: rgba(15, 23, 42, 0.58);
}

.policy-dialog {
  width: 100%;
  max-height: 86vh;
  overflow: hidden;
  background: #ffffff;
  border-top-left-radius: 40rpx;
  border-top-right-radius: 40rpx;
  box-shadow: 0 -20rpx 60rpx rgba(15, 23, 42, 0.22);
}

.policy-header {
  position: relative;
  height: 112rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-bottom: 2rpx solid #e2e8f0;
}

.policy-header__title {
  font-size: 34rpx;
  font-weight: 800;
  color: #0f172a;
}

.policy-close {
  position: absolute;
  right: 28rpx;
  top: 28rpx;
  width: 56rpx;
  height: 56rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #f1f5f9;
}

.policy-close__icon {
  margin-top: -2rpx;
  font-size: 36rpx;
  line-height: 1;
  color: #64748b;
}

.policy-scroll {
  height: calc(86vh - 112rpx);
}

.policy-content {
  padding: 32rpx 40rpx calc(48rpx + env(safe-area-inset-bottom));
}

.policy-date,
.policy-paragraph,
.policy-list-item,
.policy-section,
.policy-subsection {
  display: block;
  word-break: break-all;
}

.policy-date {
  margin-bottom: 8rpx;
  font-size: 24rpx;
  line-height: 1.65;
  color: #64748b;
}

.policy-paragraph,
.policy-list-item {
  margin-top: 24rpx;
  font-size: 27rpx;
  line-height: 1.8;
  color: #334155;
}

.policy-list-item {
  margin-top: 12rpx;
}

.policy-section {
  margin-top: 44rpx;
  font-size: 31rpx;
  font-weight: 800;
  line-height: 1.5;
  color: #0f172a;
}

.policy-subsection {
  margin-top: 32rpx;
  font-size: 29rpx;
  font-weight: 700;
  line-height: 1.5;
  color: #1e3a8a;
}
</style>
