# 微信手机号解密并返回盒子签名接口

> 给前端联调用的最小说明。  
> 这个接口负责：解密微信手机号，找到该手机号所属租户的启用盒子，然后返回 `signature`。

## 1. 接口信息

- 服务地址：`https://yihui.yihengshuzhi.com`
- 接口前缀：`/api`
- 实际接口：
  - `POST /api/app/wx/phone`
  - `POST /api/app/wx/phone/mock`
- 鉴权：不需要登录 Token

## 2. 真实接口

### `POST /api/app/wx/phone`

#### 请求体

```json
{
  "code": "wx.login 返回的 code",
  "encryptedData": "getPhoneNumber 返回的 encryptedData",
  "iv": "getPhoneNumber 返回的 iv"
}
```

#### 返回数据

```json
{
  "boxUrl": "https://box-tenant-a.example.com",
  "boxUuid": "box-tenant-a-001",
  "timestamp": 1745317200,
  "phone": "13800000000",
  "signature": "f2c8f4c0c4a9..."
}
```

#### 说明

- `phone` 是解密出来的手机号
- `boxUrl` 是这个手机号所属租户的盒子地址
- `boxUuid` 是盒子 ID
- `timestamp` 是签名时间戳，秒级
- `signature` 是最终给盒子用的签名
- 不返回 `signMessage`

#### 常见失败

- `参数不完整，需要 code, encryptedData, iv`
- `该手机号未注册，请先由管理员添加`
- `该租户无启用状态的算力盒子`

## 3. Mock 接口

### `POST /api/app/wx/phone/mock`

#### 请求体

```json
{
  "phone": "13800000000",
  "boxUrl": "https://mock-box.local",
  "boxUuid": "mock-box-001"
}
```

#### 返回数据

```json
{
  "mock": true,
  "boxUrl": "https://mock-box.local",
  "boxUuid": "mock-box-001",
  "timestamp": 1745317200,
  "phone": "13800000000",
  "signature": "4d4ad6e0..."
}
```

#### 说明

- 用于前端先把链路跑通
- 不依赖微信真实 `code`
- 不查数据库

## 4. 签名规则

当前实现的签名逻辑如下：

- 拼接字符串：`timestamp + phone + secret`
- 签名算法：`HMAC-SHA256`
- HMAC key：`secret`
- 输出格式：`hex`

伪代码：

```ts
const message = `${timestamp}${phone}${secret}`;
const signature = hmacSHA256(message, secret);
```

> 备注：前端只需要拿 `signature`，不用关心内部拼接过程。

## 5. 前端调用示例

```ts
import axios from 'axios';

const api = axios.create({
  baseURL: 'https://yihui.yihengshuzhi.com',
});

export function getPhoneAuth(payload: {
  code: string;
  encryptedData: string;
  iv: string;
}) {
  return api.post('/api/app/wx/phone', payload);
}

export function getPhoneAuthMock(payload?: {
  phone?: string;
  boxUrl?: string;
  boxUuid?: string;
}) {
  return api.post('/api/app/wx/phone/mock', payload || {});
}
```

## 6. 本地测试命令

### 6.1 真实接口

```bash
curl -X POST 'https://yihui.yihengshuzhi.com/api/app/wx/phone' \
  -H 'Content-Type: application/json' \
  -d '{"code":"xxx","encryptedData":"xxx","iv":"xxx"}'
```

### 6.2 Mock 接口

```bash
curl -X POST 'https://yihui.yihengshuzhi.com/api/app/wx/phone/mock' \
  -H 'Content-Type: application/json' \
  -d '{"phone":"13800138000"}'
```
