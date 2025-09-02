

# SCPI项目介绍

> Talk is cheap, show me the code

项目目录：

```
📁 SCPI_LLM_V3
├── 🐍 main.py
├── 📁 SCPI_LLM
│   ├── 🐍 __init__.py
│   ├── 🐍 myollama.py
│   ├── 🐍 pdfanalyzer.py
│   ├── 🐍 pdfprocessor.py
│   ├── 🐍 test.py
│   ├── 🐍 tree_gen.py
│   ├── 🐍 utils.py
│   ├── 📁 __pycache__
│   │   ├── 📄 __init__.cpython-39.pyc
│   │   ├── 📄 myollama.cpython-39.pyc
│   │   ├── 📄 pdfanalyzer.cpython-39.pyc
│   │   ├── 📄 pdfprocessor.cpython-39.pyc
│   │   └── 📄 utils.cpython-39.pyc
│   └── 📁 config
│       ├── 📁 json_format
│       ├── 📁 menu_info
│       └── 📁 prompts
├── 📁 __pycache__
│   └── 📄 main.cpython-39.pyc
├── 📁 static
│   └── 🌐 client.html
└── 📄 README.md
```

项目目录介绍：

>📁 SCPI_LLM：项目根目录，所有的主要代码都存放在这。
>
>📁static：前端代码
>





## 快速开始：

**安装环境和相关依赖：**

创建环境：

```bash
conda create -n scpi-env python=3.9
```

安装相关依赖包：

```bash
pip install requests fastapi uvicorn python-multipart pymupdf ollama
```

拉去必须的模型：

```
ollama pull qwen2.5vl:7b   # 视觉模型（图片转文本）
ollama pull qwen2.5:7b     # 文本模型（提取SCPI命令）
ollama pull deepseek-r1:8b # 基础信息提取模型
```



**启动服务:**

打开终端，输入以下命令启动应用：

打开终端输入：

```
uvicorn main:app --reload
```

**命令含义说明：**

- `uvicorn`：用于运行 FastAPI 应用的 ASGI 服务器（处理网络请求的核心工具）。
- `main:app`：指定应用入口
  - `main`：对应项目中的 `main.py` 文件（Python 模块）。
  - `app`：在 `main.py` 中通过 `app = FastAPI()` 创建的应用实例。
- `--host 0.0.0.0`（可选）：允许所有网段设备访问服务（默认仅本地可访问）。
- `--reload`（可选）：开启开发模式，代码修改后自动重启服务（仅开发时使用）。
- `--port 9000`（可选）：指定服务端口，默认端口为 8000。



**打开 `client.html`**

- **简单方式**：找到本地的 `client.html` 文件，双击直接用浏览器（Chrome、Edge 等）打开。
- **避免跨域问题：**如果直接双击打开后提示 “连接失败”，可通过 HTTP 服务器打开（之前遇到过的跨域坑）：
  1. 在 `client.html` 所在文件夹打开终端，执行：`python -m http.server 8080`
  2. 浏览器访问 `http://127.0.0.1:8080/client.html`



**确认服务连接**

打开页面后，右上角会显示服务状态：

- ✅ 绿色 “已连接”：说明客户端和 `http://127.0.0.1:8000` 服务正常通信；
- ❌ 红色 “连接失败”：检查服务是否真的在运行，或 `client.html` 里的 `SERVER_URL` 是否和服务地址一致（默认是 `http://127.0.0.1:8000`，无需修改）。



**后续操作（客户端界面）**

1. **上传 PDF**：拖放或点击 “选择文件” 上传单个 PDF；
2. **启动处理**：上传完成后，在 “上传队列” 点击 “开始转换”；
3. **看结果 / 下载**：处理完成后，“处理结果” 会显示详情，“可下载文件” 里能下载生成的 JSON/Markdown。