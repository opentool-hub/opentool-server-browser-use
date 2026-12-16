# OpenTool Browser Use

[English](README.md) | [简体中文](README-zh_CN.md)

本服务将 browser-use 会话作为名为 `browser` 的 OpenTool 提供。需要 Python 3.11 或更高版本，并在本机安装 Chrome 或 Chromium。

## 安装与启动

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
browser-use install
opentool-server-browser-use
```

服务默认监听 `127.0.0.1:17001`。SDK 命令行支持 `--opentoolServerHost`、`--opentoolServerPort` 和 `--opentoolServerApiKeys` 参数。

允许远程调用时，请配置 API 密钥：本服务能够在宿主机运行的浏览器中访问网页并执行 JavaScript。

## 调用工具

通过 `GET /opentool/load` 获取函数列表。客户端可以将函数显示为 `browser.start`、`browser.getState` 等，但 JSON-RPC 请求的 `method` 仅填写函数名：

```sh
curl -s http://127.0.0.1:17001/opentool/call \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"1","method":"navigate","params":{"url":"http://localhost:8000/index.html"}}'
```

## 会话管理

会话不存在时，`navigate` 会自动创建无头浏览器，无需先调用 `start`。所有调用都省略 `sessionId` 时，将使用共享的 `default` 会话；也可以传入固定的自定义名称（例如 `agentos2`），创建并复用隔离的会话。导航结果会在页面状态之外返回 `sessionId`。

停止会话、会话空闲过期或服务重启后，使用相同名称调用 `navigate` 会创建新的浏览器，不会恢复之前的页面状态。

服务不区分调用者身份，因此省略 `sessionId` 的调用者会共享同一个浏览器。多个智能体并发使用时应采用不同的会话名称；有意复用同一名称时，会共享浏览器，且该会话上的操作会串行执行。

如果需要指定 `headless` 或 `profile`，仍可调用 `start` 显式创建会话。它返回一个生成的会话 ID，不会改变默认会话。后续调用 `navigate`、`getState`、`click`、`type`、`scroll`、`screenshot`、`evaluate` 和 `stop` 时，请传入该 `sessionId`。

页面状态包含 DOM 文本和可交互元素。将 DOM 中的索引与对应元素的 `index` 字段匹配，再将其 `elementId` 传给 `click` 或 `type`。执行可能改变页面的操作后，应重新获取页面快照。

会话默认使用无头模式和临时浏览器配置。如需使用命名配置，请将 `BROWSER_PROFILE_ROOT` 设置为一个目录，并在其中为每个配置名称提供独立的浏览器用户数据目录。同一个命名配置同时只能有一个活跃会话。

会话保存在进程内存中，空闲 15 分钟后过期。会话关闭后的 15 分钟内，可以重复调用 `stop`。

## 错误处理与返回值

预期内的错误会作为结构化工具结果返回，而不是 SDK 的 500 错误。读取成功结果的字段前，请先检查 `error`：

```json
{
  "error": {
    "code": "SESSION_NOT_FOUND",
    "message": "SESSION_NOT_FOUND",
    "retryable": false,
    "recovery": "Call navigate with the same sessionId to create a session, or call start and use its returned sessionId."
  }
}
```

只有 `navigate` 会自动创建缺失的会话。其他操作在会话不存在时返回 `SESSION_NOT_FOUND`。遇到 `STALE_ELEMENT` 时，请调用 `getState` 并使用新的元素 ID。遇到 `TIMEOUT` 时，请停止会话后重新导航，或使用新的会话名称。非预期的浏览器故障仍通过 SDK 错误返回。

截图以 Base64 编码的 PNG 返回；JavaScript 执行结果以 JSON 文本形式放在 `valueJson` 字段中。

## 测试

安装项目依赖后，运行回归测试：

```sh
python -m unittest discover -s tests -v
```

## 构建 macOS arm64 安装包

在同一 Python 环境中安装 `pyinstaller`，然后执行：

```sh
pip install pyinstaller
python scripts/build_macos.py
```

将生成的 `local-opentool-server-browser-use-0.1.2-macos-arm64.ots` 导入 OpenTool，并在客户端使用新的工具实例。已经运行的 0.1.0 实例会继续使用旧行为，直到被替换。
