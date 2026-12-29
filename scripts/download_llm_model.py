#!/usr/bin/env python3
"""预下载会议总结 LLM（Qwen3.5-4B）到本地，避免首次启动时下载超时。

用法:
  python scripts/download_llm_model.py
  # 或指定模型: SUMMARY_MODEL=Qwen/Qwen3.5-4B python scripts/download_llm_model.py

国内网络可设置镜像加速:
  export HF_ENDPOINT=https://hf-mirror.com
  python scripts/download_llm_model.py
"""
import json
import os
from pathlib import Path
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def verify_weights(folder: Path) -> None:
    """Reject empty and incomplete snapshots, including missing shards."""
    for name in ("model.safetensors", "pytorch_model.bin"):
        index = folder / (name + ".index.json")
        if index.is_file():
            files = set(json.loads(index.read_text(encoding="utf-8"))["weight_map"].values())
        elif (folder / name).is_file():
            files = {name}
        else:
            continue
        if files and all(Path(f).name == f and (folder / f).is_file() and (folder / f).stat().st_size
                         for f in files):
            return
        break
    raise RuntimeError("纪要模型权重不完整，请检查磁盘空间并重新安装")


def prepare_summary(*, cache_only: bool) -> None:
    from huggingface_hub import snapshot_download
    from transformers import AutoConfig, AutoTokenizer
    sys.path.insert(0, os.path.join(ROOT, "server"))
    from model_services.summary_server import _summary_model_id

    model_id = _summary_model_id()
    # Use the same default hub cache as from_pretrained. HF_HOME is its
    # parent, not a cache_dir override. Do not silently switch repositories.
    if Path(model_id).is_dir():
        folder = Path(model_id)
    else:
        folder = Path(snapshot_download(repo_id=model_id, local_files_only=cache_only))
    verify_weights(folder)
    AutoConfig.from_pretrained(model_id, local_files_only=True)
    AutoTokenizer.from_pretrained(model_id, local_files_only=True)
    print("会议总结模型的配置、分词器和权重文件检查通过")


def main() -> int:
    if "--meeting" in sys.argv:
        try:
            prepare_summary(cache_only="--cache-only" in sys.argv)
            return 0
        except Exception as exc:
            print(f"纪要模型准备失败（{type(exc).__name__}）。请检查 SUMMARY_MODEL、缓存路径、下载源和剩余磁盘。", file=sys.stderr)
            return 1
    model_id = os.environ.get("SUMMARY_MODEL", "Qwen/Qwen3.5-4B")
    if "/" not in model_id:
        model_id = f"Qwen/{model_id}"

    print(f"预下载会议总结 LLM: {model_id}")
    print("  (约 6GB，首次较慢，下载到 ~/.cache/huggingface/hub)")
    print("")

    # 优先使用 Hugging Face（vLLM 默认从此加载）
    try:
        from huggingface_hub import snapshot_download

        path = snapshot_download(repo_id=model_id)
        print(f"下载完成: {path}")
        return 0
    except ImportError:
        print("未安装 huggingface_hub，尝试通过 ModelScope 下载...")
    except Exception as e:
        print(f"Hugging Face 下载失败: {e}")
        print("尝试 ModelScope（国内网络推荐）...")

    # 备选：ModelScope（国内通常更快）
    try:
        from modelscope.hub.snapshot_download import snapshot_download as ms_snapshot

        cache_dir = os.environ.get("MODELSCOPE_CACHE", os.path.expanduser("~/.cache/modelscope"))
        path = ms_snapshot(model_id, cache_dir=cache_dir)
        print(f"ModelScope 下载完成: {path}")
        print("")
        print("提示: summary_server 默认从 Hugging Face 缓存加载。若需使用 ModelScope 缓存，")
        print("可将模型目录作为 SUMMARY_MODEL 指向本地路径。")
        print(f"  例如: export SUMMARY_MODEL={path}")
        return 0
    except ImportError:
        print("未安装 modelscope。请执行: pip install modelscope")
        return 1
    except Exception as e:
        print(f"ModelScope 下载失败: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
