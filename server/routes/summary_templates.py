"""会议总结模板管理路由"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from io import BytesIO

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required
from werkzeug.utils import secure_filename

from extensions import db
from models.meeting import Meeting
from models.summary_template import SummaryTemplate
from services.model_controller import _ensure_summary
from services.summary_template_renderer import (
    PLACEHOLDER_KEYS,
    extract_docx_preview_text,
    normalize_placeholder_schema,
    rewrite_docx_with_placeholders,
    rule_based_template_mappings,
    supported_placeholder_options,
)

summary_templates_bp = Blueprint('summary_templates', __name__)

ALLOWED_TEMPLATE_EXT = {'docx'}


def _normalize_template_pk(template_id) -> int:
    value = str(template_id).strip()
    if value.startswith('st_'):
        value = value[3:]
    return int(value)


def _query_user_template(template_id, _user_id: int) -> SummaryTemplate:
    pk = _normalize_template_pk(template_id)
    # 模板池已改为全局共享，管理操作也按模板 ID 定位，不再限定创建者。
    return SummaryTemplate.query.filter_by(id=pk).first_or_404()


def _template_upload_dir(user_id: int) -> str:
    upload_root = current_app.config.get('UPLOAD_DIR')
    path = os.path.join(upload_root, 'summary_templates', str(user_id))
    os.makedirs(path, exist_ok=True)
    return path


def _template_url_path(user_id: int, stored_name: str) -> str:
    return f'/uploads/summary_templates/{user_id}/{stored_name}'


def _local_upload_path(template: SummaryTemplate) -> str | None:
    path = (template.template_file_path or '').strip()
    if not path.startswith('/uploads/'):
        return None
    upload_root = current_app.config.get('UPLOAD_DIR')
    rel = path[len('/uploads/'):].lstrip('/')
    full_path = os.path.join(upload_root, rel)
    return full_path if os.path.isfile(full_path) else None


def _store_template_file(file, user_id: int) -> tuple[str, str]:
    if not file or not file.filename:
        raise ValueError('模板文件不能为空')

    file_name = secure_filename(file.filename)
    ext = file_name.rsplit('.', 1)[-1].lower() if '.' in file_name else ''
    if ext not in ALLOWED_TEMPLATE_EXT:
        raise ValueError('当前仅支持 .docx 模板文件')

    ts = int(time.time() * 1000)
    stored_name = f'{ts}_{file_name}'
    full_path = os.path.join(_template_upload_dir(user_id), stored_name)
    file.save(full_path)
    if not os.path.getsize(full_path):
        try:
            os.remove(full_path)
        except OSError:
            pass
        raise ValueError('模板文件不能为空')
    return file_name, _template_url_path(user_id, stored_name)


def _bool_form(name: str, default: bool = False) -> bool:
    raw = request.form.get(name)
    if raw is None:
        value = (request.get_json(silent=True) or {}).get(name)
    else:
        value = raw
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {'1', 'true', 'yes', 'on'}


def _unset_other_defaults(_user_id: int, keep_id: int | None = None) -> None:
    # 模板池全局共享，因此默认模板也应全局唯一。
    query = SummaryTemplate.query.filter_by(is_default=True)
    if keep_id is not None:
        query = query.filter(SummaryTemplate.id != keep_id)
    for item in query.all():
        item.is_default = False


def _summary_service_url(path: str) -> str:
    endpoint = (os.getenv('SUMMARY_HTTP_ENDPOINT') or 'http://127.0.0.1:8001/summary').strip()
    base = endpoint.rsplit('/', 1)[0] if '/' in endpoint.rstrip('/') else endpoint.rstrip('/')
    return f"{base}/{path.lstrip('/')}"


def _post_summary_json(path: str, payload: dict, timeout: int = 90) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        _summary_service_url(path),
        data=body,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='ignore')
        if exc.code == 404:
            raise RuntimeError('模型服务暂不支持模板识别接口，请重启模型网关和总结服务后重试') from exc
        raise RuntimeError(detail or str(exc)) from exc


def _analyze_docx_template(full_path: str, template_name: str = '', prompt: str = '') -> dict:
    content = extract_docx_preview_text(full_path, max_chars=12000)
    rule_mappings = rule_based_template_mappings(content)
    warnings: list[str] = []
    provider = 'rules'
    mappings = rule_mappings
    prompt_suggestion = ''

    ensure_result = _ensure_summary()
    if ensure_result.get('status') in ('ok', 'already_running'):
        try:
            result = _post_summary_json('/template_analyze', {
                'templateName': template_name,
                'templateText': content,
                'knownPlaceholders': list(PLACEHOLDER_KEYS),
                'prompt': prompt,
            })
            provider = result.get('provider') or 'transformers'
            model_mappings = result.get('mappings') or result.get('placeholders') or []
            mappings = list(model_mappings) + rule_mappings
            warnings.extend(result.get('warnings') or [])
            prompt_suggestion = result.get('promptSuggestion') or ''
        except Exception as exc:
            warnings.append(f'模型识别失败，已使用规则识别兜底：{exc}')
    else:
        warnings.append(ensure_result.get('error') or '总结模型服务不可用，已使用规则识别兜底')

    schema = normalize_placeholder_schema(mappings, warnings=warnings, provider=provider)
    return {
        'contentPreview': content,
        'placeholderSchema': json.dumps(schema, ensure_ascii=False),
        'placeholders': schema['placeholders'],
        'mappings': schema['mappings'],
        'warnings': schema['warnings'],
        'provider': schema['provider'],
        'promptSuggestion': prompt_suggestion,
    }


@summary_templates_bp.route('', methods=['GET'])
@jwt_required()
def list_templates():
    # 模板不区分用户：所有登录用户（含 PC 端与小程序端）共享同一份模板池，
    # 这样 PC 端创建的模板可在小程序选择会议总结模板时被选中。
    enabled_only = str(request.args.get('enabledOnly') or '').strip().lower() in {'1', 'true', 'yes'}
    query = SummaryTemplate.query
    if enabled_only:
        query = query.filter(SummaryTemplate.status == 'ENABLED')
    rows = query.order_by(SummaryTemplate.is_default.desc(), SummaryTemplate.updated_at.desc()).all()
    return jsonify({'items': [item.to_dict() for item in rows]})


@summary_templates_bp.route('', methods=['POST'])
@jwt_required()
def create_template():
    user_id = int(get_jwt_identity())
    data = request.form if request.form else (request.get_json(silent=True) or {})
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': '模板名称不能为空'}), 400

    file_name = None
    file_path = None
    if 'file' in request.files and request.files['file'].filename:
        try:
            file_name, file_path = _store_template_file(request.files['file'], user_id)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    is_default = _bool_form('isDefault')
    if is_default:
        _unset_other_defaults(user_id)

    template = SummaryTemplate(
        user_id=user_id,
        name=name,
        description=(data.get('description') or '').strip(),
        prompt=(data.get('prompt') or '').strip(),
        template_file_name=file_name,
        template_file_path=file_path,
        status='ENABLED' if _bool_form('enabled', True) else 'DISABLED',
        is_default=is_default,
        placeholder_schema=(data.get('placeholderSchema') or '').strip() or None,
    )
    db.session.add(template)
    db.session.commit()
    return jsonify(template.to_dict()), 201


@summary_templates_bp.route('/analyze-preview', methods=['POST'])
@jwt_required()
def analyze_template_preview():
    """分析新上传但尚未保存的 Word 模板。"""
    user_id = int(get_jwt_identity())
    del user_id
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'error': '模板文件不能为空'}), 400
    file_name = secure_filename(file.filename)
    ext = file_name.rsplit('.', 1)[-1].lower() if '.' in file_name else ''
    if ext not in ALLOWED_TEMPLATE_EXT:
        return jsonify({'error': '当前仅支持 .docx 模板文件'}), 400

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.docx')
    tmp.close()
    try:
        file.save(tmp.name)
        result = _analyze_docx_template(
            tmp.name,
            template_name=(request.form.get('name') or '').strip(),
            prompt=(request.form.get('prompt') or '').strip(),
        )
        return jsonify({
            'fileName': file_name,
            **result,
        })
    except Exception as exc:
        return jsonify({'error': f'模板识别失败：{exc}'}), 400
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass


def _send_rewritten_preview(source_path: str, mappings: list, file_name: str):
    schema = normalize_placeholder_schema(mappings, provider='preview')
    active_mappings = [item for item in schema['mappings'] if item.get('enabled') is not False]
    if not active_mappings:
        with open(source_path, 'rb') as f:
            output = BytesIO(f.read())
        output.seek(0)
        return send_file(
            output,
            download_name=file_name,
            mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        )

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.docx')
    tmp.close()
    try:
        replaced_count = rewrite_docx_with_placeholders(source_path, tmp.name, active_mappings)
        output_path = tmp.name if replaced_count > 0 else source_path
        with open(output_path, 'rb') as f:
            output = BytesIO(f.read())
        output.seek(0)
        return send_file(
            output,
            download_name=file_name,
            mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        )
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass


@summary_templates_bp.route('/preview-placeholders', methods=['POST'])
@jwt_required()
def preview_template_placeholders_from_file():
    """预览新上传文件应用当前映射后的临时 Word，不落库。"""
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'error': '模板文件不能为空'}), 400
    file_name = secure_filename(file.filename)
    ext = file_name.rsplit('.', 1)[-1].lower() if '.' in file_name else ''
    if ext not in ALLOWED_TEMPLATE_EXT:
        return jsonify({'error': '当前仅支持 .docx 模板文件'}), 400
    try:
        mappings = json.loads(request.form.get('mappings') or '[]')
    except json.JSONDecodeError:
        return jsonify({'error': 'mappings 必须是 JSON 数组'}), 400
    if not isinstance(mappings, list):
        return jsonify({'error': 'mappings 必须是数组'}), 400

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.docx')
    tmp.close()
    try:
        file.save(tmp.name)
        return _send_rewritten_preview(tmp.name, mappings, file_name)
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass


@summary_templates_bp.route('/<template_id>', methods=['PUT'])
@jwt_required()
def update_template(template_id):
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    data = request.form if request.form else (request.get_json(silent=True) or {})

    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': '模板名称不能为空'}), 400

    if 'file' in request.files and request.files['file'].filename:
        try:
            file_name, file_path = _store_template_file(request.files['file'], user_id)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        old_path = _local_upload_path(template)
        template.template_file_name = file_name
        template.template_file_path = file_path
        if old_path and os.path.isfile(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    template.name = name
    template.description = (data.get('description') or '').strip()
    template.prompt = (data.get('prompt') or '').strip()
    template.status = 'ENABLED' if _bool_form('enabled', template.status == 'ENABLED') else 'DISABLED'
    template.placeholder_schema = (data.get('placeholderSchema') or '').strip() or None
    is_default = _bool_form('isDefault', template.is_default)
    if is_default:
        _unset_other_defaults(user_id, keep_id=template.id)
    template.is_default = is_default

    db.session.commit()
    return jsonify(template.to_dict())


@summary_templates_bp.route('/<template_id>/analyze-placeholders', methods=['POST'])
@jwt_required()
def analyze_template_placeholders(template_id):
    """分析已保存模板的可替换占位符。"""
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    full_path = _local_upload_path(template)
    if not full_path:
        return jsonify({'error': '模板文件不存在'}), 404

    data = request.get_json(silent=True) or {}
    try:
        result = _analyze_docx_template(full_path, template_name=template.name, prompt=template.prompt or '')
    except Exception as exc:
        return jsonify({'error': f'模板识别失败：{exc}'}), 400

    if bool(data.get('persist')):
        template.placeholder_schema = result['placeholderSchema']
        db.session.commit()

    return jsonify({
        'templateId': template.to_dict()['id'],
        'fileName': template.template_file_name,
        **result,
    })


@summary_templates_bp.route('/<template_id>/apply-placeholders', methods=['POST'])
@jwt_required()
def apply_template_placeholders(template_id):
    """按用户确认后的映射生成模板化 Word 文件。"""
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    source_path = _local_upload_path(template)
    if not source_path:
        return jsonify({'error': '模板文件不存在'}), 404

    data = request.get_json(silent=True) or {}
    mappings = data.get('mappings') or []
    if not isinstance(mappings, list):
        return jsonify({'error': 'mappings 必须是数组'}), 400

    schema = normalize_placeholder_schema(mappings, warnings=data.get('warnings') or [], provider='user_confirmed')
    ts = int(time.time() * 1000)
    base_name = secure_filename(template.template_file_name or f'template_{template.id}.docx')
    stored_name = f'{ts}_smart_{base_name}'
    target_path = os.path.join(_template_upload_dir(user_id), stored_name)
    try:
        replaced_count = rewrite_docx_with_placeholders(source_path, target_path, schema['mappings'])
    except Exception as exc:
        return jsonify({'error': f'模板化 Word 生成失败：{exc}'}), 400

    old_path = source_path
    template.template_file_name = base_name
    template.template_file_path = _template_url_path(user_id, stored_name)
    template.placeholder_schema = json.dumps(schema, ensure_ascii=False)
    db.session.commit()
    if old_path and os.path.isfile(old_path) and old_path != target_path:
        try:
            os.remove(old_path)
        except OSError:
            pass
    return jsonify({
        'template': template.to_dict(),
        'replacedCount': replaced_count,
        'placeholderSchema': template.placeholder_schema,
    })


@summary_templates_bp.route('/<template_id>/preview-placeholders', methods=['POST'])
@jwt_required()
def preview_template_placeholders(template_id):
    """预览已保存模板应用当前映射后的临时 Word，不落库。"""
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    source_path = _local_upload_path(template)
    if not source_path:
        return jsonify({'error': '模板文件不存在'}), 404
    data = request.get_json(silent=True) or {}
    mappings = data.get('mappings') or []
    if not isinstance(mappings, list):
        return jsonify({'error': 'mappings 必须是数组'}), 400
    return _send_rewritten_preview(source_path, mappings, template.template_file_name or os.path.basename(source_path))


@summary_templates_bp.route('/<template_id>/status', methods=['PATCH'])
@jwt_required()
def update_template_status(template_id):
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    data = request.get_json(silent=True) or {}
    if 'enabled' in data:
        template.status = 'ENABLED' if bool(data.get('enabled')) else 'DISABLED'
    if 'isDefault' in data:
        is_default = bool(data.get('isDefault'))
        if is_default:
            _unset_other_defaults(user_id, keep_id=template.id)
        template.is_default = is_default
    db.session.commit()
    return jsonify(template.to_dict())


@summary_templates_bp.route('/<template_id>/copy', methods=['POST'])
@jwt_required()
def copy_template(template_id):
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)

    file_name = template.template_file_name
    file_path = template.template_file_path
    source_path = _local_upload_path(template)
    if source_path:
        ts = int(time.time() * 1000)
        copied_name = f'{ts}_copy_{os.path.basename(source_path)}'
        target_path = os.path.join(_template_upload_dir(user_id), copied_name)
        shutil.copyfile(source_path, target_path)
        file_path = _template_url_path(user_id, copied_name)

    copied = SummaryTemplate(
        user_id=user_id,
        name=f'{template.name} 副本',
        description=template.description,
        prompt=template.prompt,
        template_file_name=file_name,
        template_file_path=file_path,
        status=template.status,
        is_default=False,
        placeholder_schema=template.placeholder_schema,
    )
    db.session.add(copied)
    db.session.commit()
    return jsonify(copied.to_dict()), 201


@summary_templates_bp.route('/<template_id>/file', methods=['GET'])
@jwt_required()
def download_template_file(template_id):
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    full_path = _local_upload_path(template)
    if not full_path:
        return jsonify({'error': '模板文件不存在'}), 404
    return send_file(full_path, as_attachment=True, download_name=template.template_file_name or os.path.basename(full_path))


@summary_templates_bp.route('/<template_id>', methods=['DELETE'])
@jwt_required()
def delete_template(template_id):
    user_id = int(get_jwt_identity())
    template = _query_user_template(template_id, user_id)
    # 模板为全局共享，删除时需清理所有用户引用该模板的会议，避免跨用户外键悬空
    Meeting.query.filter_by(summary_template_id=template.id).update({'summary_template_id': None})
    local_path = _local_upload_path(template)
    db.session.delete(template)
    db.session.commit()
    if local_path and os.path.isfile(local_path):
        try:
            os.remove(local_path)
        except OSError:
            pass
    return jsonify({'message': '删除成功'})
