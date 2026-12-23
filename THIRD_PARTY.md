# 第三方组件及许可核对

v2.0.0 安装包不捆绑大型依赖或模型；安装时会从各项目的服务下载。v1.0.0 曾包含离线分卷。请勿将用户音视频、转写结果、日志或密钥加入发行版。

- [FunASR](https://github.com/modelscope/FunASR/blob/main/LICENSE)：工具包代码采用 MIT 许可证，原许可证和版权声明保存在 `third_party_licenses/FunASR-LICENSE.txt`。模型权重各自适用其许可；FunASR 的 [MODEL_LICENSE](https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE) 不能不加区分地套用于全部模型。
- 识别模型：[Paraformer 中文识别](https://www.modelscope.cn/models/iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch)、[FSMN VAD](https://www.modelscope.cn/models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch)、[CT Transformer 标点](https://www.modelscope.cn/models/iic/punc_ct-transformer_cn-en-common-vocab471067-large)、[CAM++ 说话人](https://www.modelscope.cn/models/iic/speech_campplus_sv_zh-cn_16k-common)。构建离线包时使用的四个本地模型 README 均标注 Apache License 2.0；历史离线分卷保留这些原始 README 和模型名称。下载脚本没有固定不可变的模型提交版本，因此无法仅凭 `master` 目录名证明精确上游修订；应继续保留模型原始版权和许可信息，并在重新下载模型时核对当时的模型卡和条款。Apache 2.0 许可原文见 https://www.apache.org/licenses/LICENSE-2.0 。
- Python 3.11.9 运行时保留其自带的 LICENSE.txt；其他 Python 依赖及其 dist-info 许可材料保留在离线环境中。
- [FFmpeg](https://ffmpeg.org/) 可执行文件来自 imageio-ffmpeg 附带的 gyan.dev 构建。当前文件报告 `ffmpeg version 9.0.2-essentials_build-www.gyan.dev`，构建参数包含 `--enable-gpl --enable-version3`；[构建发布方说明](https://www.gyan.dev/ffmpeg/builds/)其构建采用 GPLv3。**v1.0.0 离线发行包尚未核实或提供与此二进制精确对应的完整源码及相关构建信息；再分发时须确认并履行适用的源码提供等义务。v2.0.0 不将该二进制打包进发行附件，安装依赖时可能由其上游提供。** 仅添加 MIT 许可证不能解决这些义务。
- PyTorch 2.5.1+cu124 和 torchaudio 2.5.1+cu124 的软件和捆绑依赖具有各自许可；CUDA 组件还可能受 [NVIDIA CUDA 许可](https://docs.nvidia.com/cuda/eula/index.html)及适用版本的条款约束。具体 CUDA 组件的再分发条件仍需逐项核验，不能仅凭本说明认定发行合规。

相关依赖版本见 `requirements-lock.txt`。本项目原创代码采用 MIT 许可证，见 `LICENSE`；第三方组件的许可和版权声明不因此改变。
