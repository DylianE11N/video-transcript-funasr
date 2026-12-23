import json
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import traceback
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault('MODELSCOPE_CACHE', str(ROOT / 'models'))
os.environ.setdefault('HF_HOME', str(ROOT / 'models' / 'huggingface'))
os.environ.setdefault('TORCH_HOME', str(ROOT / 'models' / 'torch'))
os.environ.setdefault('TEMP', str(ROOT / 'temp'))
os.environ.setdefault('TMP', str(ROOT / 'temp'))
(ROOT / 'temp').mkdir(exist_ok=True)


def progress(status, phase, percent=None, done=0):
    print('@@TRANSCRIPT_PROGRESS@@' + json.dumps(dict(status=status, phase=phase, percent=percent, done=done), ensure_ascii=False), flush=True)


def monitor_funasr_batches(model):
    """Report completed ASR/VAD segments; do not alter FunASR inputs or results.

    FunASR sorts segments by length, so this is segment completion, not a
    position in the recording. Later speaker clustering is unquantifiable.
    """
    original = model.inference
    state = {'total': 0, 'done': 0, 'last': 0.0}
    def monitored(*args, **kwargs):
        result = original(*args, **kwargs)
        try:
            target = kwargs.get('model')
            if target is model.vad_model:
                state['total'] = sum(len(item.get('value', [])) for item in result)
            elif target is model.model and state['total']:
                state['done'] += len(result)
                if state['done'] >= state['total']:
                    progress('识别后处理', 'transcribe')
                    state['total'] = 0
                elif time.monotonic() - state['last'] >= .25:
                    progress('识别片段', 'transcribe', state['done'] * 100 / state['total'])
                    state['last'] = time.monotonic()
        except (TypeError, KeyError, AttributeError):
            pass
        return result
    model.inference = monitored


def stamp(ms, srt=False):
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f'{h:02}:{m:02}:{s:02}{"," if srt else "."}{milli:03}'


def save_result(result, source, out, archive=None, organize=False):
    segments = result.get('sentence_info') or []
    if not segments:
        raise RuntimeError('模型没有返回带时间和说话人信息的分句，未生成文稿。请查看日志并检查音频。')
    out.mkdir(parents=True, exist_ok=True)
    if archive is None:
        archive = out
    else:
        source_id = hashlib.sha256(os.path.normcase(os.path.abspath(source)).encode('utf-8')).hexdigest()[:10]
        archive = archive / (source.stem + '_' + source_id)
    archive.mkdir(parents=True, exist_ok=True)
    stem = source.stem
    n = 2
    suffix = ''
    def output_paths(suffix):
        raw = out / (stem + '_文稿' + suffix + '.txt')
        merged = out / (stem + '_整理' + suffix + '.txt')
        subtitle = archive / (stem + '_文稿' + suffix + '.srt')
        original_json = archive / (stem + '_文稿' + suffix + '.json')
        return raw, merged, subtitle, original_json
    paths = output_paths(suffix)
    while any(path.exists() for path in paths):
        suffix = f'_{n}'
        paths = output_paths(suffix)
        n += 1
    texts, subtitles = [], []
    for i, seg in enumerate(segments, 1):
        start, end = int(seg.get('start', 0)), int(seg.get('end', 0))
        speaker = seg.get('spk')
        speaker = f'说话人 {int(speaker) + 1}' if speaker is not None else '说话人未知'
        text = str(seg.get('text', seg.get('sentence', ''))).strip()
        texts.append(f'[{stamp(start)} - {stamp(end)}] {speaker}：{text}')
        subtitles.append(f'{i}\n{stamp(start, True)} --> {stamp(end, True)}\n{speaker}：{text}\n')
    raw, merged, subtitle, original_json = paths
    raw.write_text('\n'.join(texts) + '\n', encoding='utf-8-sig')
    subtitle.write_text('\n'.join(subtitles), encoding='utf-8-sig')
    original_json.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print('原始文稿：' + str(raw), flush=True)
    print('SRT 和 JSON 归档：' + str(archive), flush=True)
    progress('转写完成', 'transcribe', 100, 1)
    if organize:
        progress('读取文稿', 'organize', None, 1)
        from postprocess import read_segments, groups_for, text_basic
        print('正在本地整理文稿（合并同一说话人的连续发言）……', flush=True)
        rows = read_segments(raw)
        last_report = [0.0]
        def report(done, total):
            now = time.monotonic()
            if now - last_report[0] >= .15:
                progress('合并片段', 'organize', done * 100 / total, 1)
                last_report[0] = now
        groups = groups_for(rows, progress=report)
        progress('写入文稿', 'organize', None, 1)
        merged.write_text(text_basic(groups), encoding='utf-8-sig')
        progress('整理完成', 'organize', 100, 2)
        print('整理文稿：' + str(merged), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('mode', choices=('auto', 'cpu'))
    parser.add_argument('--archive-dir', type=Path)
    parser.add_argument('--organize', action='store_true')
    args = parser.parse_args()
    source, out, mode = args.source, args.out, args.mode
    if not source.is_file():
        raise FileNotFoundError(f'找不到输入文件：{source}')
    progress('加载依赖', 'transcribe')
    import imageio_ffmpeg
    import torch
    from funasr import AutoModel
    out.mkdir(parents=True, exist_ok=True)
    device = 'cuda' if mode == 'auto' and torch.cuda.is_available() else 'cpu'
    print('运行设备：' + ('NVIDIA 显卡' if device == 'cuda' else 'CPU'), flush=True)
    progress('提取音频', 'transcribe')
    print('正在提取音频；长视频可能需要几分钟……', flush=True)
    temp_base = Path(os.environ.get('TRANSCRIPT_JOB_TEMP', str(ROOT / 'temp')))
    temp_base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='transcribe_', dir=temp_base) as tmp:
        audio = str(Path(tmp) / 'audio.wav')
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error',
               '-i', str(source), '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', '-y', audio]
        subprocess.run(cmd, check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        progress('加载模型', 'transcribe')
        print('正在加载识别和说话人模型。首次运行可能需要下载模型……', flush=True)
        def local_model(directory, fallback):
            path = ROOT / 'models' / 'models' / directory / 'snapshots' / 'master'
            return str(path) if (path / 'config.yaml').is_file() else fallback

        model = AutoModel(
            model=local_model('iic--speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch', 'paraformer-zh'),
            vad_model=local_model('iic--speech_fsmn_vad_zh-cn-16k-common-pytorch', 'fsmn-vad'),
            punc_model=local_model('iic--punc_ct-transformer_cn-en-common-vocab471067-large', 'ct-punc'),
            spk_model=local_model('iic--speech_campplus_sv_zh-cn_16k-common', 'cam++'),
            device=device, disable_update=True, disable_pbar=True)
        progress('识别及分人', 'transcribe')
        print('正在识别和区分说话人；时间取决于录音长度，请耐心等待……', flush=True)
        monitor_funasr_batches(model)
        result = model.generate(input=audio, batch_size_s=300)
        progress('保存文稿', 'transcribe')
        save_result(result[0], source, out, args.archive_dir, args.organize)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
