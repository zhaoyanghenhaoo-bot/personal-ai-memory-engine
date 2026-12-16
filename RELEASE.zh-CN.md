# PAME v1.0.0｜首个 macOS 发行版

[English](RELEASE.md) · [项目首页](README.zh-CN.md) · [零基础安装](docs/getting-started.zh-CN.md)

**Your memory. Your data. Any AI.**

PAME 将值得保留的 AI 对话、项目决定和纠错整理为用户自己控制的长期记忆。首版提供本地引擎及可选 Notion 集成，并通过 V4.0 通用规范支持具备授权工具的助手接入。

## 本版功能

- 本地 Markdown 原文档案与 SQLite 索引、版本、去重及纠错证据。
- 支持的历史聊天导出离线导入，保留可用节点和分支。
- 结构化提交、可选 Notion Registry 发布、分类索引及增量处理。
- macOS 单会话 Codex 日志监听、白名单和可选登录服务；默认关闭。
- Claude Code 明确会话/Hook 输入暂存适配器及其他助手的显式提交。
- 中英文 V4.0 操作指南、记忆技能、ChatGPT 指令与 Dot 指令；`pame templates` 自动生成用户自己的链接及可选长期授权文本。
- 双语首页、零基础安装、Notion 配置和助手接入教程。

## 兼容性与已知限制

正式本地运行平台为 macOS；最低声明 Python 3.9，推荐 Python 3.12（CI 使用版本）。Windows 不支持，Linux 未验证。手机/平板/Web 可以通过具备相应授权工具的助手使用 Notion 记忆，不是本地运行引擎。

全新真实 Notion 工作区的联网部署闭环尚待验证；助手内主动归档依赖宿主实际能力及用户授权。助手直接写入 Notion 的记录不会自动镜像到本地；不包含完整语音自动采集或内置 OCR。排除规则与凭证检测有局限，本地文件未独立加密。参见 README 的隐私说明。

本地使用无需云账户或 AI 订阅。构建安装可能联网。建议独立创建私人目录，不要将真实数据或配置存入源码仓库。现有个人部署使用独立环境，避免影响运行中的服务。

## 开始使用

从最终审核通过的 v1.0.0 标签下载或克隆代码，按[安装教程](docs/getting-started.zh-CN.md)运行 `pame setup`，再用虚构示例验证。完成后选择纯本地、Notion 共享或指定 Codex 会话归档路径。

MIT；见 [LICENSE](LICENSE) 和 [NOTICE](NOTICE.md)。欢迎提供脱敏反馈。
