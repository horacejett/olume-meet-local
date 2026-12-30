"""Customer branding endpoints (public read for login page, auth write)."""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import jwt_required

from services import brand_settings

brand_bp = Blueprint("brand", __name__)


def _upload_root():
    return current_app.config["UPLOAD_DIR"]


@brand_bp.route("/brand", methods=["GET"])
def get_brand():
    return jsonify(brand_settings.get_brand(_upload_root()))


@brand_bp.route("/brand", methods=["PUT"])
@jwt_required()
def update_brand():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "customerName" not in data:
        return jsonify(error="请提供 customerName 字段"), 400
    try:
        return jsonify(brand_settings.update_customer_name(data.get("customerName"), _upload_root()))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@brand_bp.route("/logo", methods=["POST"])
@jwt_required()
def upload_logo():
    file = request.files.get("logo") or request.files.get("file")
    if file is None:
        return jsonify(error="请选择 logo 文件（字段名 logo）"), 400
    try:
        data = file.read(brand_settings._MAX_LOGO_BYTES + 1)
        return jsonify(brand_settings.save_logo(data, file.filename or "", _upload_root()))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@brand_bp.route("/logo", methods=["GET"])
def serve_logo():
    path, mime = brand_settings.logo_file(_upload_root())
    if path is None:
        return jsonify(error="未上传 Logo"), 404
    response = send_file(path, mimetype=mime, conditional=True, etag=True, max_age=0)
    response.headers["Cache-Control"] = "no-cache"
    return response
