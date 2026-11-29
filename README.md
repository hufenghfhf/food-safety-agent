# 食安智研

[在线使用食安智研](https://shian-zhiyan.streamlit.app/)

面向食品安全研究的中文网页应用，基于 Streamlit。访客使用浏览器即可操作。

- **研究助手**支持多轮问答、附件、按需检索当前会话资料、查看引用和导出回答。在「连接设置」填写自己的 DeepSeek 或 OpenAI API 密钥，费用按所选服务商账户计算。问题、所选附件和相关对话会发往该服务商。
- **资料库**支持上传 TXT、Markdown、文字版 PDF，以及检索公开网页和论文摘要。上传资料由服务器处理，每个浏览器会话使用独立的临时数据库。请自行保存原件，避免上传敏感资料。
- **检测报告解析与标准核对**支持读取报告、OCR、人工复核与结果导出。标准核对需部署者另行配置获准分发的标准索引及原文。演示版未预装标准库。
- **无需密钥体验**可以预测特定猴头菇饮料配方的综合感官分，或调整温度、含水率等参数运行粮仓热湿模拟。感官模型基于 41 组配方，源数据为 DOI 10.13386/j.issn1002-0306.2024060455，外部适用性有待验证。

## 部署网页版

将此项目置于公开 GitHub 仓库。在 [Streamlit Community Cloud](https://share.streamlit.io/) 选择 Create app，指定该仓库、main 分支、入口 app.py，在 Advanced settings 选择 Python 3.13，部署后分享平台给出的网页地址。Python 依赖列在 requirements.txt，Linux OCR 依赖列在 packages.txt。访客密钥只在页面会话中填写。

## 开发运行

使用 Python 3.13，在项目目录执行：

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Windows 可用 `.venv\\Scripts\\python -m pip install -r requirements.txt` 和 `.venv\\Scripts\\python -m streamlit run app.py`。扫描报告的本地识别另需 Poppler、Tesseract 及中英文语言包。执行 `python -m unittest discover -s tests` 可检查页面及会话隔离。

## 许可与数据

源码采用 MIT 许可证，见 LICENSE。引用文献、法规原文及第三方服务遵循各自条款。公开版只随附饮料感官模型的推理参数，不含标准原件、实验训练集、个人研究记录、Neo4j 实例和本机大语言模型权重。
