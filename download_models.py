"""Fetch one ModelScope snapshot, or copy a user-provided complete snapshot."""
import argparse
import os
import shutil
from pathlib import Path

MODELS = {
    'punc_ct-transformer_cn-en-common-vocab471067-large',
    'speech_campplus_sv_zh-cn_16k-common',
    'speech_fsmn_vad_zh-cn-16k-common-pytorch',
    'speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch',
}


def copy_model(source, destination):
    source = Path(source)
    if not (source / 'config.yaml').is_file():
        raise ValueError('模型目录缺少 config.yaml：' + str(source))
    weights = list(source.glob('*.pt')) + list(source.glob('*.bin'))
    if not weights:
        raise ValueError('模型目录缺少 .pt 或 .bin 权重：' + str(source))
    for weight in weights:
        if weight.stat().st_size < 1024 and weight.read_bytes().startswith(b'version https://git-lfs.github.com/spec/v1'):
            raise ValueError('模型权重仍是 Git LFS 指针，请先执行 git lfs pull：' + str(weight))
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--model', choices=sorted(MODELS), required=True)
    parser.add_argument('--manual-dir', type=Path)
    args = parser.parse_args()
    folder = 'iic--' + args.model
    dest = args.output / 'models' / 'models' / folder / 'snapshots' / 'master'
    manual = args.manual_dir / 'models' / folder if args.manual_dir else None
    if manual and manual.exists():
        print('使用手动下载的模型：' + str(manual), flush=True)
        copy_model(manual, dest)
    else:
        os.environ['MODELSCOPE_CACHE'] = str(args.output / 'model_download_cache')
        from modelscope import snapshot_download
        print('下载模型：iic/' + args.model, flush=True)
        downloaded = snapshot_download('iic/' + args.model, cache_dir=str(args.output / 'model_download_cache'))
        copy_model(downloaded, dest)
    shutil.rmtree(args.output / 'model_download_cache', ignore_errors=True)


if __name__ == '__main__':
    main()
