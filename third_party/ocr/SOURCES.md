# OCR 解析组件

- RapidOCR 3.10.0：Apache-2.0。其发行包包含转换后的 PaddleOCR 模型 PP-OCRv6 det/rec small 和方向分类模型；代码与模型权利归属不同，模型来源和许可详见同目录 MODEL_LICENSES.md。
- ONNX Runtime 1.31.1：MIT，许可见 ONNXRUNTIME-LICENSE。
- pypdfium2 4.30.0：Python包装部分 Apache-2.0 或 BSD-3-Clause；PDFium 等第三方内容另有声明，见 PDFIUM-THIRD-PARTY.txt。
- OCR 本机 CPU 推理，权重随 RapidOCR Python 包安装；未使用外部模型服务。
