# Spoken V4 迭代状态

最后更新：2026-08-20

## 已完成

- 默认 ASR 切换为 Windows Speech。
- 删除讯飞、美团实现、配置、托盘入口和测试。
- 新增 `QwenRealtimeEngine`、纯协议解析层、会话结束等待和有界音频队列。
- 新增 ASR provider 服务，支持 Qwen 启动失败后自动降级 Windows 和冷却重试。
- 默认配置已清除全部云端凭据；旧配置会备份并迁移到 V4。
- 新增 Windows Credential Manager 密钥存储。
- AI 支持 Base URL、模型、超时和流式开关，密钥由凭据服务注入。
- 新增 Fluent 2 设置中心：总览、通用、ASR、AI/模式、外观、诊断。
- 托盘入口简化为模式、设置、暂停、日志和退出。
- 浮窗切换为外部 HTML，并增加停止、取消和设置按钮。
- 新增标准 `pyproject.toml`、UI 打包资源和 V4 自动化测试。
- 修复 Windows 11 上 `RegisterHotKey` 注册成功但消息不送达的问题，改为保留组合并由非拦截式 `WH_KEYBOARD_LL` 钩子触发。
- Qwen 在后台预连接，录音热键命中后只打开麦克风，缩短首次可用延迟。
- 新增无音频的应用录音生命周期集成测试与完整 `TEST_PLAN.md`。
- 将 A-F 从编辑动作重构为场景模式：原声直出、日常聊天、工作沟通、AI 指令、文档写作、英文翻译。

## 发布前仍需完成的实机验收

- 使用真实 DashScope Key 验证 Qwen partial/final、多段 VAD、`session.finish` 和断网降级。
- 在 Windows 11 上验证 Windows Speech 权限、麦克风占用和连续 100 次录音。
- 验证 VS Code、Edge、记事本、飞书等窗口的中文注入。
- 验证多显示器、不同 DPI、任务栏位置和全屏窗口的浮窗布局。
- 完成 PyInstaller onedir 产物启动、升级迁移和安装器检查。

## 安全提醒

历史版本中曾出现过提交到仓库的服务凭据。当前工作树已移除这些值，但 Git 历史不会自动清除；相关凭据必须在服务端轮换。
