# 第三方组件及发行前核对

离线分卷来自本机已验证的依赖与模型缓存；请勿将用户自己的音视频、转写结果、日志或密钥加入发行版。

- [FunASR](https://github.com/modelscope/FunASR)：软件使用 MIT 许可证；具体模型权重有各自条款，不能把软件许可证等同于模型许可证。
- 识别模型：[Paraformer 中文识别](https://www.modelscope.cn/models/iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch)、[FSMN VAD](https://www.modelscope.cn/models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch)、[CT Transformer 标点](https://www.modelscope.cn/models/iic/punc_ct-transformer_cn-en-common-vocab471067-large)、[CAM++ 说话人](https://www.modelscope.cn/models/iic/speech_campplus_sv_zh-cn_16k-common)。本次缓存的四个模型卡均标明 Apache License 2.0；分卷保留了原始 README 和模型名。发布前请核实具体模型修订版本的条款并保留归属说明。
- Python 3.11.9 运行时保留其自带的 LICENSE.txt；其他 Python 依赖及其 dist-info 许可材料保留在离线环境中。
- [FFmpeg](https://ffmpeg.org/) 可执行文件来自 imageio-ffmpeg 附带的 gyan.dev 构建。当前文件报告 `ffmpeg version 9.0.2-essentials_build-www.gyan.dev`，构建参数包含 `--enable-gpl --enable-version3`。**公开再分发前须核实该具体二进制的许可证、对应完整源代码及提供方式，并履行适用条件。** 当前目录尚未核实或附带对应完整源代码，因此不能仅凭本文件认定发行合规。
- PyTorch、CUDA 及其依赖可能有各自的许可和再分发要求；公开发行前请核对离线包中的具体版本和许可。

相关依赖版本见 `requirements-lock.txt`。本项目自身尚未选定许可证，勿将第三方许可证误认为本项目源码许可证。
