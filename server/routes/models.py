"""确保 ASR 与总结模型可用的 API"""
from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required

from services.model_controller import _ensure_realtime, _ensure_offline, _ensure_summary, get_status

models_bp = Blueprint("models", __name__)


@models_bp.route("/realtime/ensure", methods=["POST"])
@jwt_required()
def ensure_realtime():
    """确保实时模式依赖可用：FunASR (streaming + 说话人分离)。"""
    try:
        result = _ensure_realtime()
        if result["status"] == "disabled":
            return jsonify({"success": False, **result}), 403
        ok = result.get("status") in ("ok", "already_running")
        return jsonify({"success": ok, **result}), 200 if ok else 503
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@models_bp.route("/offline/ensure", methods=["POST"])
@jwt_required()
def ensure_offline():
    """确保离线模式依赖可用：FunASR"""
    try:
        result = _ensure_offline()
        ok = result.get("status") in ("ok", "already_running")
        return jsonify({"success": ok, **result}), 200 if ok else 503
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@models_bp.route("/summary/ensure", methods=["POST"])
@jwt_required()
def ensure_summary():
    """确保总结模式依赖可用：summary_server(transformers)"""
    try:
        result = _ensure_summary()
        ok = result.get("status") in ("ok", "already_running")
        return jsonify({"success": ok, **result}), 200 if ok else 503
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@models_bp.route("/status", methods=["GET"])
@jwt_required()
def status():
    """获取当前 ASR 模型运行状态"""
    try:
        return jsonify(get_status()), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
