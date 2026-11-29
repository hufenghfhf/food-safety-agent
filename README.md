# 食安智研

[在线使用食安智研](https://shian-zhiyan.streamlit.app/)

面向食品安全研究的中文网页应用，基于 Streamlit。访客使用浏览器即可操作。

- **研究助手**支持多轮问答、附件、按需检索当前会话资料、查看引用和导出回答。本机节点在线时可免密钥使用 Qwen。也可在「连接设置」填写自己的 DeepSeek 或 OpenAI API 密钥，费用按所选服务商账户计算。问题、所选资料及相关对话会发往所选的模型服务；使用 Qwen 时由运营者的 Mac 处理。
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

## 本机节点与知识图谱

研究助手勾选「参考Neo4j知识图谱」可按文档、审核状态检索，回答下方可核对原文、页码和证据编号。网页每次向运行中的节点查询当前数据库。节点只执行固定的只读查询。图谱证据会展示给访客；选择第三方模型时，选中的原文会发给该模型。请仅连接获准分享的数据库。

Mac 在本机运行 Qwen（兼容 OpenAI，端口 11435，模型别名 qwen3:4b-instruct）和 Neo4j（默认数据库 foodseek）。打开「配置本机知识图谱.command」完成认证。凭据仅写入被 Git 忽略的 runtime 目录。节点运行时保持 Mac 唤醒并联网。左侧「连接设置」可分别测试模型和图谱。Mac 离线时，网页仍可运行其他云模型和独立功能。

运营者在这台 Mac 上首次连接图谱时，如果使用默认数据库名和用户名，可依次按两次回车，再输入 Neo4j 密码并回车。终端输入密码时不会显示字符。看到连接成功后，打开「连接网页版节点.command」并保留这个终端窗口。已在运行的节点会自动检测更新后的图谱配置。Mac 重启后，先启动 Qwen 和 Neo4j，再打开节点脚本。访客打开原网址，在「研究助手」勾选「参考Neo4j知识图谱」即可查询。

其他部署者先运行 python node_worker.py --pair 生成本机密钥，将输出的校验值配置为自己部署的 FOODSEEK_NODE_SHA256 环境变量或 Streamlit Secret。再运行 python node_worker.py --configure-graph，然后用 python node_worker.py --url https://你的应用名.streamlit.app/~/+/ 启动节点。每个部署使用独立密钥，只有校验值可以公开。

## 持续更新

在此前运行过桌面版的 Mac 上，「启动同版网页.command」会使用桌面版已有的国标、国外标准与研究资料。若桌面版数据保存在其他位置，可将 `FOODSEEK_LIBRARY_DIRECTORY` 指向含 `research.sqlite3`、`standards` 和 `foreign_standards` 的目录。

在节点的 `runtime/node-library-dir` 中填入获准公开检索的标准索引目录的绝对路径。目录应包含 `standards`、`foreign_standards` 或其中之一。节点在线时，公网访客可在「资料库」搜索条款，也可在「研究助手」勾选「查找并参考资料库」。节点从当前索引读取条款，访客可查看返回的片段、页码或章节及来源链接。私人研究资料、用户上传文件、索引库文件和整份标准由各自环境保管。公网访客上传的文件供当前浏览器会话检索。

本地同版入口是「启动同版网页.command」。界面在 workspace_ui.py，云端入口 app.py 装载同一个界面和节点通信路由。在本机测试修改后，双击「同步发布更新.command」，输入本次更新说明即可测试、提交和推送；新建源码文件请先用 git add 显式加入。首次使用 Git 推送需在本机配置 GitHub 写入权限。也可直接在仓库提交更新。Streamlit 监听 main 并自动部署至同一网址。节点读取本机在用代码；更新本机工作目录后，节点会重新加载修改过的处理代码。运行中的图谱数据更新无需发布源码。
