"""上传文件到腾讯云 COS。"""
import os
from qcloud_cos import CosConfig, CosS3Client
from qcloud_cos.cos_exception import CosClientError, CosServiceError


def _get_cos_client():
    """获取 COS 客户端。"""
    bucket = os.getenv("COS_BUCKET")
    region = os.getenv("COS_REGION")
    secret_id = os.getenv("COS_SECRET_ID")
    secret_key = os.getenv("COS_SECRET_KEY")
    cdn_base_url = os.getenv("COS_CDN_BASE_URL")
    
    if not bucket:
        raise ValueError("COS_BUCKET is required")
    if not region:
        raise ValueError("COS_REGION is required")
    if not secret_id:
        raise ValueError("COS_SECRET_ID is required")
    if not secret_key:
        raise ValueError("COS_SECRET_KEY is required")
    if not cdn_base_url:
        raise ValueError("COS_CDN_BASE_URL is required")
    
    # 可选配置
    token = os.getenv("COS_TOKEN")  # 临时密钥时使用
    scheme = os.getenv("COS_SCHEME", "https")  # 默认使用 https

    # 显式设置连接/读取超时与重试上限，避免 COS 不可达时 put_object 无限期挂起，
    # 进而把上传接口（含小程序 uni.uploadFile）整体拖死。超时后会抛 CosClientError，
    # 由调用方 except 捕获并回退到本地存储。
    def _int_env(key: str, default: int) -> int:
        try:
            return int(os.getenv(key) or default)
        except (TypeError, ValueError):
            return default

    config = CosConfig(
        Region=region,
        SecretId=secret_id,
        SecretKey=secret_key,
        Token=token,
        Scheme=scheme,
        Timeout=_int_env("COS_TIMEOUT_SEC", 15),
        Retry=_int_env("COS_RETRY", 1),
    )
    
    client = CosS3Client(config)
    return client, bucket, cdn_base_url


def upload_bytes(body_bytes: bytes, object_key: str) -> str:
    """直接上传字节数据到 COS。"""
    if not body_bytes:
        raise ValueError("body_bytes is required")
    if not object_key:
        raise ValueError("object_key is required")
    
    # 强制转为普通 bytes，确保类型一致
    raw = bytes(body_bytes)
    client, bucket, cdn_base_url = _get_cos_client()
    
    try:
        response = client.put_object(
            Bucket=bucket,
            Key=object_key,
            Body=raw
        )
        # 打印请求ID用于调试
        request_id = response.get('x-cos-request-id', 'unknown')
        print(f"COS upload request_id: {request_id}, object_key: {object_key}")
    except (CosClientError, CosServiceError) as e:
        # 统一处理客户端和服务端错误
        error_info = str(e)
        raise ValueError(f"COS upload error: {error_info}")
    
    # 返回CDN URL
    return f"{cdn_base_url.rstrip('/')}/{object_key.lstrip('/')}"
