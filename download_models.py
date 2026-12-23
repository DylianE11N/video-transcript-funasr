import os, shutil, sys
from pathlib import Path
from modelscope import snapshot_download
out=Path(sys.argv[1])
os.environ['MODELSCOPE_CACHE']=str(out/'model_download_cache')
models=[
 ('iic/punc_ct-transformer_cn-en-common-vocab471067-large','iic--punc_ct-transformer_cn-en-common-vocab471067-large'),
 ('iic/speech_campplus_sv_zh-cn_16k-common','iic--speech_campplus_sv_zh-cn_16k-common'),
 ('iic/speech_fsmn_vad_zh-cn-16k-common-pytorch','iic--speech_fsmn_vad_zh-cn-16k-common-pytorch'),
 ('iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch','iic--speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch'),
]
for model, folder in models:
 print('下载模型：'+model, flush=True)
 downloaded=Path(snapshot_download(model, cache_dir=str(out/'model_download_cache')))
 dest=out/'models'/'models'/folder/'snapshots'/'master'
 dest.parent.mkdir(parents=True,exist_ok=True)
 shutil.copytree(downloaded,dest)
shutil.rmtree(out/'model_download_cache',ignore_errors=True)
