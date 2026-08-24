# Spoken

Spoken 是 Windows 11 全局语音输入工具：按下热键说话，识别结果可直接注入当前窗口，也可以按日常聊天、工作沟通、正式材料、会议记录、内容分享或 Agent 指令等实际使用场景处理。

## 功能

- Windows Speech 开箱即用，不需要云端密钥。
- 可选 Qwen-ASR-Realtime 流式识别，支持实时文字和 Windows 自动降级。
- 固定使用阿里云百炼 Qwen-ASR-Realtime 与 DeepSeek Flash 后处理，设置页只需填写一枚 DashScope API Key。
- A-G 七个稳定模式：原样转写，以及六个可修改名称、Prompt、启用状态和顺序的 AI 应用场景。
- 支持个人背景资料，用于术语消歧、语气适配和理解表达习惯；称呼字段在发送前自动过滤。
- 翻译改为独立的输出语言选项，可与任意应用场景组合。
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

AI 固定使用 `https://dashscope.aliyuncs.com/compatible-mode/v1` 和 `deepseek-v4-flash-0731`。Mode A 是原样转写；B-G 分别对应日常聊天、工作沟通、正式材料、会议记录、内容分享和 Agent 指令，并在设置页完整展示内置 System Prompt。翻译不再占用模式，可在“输出语言”中选择英文、日文或韩文，与当前场景组合使用。

“个人背景资料”默认启用但初始为空。它只在 B-G 等 AI 场景中加入系统提示，用于高置信度术语纠错和风格适配，不得被模型用于补写原文没有的事实、观点、承诺、负责人或截止时间。以“称呼：”开头的行会保存在本机，但发送给模型前自动过滤。Mode A 保留原语言时完全绕过 AI，也不会发送个人背景；若给 Mode A 选择翻译，则仅发送转写文本，不携带个人背景。AI 鉴权失败或超时时使用原始识别文本；按 Esc 主动取消时不会注入任何文字。

## 安全说明

- 仓库和默认配置不包含任何 API Key。
- 密钥通过 pywin32 写入 Windows Credential Manager。
- 设置页面只读取“是否已配置”，不会回显密钥。
- 默认日志不记录 Authorization、音频、完整请求体或完整转写正文。
- 从旧版升级时会在用户配置旁生成备份，随后删除讯飞、美团和明文密钥字段，并迁移到 V5 场景配置。
- 个人背景保存在本机用户配置中；只有启用 AI 场景进行后处理时才发送给当前模型服务商，原样转写不会发送。

如果旧版本凭据曾提交到 Git 历史或公开仓库，删除当前文件不能使其失效，请在对应服务端轮换凭据。

## 测试与打包

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m PyInstaller spoken.spec --clean --noconfirm
```

完整测试矩阵、验收阈值和真实数据授权边界见 [TEST_PLAN.md](TEST_PLAN.md)。打包结果位于 `dist\Spoken\Spoken.exe`。
