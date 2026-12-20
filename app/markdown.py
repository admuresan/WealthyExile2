# Read ARCHITECTURE.md before making changes.
"""Render a small Markdown subset used by the in-app README viewer."""
import html
import re


_LINK = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
_CODE = re.compile(r'`([^`]+)`')
_BOLD = re.compile(r'\*\*([^*]+)\*\*')


def render_markdown(text):
    """Convert README Markdown into HTML for the Help viewer."""
    lines = (text or '').replace('\r\n', '\n').split('\n')
    parts = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith('```'):
            block, index = _read_fence(lines, index)
            parts.append(block)
            continue
        if stripped.startswith('|') and index + 1 < len(lines) and _is_table_rule(lines[index + 1]):
            table, index = _read_table(lines, index)
            parts.append(table)
            continue
        if stripped.startswith('#'):
            parts.append(_heading(stripped))
            index += 1
            continue
        if stripped.startswith(('- ', '* ')):
            block, index = _read_list(lines, index, ordered=False)
            parts.append(block)
            continue
        if re.match(r'\d+\.\s', stripped):
            block, index = _read_list(lines, index, ordered=True)
            parts.append(block)
            continue
        paragraph, index = _read_paragraph(lines, index)
        parts.append(paragraph)
    return '\n'.join(parts)


def _heading(line):
    level = len(line) - len(line.lstrip('#'))
    level = min(max(level, 1), 3)
    text = line[level:].strip()
    return f'<h{level}>{_inline(text)}</h{level}>'


def _read_fence(lines, index):
    index += 1
    body = []
    while index < len(lines) and not lines[index].strip().startswith('```'):
        body.append(lines[index])
        index += 1
    if index < len(lines):
        index += 1
    code = html.escape('\n'.join(body))
    return f'<pre><code>{code}</code></pre>', index


def _is_table_rule(line):
    cells = _split_row(line)
    if not cells:
        return False
    return all(re.fullmatch(r':?-{3,}:?', cell.replace(' ', '')) for cell in cells)


def _split_row(line):
    text = line.strip()
    if text.startswith('|'):
        text = text[1:]
    if text.endswith('|'):
        text = text[:-1]
    return [cell.strip() for cell in text.split('|')]


def _read_table(lines, index):
    header = _split_row(lines[index])
    index += 2
    rows = []
    while index < len(lines) and lines[index].strip().startswith('|'):
        rows.append(_split_row(lines[index]))
        index += 1
    head = ''.join(f'<th>{_inline(cell)}</th>' for cell in header)
    body = []
    for row in rows:
        cells = ''.join(f'<td>{_inline(cell)}</td>' for cell in row)
        body.append(f'<tr>{cells}</tr>')
    table = (
        '<div class="readme-table-wrap"><table>'
        f'<thead><tr>{head}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody>'
        '</table></div>'
    )
    return table, index


def _read_list(lines, index, ordered):
    items = []
    pattern = r'\d+\.\s+' if ordered else r'[-*]\s+'
    while index < len(lines):
        stripped = lines[index].strip()
        if not re.match(pattern, stripped):
            break
        item = re.sub(pattern, '', stripped, count=1)
        items.append(f'<li>{_inline(item)}</li>')
        index += 1
    tag = 'ol' if ordered else 'ul'
    return f'<{tag}>{"".join(items)}</{tag}>', index


def _read_paragraph(lines, index):
    body = [lines[index].strip()]
    index += 1
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            break
        if stripped.startswith(('#', '```', '|', '- ', '* ')) or re.match(r'\d+\.\s', stripped):
            break
        body.append(stripped)
        index += 1
    return f'<p>{_inline(" ".join(body))}</p>', index


def _inline(text):
    escaped = html.escape(text)
    escaped = _CODE.sub(lambda match: f'<code>{match.group(1)}</code>', escaped)
    escaped = _BOLD.sub(lambda match: f'<strong>{match.group(1)}</strong>', escaped)
    escaped = _LINK.sub(_link, escaped)
    return escaped


def _link(match):
    label = match.group(1)
    href = html.unescape(match.group(2)).strip()
    if not (href.startswith('http://') or href.startswith('https://') or href.startswith('/')):
        return label
    safe_href = html.escape(href, quote=True)
    return f'<a href="{safe_href}" target="_blank" rel="noopener noreferrer">{label}</a>'
