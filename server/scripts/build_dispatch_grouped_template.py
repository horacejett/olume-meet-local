"""把「调度会议纪要」示例模板转换为 docxtpl 循环模板（按部门/发言人分组）。

用法：
    python server/scripts/build_dispatch_grouped_template.py \
        --src 1784108263082_202679.docx \
        --out 调度会议纪要模板-分组版.docx

生成的模板配合后端分组导出链路使用：
- 会议内容按 ``sections`` 循环，每位发言人一张表，表内发言要点按 ``points`` 行循环；
- 各参会领导安排事项按 ``arrangements`` 行循环；
- 标量占位符 会议主题/会议日期/会议记录/参会人/会议内容 用 ``{{ }}`` 渲染。

仅依赖标准库，不需要 python-docx / docxtpl。
"""
from __future__ import annotations

import argparse
import re
import zipfile

# 循环包裹段落（docxtpl 的 {%p%} 会把整个段落移除，只保留 jinja 语句）。
FOR_PARA = '<w:p><w:r><w:t xml:space="preserve">{%p for s in sections %}</w:t></w:r></w:p>'
ENDFOR_PARA = '<w:p><w:r><w:t xml:space="preserve">{%p endfor %}</w:t></w:r></w:p>'


def _loop_row(tag: str) -> str:
    """docxtpl 的 {%tr%} 会把整行替换成 jinja 语句，所以 for/endfor 必须各占一整行。"""
    return (
        '<w:tr><w:tc><w:tcPr><w:tcW w:w="9406" w:type="dxa"/><w:gridSpan w:val="2"/>'
        '</w:tcPr><w:p><w:r><w:t xml:space="preserve">' + tag + "</w:t></w:r></w:p></w:tc></w:tr>"
    )


SEC_FOR_ROW = _loop_row("{%tr for p in s.points %}")
SEC_ENDFOR_ROW = _loop_row("{%tr endfor %}")
ARR_FOR_ROW = _loop_row("{%tr for a in arrangements %}")
ARR_ENDFOR_ROW = _loop_row("{%tr endfor %}")

# 补全信息表中「会议记录」标签与取值单元格的 run。
RECORDER_LABEL_RUN = (
    '<w:r><w:rPr><w:rFonts w:ascii="仿宋_GB2312" w:hAnsi="仿宋_GB2312" '
    'w:eastAsia="仿宋_GB2312" w:cs="仿宋_GB2312"/><w:b/><w:bCs/><w:sz w:val="28"/>'
    '<w:szCs w:val="28"/></w:rPr><w:t>会议记录</w:t></w:r>'
)
RECORDER_VALUE_RUN = (
    '<w:r><w:rPr><w:rFonts w:ascii="仿宋_GB2312" w:hAnsi="仿宋_GB2312" '
    'w:eastAsia="仿宋_GB2312" w:cs="仿宋_GB2312"/><w:sz w:val="28"/>'
    '<w:szCs w:val="28"/></w:rPr><w:t>{{会议记录}}</w:t></w:r>'
)

SCALAR_PLACEHOLDERS = ("会议主题", "会议日期", "参会人", "会议内容")


def _remove_block(xml: str, open_tag: str, close_tag: str, needle: str) -> str:
    pattern = re.compile(re.escape(open_tag) + r".*?" + re.escape(close_tag), re.S)
    for match in pattern.finditer(xml):
        if needle in match.group(0):
            return xml[: match.start()] + xml[match.end() :]
    raise ValueError(f"未找到包含 {needle!r} 的 {open_tag} 块")


def _transform_block(xml: str, open_tag: str, close_tag: str, needle: str, fn) -> str:
    pattern = re.compile(re.escape(open_tag) + r".*?" + re.escape(close_tag), re.S)
    for match in pattern.finditer(xml):
        if needle in match.group(0):
            new_block = fn(match.group(0))
            return xml[: match.start()] + new_block + xml[match.end() :]
    raise ValueError(f"未找到包含 {needle!r} 的 {open_tag} 块")


def _inject_run(xml: str, para_id: str, run_xml: str) -> str:
    pattern = re.compile(r'(<w:p w14:paraId="' + para_id + r'">.*?)(</w:p>)', re.S)
    new_xml, count = pattern.subn(lambda m: m.group(1) + run_xml + m.group(2), xml, count=1)
    if not count:
        raise ValueError(f"未找到 paraId={para_id} 的段落")
    return new_xml


def _replace_t_text(xml: str, old: str, new: str) -> str:
    token_old = f"<w:t>{old}</w:t>"
    token_new = f'<w:t xml:space="preserve">{new}</w:t>'
    if token_old in xml:
        return xml.replace(token_old, token_new, 1)
    # 兼容带 xml:space 的写法
    token_old2 = f'<w:t xml:space="preserve">{old}</w:t>'
    if token_old2 in xml:
        return xml.replace(token_old2, token_new, 1)
    raise ValueError(f"未找到文本节点 {old!r}")


def build(src_path: str, out_path: str) -> None:
    with zipfile.ZipFile(src_path, "r") as src:
        infos = src.infolist()
        contents = {info.filename: src.read(info.filename) for info in infos}

    xml = contents["word/document.xml"].decode("utf-8")

    # 1. 删除第二个示例分块表（后续 sections 循环会自动生成任意数量分块）。
    xml = _remove_block(xml, "<w:tbl>", "</w:tbl>", "二、{所在部门2}")
    # 删除第二个分块表后多余的间隔段落，避免与循环内间隔叠加。
    xml = xml.replace(
        '<w:p w14:paraId="047F368A"><w:pPr><w:spacing w:after="40"/></w:pPr></w:p>',
        "",
        1,
    )

    # 2. 信息表补全「会议记录」标签与取值。
    xml = _inject_run(xml, "2E18C79C", RECORDER_LABEL_RUN)
    xml = _inject_run(xml, "710FD4A7", RECORDER_VALUE_RUN)

    # 3. 改造第一个分块表为 sections 循环模板。
    def _transform_section(block: str) -> str:
        block = _replace_t_text(
            block,
            "一、{所在部门1}（{参会人1}）",
            "{{s.ordinal}}、{{s.department}}{% if s.speaker %}（{{s.speaker}}）{% endif %}",
        )
        # 删除示例第二行（编号 2）。
        block = _remove_block(block, "<w:tr>", "</w:tr>", "{参会人说话内容总结2}")
        # 数据行：编号单元格输出序号，内容单元格输出发言要点。
        block = _replace_t_text(block, "1", "{{loop.index}}")
        block = _replace_t_text(block, "{参会人说话内容总结1}", "{{p}}")
        # 用独立的 for/endfor 行包裹数据行（{%tr%} 会整行替换为 jinja 语句）。
        block = _transform_block(
            block, "<w:tr>", "</w:tr>", "{{p}}", lambda row: SEC_FOR_ROW + row + SEC_ENDFOR_ROW
        )
        return block

    xml = _transform_block(xml, "<w:tbl>", "</w:tbl>", "{所在部门1}", _transform_section)

    # 4. 用 {%p for%} / {%p endfor%} 包裹整张分块表（含其后的间隔段落）。
    def _wrap_section(block: str) -> str:
        return FOR_PARA + block

    xml = _transform_block(xml, "<w:tbl>", "</w:tbl>", "{{s.ordinal}}", _wrap_section)
    xml = xml.replace(
        '<w:p w14:paraId="06B0F302"><w:pPr><w:spacing w:after="40"/></w:pPr></w:p>',
        '<w:p w14:paraId="06B0F302"><w:pPr><w:spacing w:after="40"/></w:pPr></w:p>' + ENDFOR_PARA,
        1,
    )

    # 5. 改造安排事项表为 arrangements 循环模板。
    def _transform_arrangements(block: str) -> str:
        block = _replace_t_text(
            block, "三、各参会领导安排事项", "{{arrangements_ordinal}}、各参会领导安排事项"
        )
        # 删除示例第三行（李总（安全））与第二行（{参会人2}）。
        block = _remove_block(block, "<w:tr>", "</w:tr>", "李总（安全）")
        block = _remove_block(block, "<w:tr>", "</w:tr>", "{参会人2}（{所在部门2}）")
        # 数据行：领导称谓 + 分管条线，内容单元格输出安排事项。
        block = _replace_t_text(
            block,
            "{参会人1}（{所在部门1}）",
            "{{a.speaker}}{% if a.department %}（{{a.department}}）{% endif %}",
        )
        block = _replace_t_text(block, "{安排事项}", "{{a.items_text}}")
        # 用独立的 for/endfor 行包裹数据行。
        block = _transform_block(
            block,
            "<w:tr>",
            "</w:tr>",
            "{{a.items_text}}",
            lambda row: ARR_FOR_ROW + row + ARR_ENDFOR_ROW,
        )
        return block

    xml = _transform_block(
        xml, "<w:tbl>", "</w:tbl>", "各参会领导安排事项", _transform_arrangements
    )

    # 6. 标量占位符 {x} -> {{x}}（含落款日期）。
    for key in SCALAR_PLACEHOLDERS:
        xml = xml.replace("{" + key + "}", "{{" + key + "}}")

    # 7. 去掉 w14:paraId，避免行循环复制后出现重复 paraId 触发 Word 修复提示。
    xml = re.sub(r'\s+w14:paraId="[0-9A-Fa-f]+"', "", xml)

    contents["word/document.xml"] = xml.encode("utf-8")

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in infos:
            dst.writestr(info, contents[info.filename])

    print(f"已生成分组循环模板: {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="构建调度会议纪要分组循环模板")
    parser.add_argument("--src", default="1784108263082_202679.docx", help="源示例模板 docx")
    parser.add_argument("--out", default="调度会议纪要模板-分组版.docx", help="输出模板 docx")
    args = parser.parse_args()
    build(args.src, args.out)


if __name__ == "__main__":
    main()
