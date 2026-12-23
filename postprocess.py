"""Transcript-only processing. No ASR dependencies and no API key persistence."""
import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LINE = re.compile(r'^\[(\d+:\d\d:\d\d[.,]\d{1,3})\s*[-—–]\s*(\d+:\d\d:\d\d[.,]\d{1,3})\]\s*(说话人\s*(?:\d+|未知))\s*[：:]\s*(.*)$')


def ms(s):
    h, m, rest = s.replace(',', '.').split(':')
    sec, fraction = (rest.split('.') + ['0'])[:2]
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(fraction.ljust(3, '0')[:3])


def stamp(value):
    h, r = divmod(int(value), 3600000)
    m, r = divmod(r, 60000)
    s, f = divmod(r, 1000)
    return f'{h:02}:{m:02}:{s:02}.{f:03}'


def read_segments(path):
    if path.suffix.lower() == '.json':
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
            data = data[0]
        rows = data.get('sentence_info') if isinstance(data, dict) else None
        if not isinstance(rows, list) or not rows:
            raise ValueError('JSON 中没有 FunASR sentence_info 分句信息。')
        segments = []
        for i, row in enumerate(rows, 1):
            spk = row.get('spk')
            segments.append({'id': i, 'start': int(row['start']), 'end': int(row['end']),
                             'speaker': '说话人未知' if spk is None else f'说话人 {int(spk) + 1}',
                             'text': str(row.get('text', row.get('sentence', '')))})
    else:
        segments = []
        for line_no, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
            if not line.strip():
                continue
            match = LINE.match(line)
            if not match:
                raise ValueError(f'第 {line_no} 行格式无法识别，已停止，避免遗漏内容：{line[:80]}')
            start, end, speaker, text = match.groups()
            segments.append({'id': len(segments) + 1, 'start': ms(start), 'end': ms(end),
                             'speaker': re.sub(r'\s+', ' ', speaker.strip()), 'text': text})
    if not segments:
        raise ValueError('输入文件没有可处理的片段。')
    for row in segments:
        if row['start'] < 0 or row['end'] < row['start']:
            raise ValueError(f"片段 {row['id']} 的时间戳无效。")
    return segments


def groups_for(segments, progress=None):
    groups = []
    total = len(segments)
    interval = max(1, total // 100)
    for index, row in enumerate(segments, 1):
        if not groups or groups[-1]['speaker'] != row['speaker']:
            groups.append({'speaker': row['speaker'], 'segments': []})
        groups[-1]['segments'].append(row)
        if progress and index < total and index % interval == 0:
            progress(index, total)
    return groups


def text_basic(groups):
    parts = []
    for group in groups:
        rows = group['segments']
        parts.append(f"[{stamp(rows[0]['start'])} - {stamp(max(r['end'] for r in rows))}] {group['speaker']}：" + ''.join(r['text'] for r in rows))
    return '\n\n'.join(parts) + '\n'


def atomic_json(path, obj):
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def make_chunks(rows, max_chars=3000, max_rows=50, overlap=3):
    chunks, start = [], 0
    while start < len(rows):
        end, length = start, 0
        while end < len(rows) and end - start < max_rows:
            size = len(rows[end]['text'])
            if end > start and length + size > max_chars:
                break
            length += size
            end += 1
        chunks.append((max(0, start - overlap), start, end, min(len(rows), end + overlap)))
        start = end
    return chunks


SYSTEM = '''你是逐字访谈文稿的校对助手。按输入片段原顺序处理，仅返回 JSON 对象 {"segments":[...] }，核心区每个 id 必须恰好出现一次。上下文只供理解，不要输出上下文的 id。每个结果包含 id、text、break_before、interruption、speaker_issue、note。text 仅允许高度确定的少量识别错字修正；不能删句、摘要、改写或增加内容，不确定就原文照抄。保留口头重复。break_before 为是否应在本片段前开始自然段的布尔值。interruption 为该片段是否属于打断另一人后该人继续的简短插话（独立提问、独立观点为 false）。speaker_issue 为是否疑似说话人标签错误的布尔值，不改标签；note 为简短理由或空字符串。不要将不同人的话归到一起。'''


def call_model(base, key, model, context, core_ids):
    url = base.rstrip('/')
    if not url.endswith('/chat/completions'):
        url += '/chat/completions'
    payload = {'model': model, 'temperature': 0, 'messages': [
        {'role': 'system', 'content': SYSTEM},
        {'role': 'user', 'content': json.dumps({'core_ids': core_ids, 'segments': context}, ensure_ascii=False)}]}
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), headers=headers, method='POST')
    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.load(response)
    text = result['choices'][0]['message']['content'].strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.I)
    return json.loads(text)['segments']


def validate_model(items, core):
    if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
        raise ValueError('模型返回的片段格式无效')
    ids = [x.get('id') for x in items]
    expected = [x['id'] for x in core]
    if ids != expected:
        raise ValueError('模型返回的片段编号不完整、重复或顺序错误')
    clean = []
    for row, item in zip(core, items):
        original = row['text']
        corrected = item.get('text', original)
        if not isinstance(corrected, str):
            raise ValueError('模型返回了无效文本')
        # Reject extensive rewrites, deletion, or fabrication; still requires human review.
        diff = difflib.SequenceMatcher(None, original, corrected, autojunk=False)
        edits = sum(max(i2-i1, j2-j1) for tag, i1, i2, j1, j2 in diff.get_opcodes() if tag != 'equal')
        if edits > max(2, int(len(original) * 0.15)):
            corrected = original
            note = '模型改动过大，已恢复原文；请人工核对。'
        else:
            note = str(item.get('note', ''))[:300]
        clean.append({'id': row['id'], 'text': corrected,
                      'break_before': item.get('break_before') is True,
                      'interruption': item.get('interruption') is True,
                      'speaker_issue': item.get('speaker_issue') is True, 'note': note})
    return clean


def semantic_markdown(rows, edits):
    # Keep every original fragment in order; interruptions are annotated in place.
    out = ['# 语义校对文稿', '', '> 自动整理结果，校对与说话人归属均需回听核实。方括号是原始片段编号。', '']
    speaker = None
    i = 0
    while i < len(rows):
        row, edit = rows[i], edits[i]
        j = i + 1
        while j < len(rows) and rows[j]['speaker'] == row['speaker'] and edits[j]['interruption']:
            j += 1
        prev = rows[i-1]['speaker'] if i else None
        nxt = rows[j]['speaker'] if j < len(rows) else None
        insert = edit['interruption'] and prev == nxt and row['speaker'] != prev
        if insert:
            for k in range(i, j):
                edits[k]['interruption_of'] = {'speaker': prev, 'before_id': rows[i-1]['id'], 'after_id': rows[j]['id']}
            contents = ''.join(edits[k]['text'] + (f"〔片段 {rows[k]['id']} 说话人待核实〕" if edits[k]['speaker_issue'] else '') for k in range(i, j))
            out.append(f"\n\n（{row['speaker']}插话 [{stamp(row['start'])} - {stamp(max(x['end'] for x in rows[i:j]))}]：{contents}）\n\n")
            speaker = prev
            i = j
            continue
        if speaker != row['speaker'] or edit['break_before']:
            out.append(f"\n\n**[{stamp(row['start'])}] {row['speaker']}：** ")
        if i and row['speaker'] != rows[i-1]['speaker'] and row['start'] < rows[i-1]['end']:
            out.append('〔时间戳显示可能有重叠〕')
        out.append(edit['text'])
        if edit['speaker_issue']:
            out.append(f"〔片段 {row['id']} 说话人待核实〕")
        speaker = row['speaker']
        i += 1
    out.append('\n\n## 校对记录\n\n')
    changes = 0
    for row, edit in zip(rows, edits):
        if row['text'] != edit['text'] or edit['note'] or edit['speaker_issue']:
            changes += 1
            out.append(f"- 片段 {row['id']} [{stamp(row['start'])}] {row['speaker']}：原文「{row['text']}」；结果「{edit['text']}」。{edit['note']}\n" )
    if not changes:
        out.append('无文字修改或待核实标记。')
    return ''.join(out) + '\n'


def gui_progress(status, percent=None, done=0):
    if os.environ.get('TRANSCRIPT_GUI_PROGRESS'):
        print('@@TRANSCRIPT_PROGRESS@@' + json.dumps(dict(status=status, percent=percent, done=done, phase='organize'), ensure_ascii=False), flush=True)


def run(source, output, base='', model='', key=''):
    gui_progress('读取文稿')
    source = Path(source).resolve()
    rows = read_segments(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # A deterministic directory permits resuming; a different source never overwrites it.
    folder = root / (source.stem + '_整理_' + digest[:10])
    folder.mkdir(exist_ok=True)
    original = folder / ('01_原始识别文稿' + source.suffix.lower())
    if not original.exists():
        shutil.copyfile(source, original)
    last_report = [0.0]
    def report(i, n):
        now = time.monotonic()
        if now - last_report[0] >= .15:
            gui_progress('合并片段', i * 100 / n)
            last_report[0] = now
    groups = groups_for(rows, progress=report if not model else None)
    gui_progress('写入文稿')
    (folder / '02_基础合并文稿.txt').write_text(text_basic(groups), encoding='utf-8-sig')
    data = {'source_sha256': digest, 'source_filename': source.name, 'segments': rows,
            'basic_groups': [{'speaker': g['speaker'], 'segment_ids': [x['id'] for x in g['segments']],
                              'start': g['segments'][0]['start'], 'end': max(x['end'] for x in g['segments'])} for g in groups]}
    structured = folder / '04_结构化文稿.json'
    if structured.exists():
        previous = json.loads(structured.read_text(encoding='utf-8'))
        if previous.get('source_sha256') == digest and 'semantic_segments' in previous:
            data['semantic_segments'] = previous['semantic_segments']
    atomic_json(structured, data)
    print(f'基础合并完成：{len(rows)} 个片段 → {len(groups)} 个连续发言块。', flush=True)
    print('保存位置：' + str(folder), flush=True)
    if not model:
        print('未启用模型语义整理；原始文字未作任何改动。', flush=True)
        gui_progress('整理完成', 100, 1)
        return folder
    if not base or urllib.parse.urlparse(base).scheme not in ('http', 'https'):
        raise ValueError('请填写有效的模型 API 地址，通常以 /v1 结尾。')
    chunks = make_chunks(rows)
    checkpoint = folder / '语义整理_进度.json'
    signature = hashlib.sha256((digest + '\n' + base.rstrip('/') + '\n' + model + '\nv1').encode()).hexdigest()
    saved = json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {}
    if saved and saved.get('signature') != signature:
        raise ValueError('已有不同模型配置的处理进度。为避免混用结果，请选择新的输出文件夹。')
    done = saved.get('chunks', {})
    gui_progress('语义整理')
    for index, (left, start, end, right) in enumerate(chunks):
        if index:
            gui_progress('语义整理', index * 100 / len(chunks))
        if str(index) in done:
            validate_model(done[str(index)], rows[start:end])
            print(f'已恢复 {index + 1}/{len(chunks)}', flush=True)
            continue
        print(f'语义整理 {index + 1}/{len(chunks)}（片段 {start + 1}–{end}）', flush=True)
        last_error = None
        for attempt in range(3):
            try:
                result = call_model(base, key, model, rows[left:right], [r['id'] for r in rows[start:end]])
                done[str(index)] = validate_model(result, rows[start:end])
                atomic_json(checkpoint, {'signature': signature, 'chunks': done})
                break
            except Exception as exc:
                last_error = exc
                print(f'该块未通过检查，第 {attempt + 1} 次失败：{type(exc).__name__}: {str(exc)[:300]}', flush=True)
                if attempt < 2:
                    time.sleep(2 ** attempt)
        else:
            raise RuntimeError(f'第 {index + 1} 块失败，已保存之前的进度，重新运行可继续。原因：{last_error}')
    edits = [entry for i in range(len(chunks)) for entry in done[str(i)]]
    if [x['id'] for x in edits] != [x['id'] for x in rows]:
        raise ValueError('完整性检查失败：片段编号遗漏、重复或顺序变化。')
    markdown = semantic_markdown(rows, edits)
    data['semantic_segments'] = edits
    atomic_json(folder / '04_结构化文稿.json', data)
    (folder / '03_语义校对文稿.md').write_text(markdown, encoding='utf-8-sig')
    gui_progress('整理完成', 100, 1)
    print(f'语义整理完成，{len(rows)} 个原始片段完整且顺序一致。校对内容请人工核实。', flush=True)
    return folder


if __name__ == '__main__':
    import traceback
    parser = argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('output')
    parser.add_argument('--base', default='')
    parser.add_argument('--model', default='')
    args = parser.parse_args()
    try:
        run(args.source, args.output, args.base, args.model, os.environ.get('TRANSCRIPT_API_KEY', ''))
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
