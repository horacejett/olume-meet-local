# HTTPS 与 WebSocket 轻量加密交互方案

## 一、整体设计

本方案用于小程序直连本地算力盒子时的鉴权与安全传输。

整体链路：

```text
小程序 -> 本地算力盒子
```

安全基础：

1. 所有 HTTPS 请求必须使用 `https://`。
2. 所有 WebSocket 请求必须使用 `wss://`。
3. 业务数据依靠 HTTPS / WSS 的 TLS 通道加密。
4. 额外签名 `sign` 只用于验证请求是否可信。
5. 盒子通过时间戳和 `nonce` 防止重放攻击。

## 二、HTTPS 业务请求交互方案

### 1. 交互流程

HTTPS 业务请求不经过 ECS 中转，小程序直接请求盒子接口。

流程：

```text
1. 小程序准备业务请求参数
2. 小程序生成 ts、nonce
3. 小程序根据 uid、ts、nonce 计算 sign
4. 小程序发送 HTTPS 请求
5. 业务参数正常放在 Query 或 Body 中
6. 鉴权参数放在 Header 中
7. 盒子校验 Header 中的 sign
8. 校验通过后执行具体业务逻辑
```

示例接口：

```text
POST https://box-domain.com/get-status
POST https://box-domain.com/start-meeting
POST https://box-domain.com/stop-meeting
POST https://box-domain.com/update-config
```

### 2. HTTPS 请求参数设计

鉴权参数放在 Header 中。

```http
X-App-Uid: 13800000000
X-App-Ts: 1776758400
X-App-Nonce: a8f3d91c
X-App-Sign: 9f3a7c...
```

字段说明：

| 字段 | 说明 |
|---|---|
| `X-App-Uid` | 用户 ID 或手机号 |
| `X-App-Ts` | 秒级时间戳 |
| `X-App-Nonce` | 随机字符串 |
| `X-App-Sign` | HMAC-SHA256 签名 |

业务参数正常放在 Body 或 Query 中，不参与签名。

```json
{
  "meeting_id": "mtg_001",
  "detail": true
}
```

### 3. HTTPS 签名规则

待签名字段：

```text
uid
ts
nonce
```

按参数名字典序排序后拼接：

```text
nonce=a8f3d91c&ts=1776758400&uid=13800000000
```

签名公式：

```text
sign = HMAC-SHA256(Static_Secret, "nonce=a8f3d91c&ts=1776758400&uid=13800000000")
```

输出格式：

```text
hex
```

### 4. HTTPS 请求示例

```http
POST /get-status HTTP/1.1
Host: box-domain.com
Content-Type: application/json
X-App-Uid: 13800000000
X-App-Ts: 1776758400
X-App-Nonce: a8f3d91c
X-App-Sign: 9f3a7c...

{
  "meeting_id": "mtg_001",
  "detail": true
}
```

### 5. 小程序端 Demo

```javascript
const crypto = require('crypto');

function buildSign(params, secret) {
  const baseStr = Object.keys(params)
    .sort()
    .map((key) => `${key}=${params[key]}`)
    .join('&');

  return crypto
    .createHmac('sha256', secret)
    .update(baseStr)
    .digest('hex');
}

function requestBoxApi(path, data, secret, uid) {
  const authParams = {
    uid,
    ts: Math.floor(Date.now() / 1000),
    nonce: Math.random().toString(36).substring(2, 10)
  };

  const sign = buildSign(authParams, secret);

  wx.request({
    url: `https://box-domain.com${path}`,
    method: 'POST',
    data,
    header: {
      'Content-Type': 'application/json',
      'X-App-Uid': authParams.uid,
      'X-App-Ts': String(authParams.ts),
      'X-App-Nonce': authParams.nonce,
      'X-App-Sign': sign
    },
    success(res) {
      console.log('请求成功:', res.data);
    },
    fail(err) {
      console.error('请求失败:', err);
    }
  });
}
```

### 6. 盒子端 HTTPS 校验伪代码

```javascript
app.use((req, res, next) => {
  const uid = req.headers['x-app-uid'];
  const ts = req.headers['x-app-ts'];
  const nonce = req.headers['x-app-nonce'];
  const clientSign = req.headers['x-app-sign'];

  if (!uid || !ts || !nonce || !clientSign) {
    return res.status(403).send('Missing auth params');
  }

  const now = Math.floor(Date.now() / 1000);

  if (Math.abs(now - Number(ts)) > 300) {
    res.setHeader('X-Server-Time', String(now));
    return res.status(403).send('Timestamp expired');
  }

  if (nonceCache.has(nonce)) {
    return res.status(403).send('Replay request');
  }

  const baseStr = `nonce=${nonce}&ts=${ts}&uid=${uid}`;
  const expected = hmacSha256(BoxLocalSecret, baseStr);

  if (clientSign !== expected) {
    return res.status(403).send('Invalid sign');
  }

  nonceCache.set(nonce, true, 300);

  next();
});
```

## 三、WebSocket 交互方案

### 1. 交互流程

WebSocket 用于实时音频传输。

流程：

```text
1. 小程序准备连接盒子的 WSS 地址
2. 小程序生成 uid、ts、nonce、sign
3. 小程序把鉴权参数拼到 WSS URL Query 上
4. 盒子在握手阶段校验 query 参数
5. 校验通过，返回 101 升级协议
6. 小程序持续发送 ArrayBuffer 音频数据
7. 盒子持续处理音频并返回转写结果
8. 断开后重新生成 ts、nonce、sign 再连接
```

### 2. WSS 握手 URL

```text
wss://box-domain.com/ws?uid=13800000000&ts=1776758400&nonce=a8f3d91c&sign=9f3a7c...
```

参数说明：

| 参数 | 说明 |
|---|---|
| `uid` | 用户 ID 或手机号 |
| `ts` | 秒级时间戳 |
| `nonce` | 随机字符串 |
| `sign` | HMAC-SHA256 签名 |

### 3. WSS 签名规则

WSS 与 HTTPS 保持一致。

待签名字段：

```text
uid
ts
nonce
```

按参数名字典序排序后拼接：

```text
nonce=a8f3d91c&ts=1776758400&uid=13800000000
```

签名公式：

```text
sign = HMAC-SHA256(Static_Secret, "nonce=a8f3d91c&ts=1776758400&uid=13800000000")
```

### 4. 小程序端 Demo

```javascript
const crypto = require('crypto');

function buildSign(params, secret) {
  const baseStr = Object.keys(params)
    .sort()
    .map((key) => `${key}=${params[key]}`)
    .join('&');

  return crypto
    .createHmac('sha256', secret)
    .update(baseStr)
    .digest('hex');
}

function buildWssUrl(baseUrl, secret, uid) {
  const params = {
    uid,
    ts: Math.floor(Date.now() / 1000),
    nonce: Math.random().toString(36).substring(2, 10)
  };

  const sign = buildSign(params, secret);

  const query = Object.keys(params)
    .sort()
    .map((key) => `${key}=${encodeURIComponent(params[key])}`)
    .join('&');

  return `${baseUrl}?${query}&sign=${encodeURIComponent(sign)}`;
}

const socketUrl = buildWssUrl(
  'wss://box-domain.com/ws',
  'YourBoxSecret',
  '13800000000'
);

const socketTask = wx.connectSocket({
  url: socketUrl,
  success() {
    console.log('WebSocket 开始连接');
  }
});

socketTask.onOpen(() => {
  console.log('WebSocket 已连接');

  // 后续直接发送音频 ArrayBuffer
  // socketTask.send({ data: audioArrayBuffer });
});

socketTask.onMessage((res) => {
  console.log('收到盒子消息:', res.data);
});

socketTask.onClose(() => {
  console.log('WebSocket 已断开');
});
```

### 5. 盒子端 WSS 校验伪代码

```javascript
function onWSSUpgradeRequest(request) {
  const { uid, ts, nonce, sign } = request.query;

  if (!uid || !ts || !nonce || !sign) {
    return reject(403, 'Missing auth params');
  }

  const now = Math.floor(Date.now() / 1000);

  if (Math.abs(now - Number(ts)) > 300) {
    return reject(403, 'Timestamp expired', {
      'X-Server-Time': String(now)
    });
  }

  if (nonceCache.has(nonce)) {
    return reject(403, 'Replay request');
  }

  const baseStr = `nonce=${nonce}&ts=${ts}&uid=${uid}`;
  const expected = hmacSha256(BoxLocalSecret, baseStr);

  if (sign !== expected) {
    return reject(403, 'Invalid sign');
  }

  nonceCache.set(nonce, true, 300);

  return acceptConnection();
}
```

## 四、异常与安全处理

### 1. 时间戳过期

盒子校验：

```text
abs(now - ts) <= 300 秒
```

如果失败，返回：

```http
403 Forbidden
X-Server-Time: 1776758455
```

小程序处理：

```text
1. 读取 X-Server-Time
2. 计算本地与盒子时间偏移
3. 使用偏移后的时间重新生成 ts 和 sign
4. 重试请求
```

### 2. Nonce 防重放

盒子维护最近 5 分钟的 nonce：

```text
nonceCache
```

规则：

```text
1. nonce 第一次出现，允许通过
2. nonce 重复出现，直接拒绝
3. nonce 过期后自动清理
```

建议缓存 TTL：

```text
300 秒
```

### 3. 断连恢复

WebSocket 断开后：

```text
1. 小程序重新生成 ts
2. 小程序重新生成 nonce
3. 小程序重新计算 sign
4. 重新发起 WSS 握手
```

不要复用旧的 WSS URL。

### 4. 日志脱敏

如果 WebSocket 使用 Query 传 sign，盒子日志必须脱敏：

```text
原始：/ws?uid=13800000000&ts=1776758400&nonce=a8f3d91c&sign=9f3a7c
脱敏：/ws?uid=13800000000&ts=1776758400&nonce=***&sign=***
```

HTTPS Header 日志也不要打印完整 `X-App-Sign`。

## 五、最终简化版总结

### HTTPS

```text
业务参数：正常放 Body 或 Query
鉴权参数：放 Header
签名字段：uid、ts、nonce
签名公式：HMAC-SHA256(secret, "nonce=xxx&ts=xxx&uid=xxx")
```

请求示例：

```http
POST https://box-domain.com/get-status
X-App-Uid: 13800000000
X-App-Ts: 1776758400
X-App-Nonce: a8f3d91c
X-App-Sign: 9f3a7c...

{
  "meeting_id": "mtg_001"
}
```

### WebSocket

```text
鉴权参数：放 URL Query
签名字段：uid、ts、nonce
签名公式：与 HTTPS 一致
握手通过后：直接传 ArrayBuffer 音频流
```

连接示例：

```text
wss://box-domain.com/ws?uid=13800000000&ts=1776758400&nonce=a8f3d91c&sign=9f3a7c...
```

### 盒子统一校验逻辑

```text
1. 检查 uid、ts、nonce、sign 是否存在
2. 检查 abs(now - ts) <= 300 秒
3. 检查 nonce 是否重复
4. 计算 HMAC-SHA256(secret, "nonce=xxx&ts=xxx&uid=xxx")
5. 对比 sign
6. 通过后执行业务逻辑或建立 WSS 连接
```
