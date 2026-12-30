# Meeting Assistant - 后端

Flask + SQLAlchemy + JWT 会议助手后端 API。

## 技术栈

- Python 3.8+
- Flask
- Flask-SQLAlchemy
- Flask-JWT-Extended
- Flask-CORS
- SQLite

## 环境准备

默认使用 SQLite（数据库文件默认位于 `server/meeting_assistant.db`）。

可通过环境变量 `SQLITE_DB_PATH` 指定数据库文件路径（支持绝对路径或相对 `server/` 的路径）。

微信小程序 + 盒子签名登录（见 `docs/WECHAT_BOX_AUTH_API.md`）相关配置：

- `BOX_UUID`：本盒子唯一标识，兼做 HMAC-SHA256 签名密钥（与第三方授权服务对齐）
- `MINIAPP_SIGN_EXPIRES_SEC`：签名有效期，默认 `21600`（6 小时）
- `MINIAPP_SIGN_ALLOW_SKEW_SEC`：允许的客户端时钟漂移，默认 `60` 秒

## 安装与运行

```bash
# 1. 创建虚拟环境（必须）
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. 安装依赖（必须在 venv 激活状态下执行）
pip install -r requirements.txt

# 依赖说明：pypinyin（拼音热词对齐纠错）与 jieba（词典词保护）已包含在 requirements.txt 中。
# 3. 启动服务（默认 http://localhost:5000）
python run.py
# 或使用脚本（自动使用 venv 的 Python）
./start.sh
```

**若报错 `ModuleNotFoundError: No module named 'flask'`**：说明未激活 venv，请先执行 `source venv/bin/activate`。

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/health | 健康检查 |
| POST | /api/auth/register | 用户注册 |
| POST | /api/auth/login | 用户登录（PC） |
| POST | /api/auth/miniapp-box-login | 微信小程序 + 盒子签名登录（移动端） |
| GET | /api/auth/me | 获取当前用户（需 JWT） |
| GET | /api/meetings | 会议列表 |
| POST | /api/meetings | 创建会议 |
| GET | /api/meetings/:id | 会议详情 |
| PUT | /api/meetings/:id | 更新会议 |
| DELETE | /api/meetings/:id | 删除会议 |

## 项目结构

```
server/
├── app.py          # 应用入口
├── config.py       # 配置
├── extensions.py   # Flask 扩展
├── run.py          # 启动脚本
├── models/         # 数据模型
├── routes/         # 路由/API
└── requirements.txt
```
