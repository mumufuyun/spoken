# Spoken

Spoken 是 Windows 11 全局语音输入工具：按下热键说话，识别结果可直接注入当前窗口，也可以按日常聊天、工作沟通、AI 指令、文档写作或英文翻译场景处理。

## 功能

- Windows Speech 开箱即用，不需要云端密钥。
- 可选 Qwen-ASR-Realtime 流式识别，支持实时文字和 Windows 自动降级。
- 固定使用阿里云百炼 Qwen-ASR-Realtime 与 DeepSeek Flash 后处理，设置页只需填写一枚 DashScope API Key。
- A-F 六个场景模式可修改名称、Prompt、启用状态和顺序。
- Fluent 2 录音浮窗与六页设置中心。
- API Key 保存到 Windows Credential Manager，不写入 TOML 或日志。
- SendInput 与剪贴板双路径文本注入。

## 开发运行

需要 Python 3.12 和 Windows 11：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location ..
.\spoken\.venv\Scripts\python.exe -m spoken
```

默认热键：

- `Alt+A`：按一次开始录音，再按一次停止并处理。
- `Esc`：在启动、录音或 AI 处理期间随时取消，并立即隐藏浮窗。

录音热键可在“设置 → 通用与快捷键”中修改。保存时会校验格式、系统保留组合及实际注册结果；应用失败会保留原热键和原配置。Esc 固定作为紧急取消键。

托盘菜单中的“打开设置”可以配置模式、外观、文本注入和诊断。默认配置位于 [config/defaults.toml](config/defaults.toml)，用户配置写入 `%APPDATA%\Spoken\config.toml`。

## Qwen Realtime

在“设置 → 语音识别”中选择 Qwen Realtime，输入 DashScope API Key 后先运行“测试连接”，再保存应用。默认配置为：

- `wss://dashscope.aliyuncs.com/api-ws/v1/realtime`
- `qwen3-asr-flash-realtime`
- PCM 16 kHz / 16-bit / mono
- Server VAD，阈值 `0.2`，句尾静音 `500 ms`

停止录音时客户端会发送 `session.finish` 并等待最终转写。Qwen 启动失败时，本次录音自动降级到 Windows Speech；冷却结束后会重新尝试首选引擎。

## AI 后处理

AI 固定使用 `https://dashscope.aliyuncs.com/compatible-mode/v1` 和 `deepseek-v4-flash-0731`。Mode A 永远是无 AI 的原声直出；B-F 分别对应日常聊天、工作沟通、AI 指令、文档写作和英文翻译，并在设置页完整展示内置 System Prompt。编辑后保存为自定义覆盖，也可随时恢复内置默认。AI 鉴权失败或超时时使用原始识别文本；按 Esc 主动取消时不会注入任何文字。

## 安全说明

- 仓库和默认配置不包含任何 API Key。
- 密钥通过 pywin32 写入 Windows Credential Manager。
- 设置页面只读取“是否已配置”，不会回显密钥。
- 默认日志不记录 Authorization、音频、完整请求体或完整转写正文。
- 从旧版升级时会在用户配置旁生成 `.v3.bak`，随后删除讯飞、美团和明文密钥字段。

如果旧版本凭据曾提交到 Git 历史或公开仓库，删除当前文件不能使其失效，请在对应服务端轮换凭据。

## 测试与打包

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m PyInstaller spoken.spec --clean --noconfirm
```

完整测试矩阵、验收阈值和真实数据授权边界见 [TEST_PLAN.md](TEST_PLAN.md)。打包结果位于 `dist\Spoken\Spoken.exe`。
