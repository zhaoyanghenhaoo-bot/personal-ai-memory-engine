# Personal AI Memory Engine（PAME）

**Your memory. Your data. Any AI.**

### 让你的记忆跟随你使用的每一个 AI。

[English](README.md) · [零基础安装](docs/getting-started.zh-CN.md) · [ChatGPT 与 Dot 接入](docs/assistant-setup.zh-CN.md) · [版本说明](RELEASE.zh-CN.md)

`macOS` · `Python 3.9+` · `Local-first` · `MIT License`

今天，你在 ChatGPT 讨论一个长期项目；明天，你希望 Codex 继续推进；下个月，你可能换成另一个 AI 助手。

为什么每次换一个 AI，都要重新介绍自己、重新解释项目背景，甚至找不到过去的重要决定？

**PAME 是一个本地优先的个人 AI 长期记忆引擎。** 它帮助你将值得保留的对话、知识、决定、偏好和纠错整理为自己掌握的持久记忆，在获准且具备相应工具的 AI 助手之间共享。你可以只在本地使用，也可以连接自己的 Notion 工作区，让记忆不只存在于某一款 AI 的聊天框里。

## 你可以用它做什么？

| 核心能力 | 给使用者带来的价值 |
| --- | --- |
| 长期记忆 | 积累项目进展、个人背景、学习知识和重要经历，不必每次从头解释。 |
| 跨助手协作 | 在支持的接入方式下，让 ChatGPT、Dot、Codex 等助手使用同一记忆体系。 |
| 原文可追溯 | 从结论回到专题、原话、来源标识和可用的分支记录。 |
| 记忆可纠正 | 新事实更新当前记忆，已获准保留的原始证据和历史版本不被覆盖。 |
| 按价值保留 | 通过 P0/P1/P2 规则区分关键专题、重要内容与轻量摘要。 |
| 数据自主权 | Markdown、SQLite 及可选的用户自有 Notion；本地使用不需要 AI 订阅。 |
| 隐私控制 | 默认不启动监听；用户选择导入资料、授权会话和云端发布范围。 |

### 三个真实使用场景（示例）

- **长期项目：** 在助手 A 确定设计方案，在助手 B 检索相关决定和原文后继续工作，后续纠错与变更形成版本记录。
- **学习与生活：** 将长期学习计划、重要偏好和经过确认的事实保存在个人记忆库；需要时按主题检索，而不是让 AI 每次阅读所有聊天。
- **迁移与换模型：** 将支持格式的历史导出文件离线整理成可读档案，再让有权限的助手按需读取相关记忆。

以上是使用场景，不是自动跨账号采集承诺。助手是否能主动检索或归档，取决于用户授权、客户端工具及实际执行。

## 平台支持：本地引擎与记忆访问是两件事

**v1.0.0 的正式本地运行平台为 macOS。** 跨助手记忆共享不等于本地引擎已支持所有操作系统。

| 平台 | 本地 PAME 引擎 | 通过获准助手使用 Notion 记忆 |
| --- | --- | --- |
| macOS | 支持；主要测试平台 | 取决于宿主连接权限 |
| Windows | 暂不支持 | 若宿主支持相应连接，可以使用 |
| Linux | 部分基础模块可能运行，未正式验证 | 同上 |
| iPhone / iPad | 不在本地运行 | 若宿主支持相应连接，可以使用 |
| Android | 不在本地运行 | 同上 |
| Web 浏览器 | 不在浏览器内运行 | 同上 |

本地自动化使用 macOS 的 `launchd`、`kqueue` 和钥匙串，并依赖 POSIX `fcntl` 文件锁。CI 在 macOS 上使用 Python 3.12；软件声明最低 Python 3.9，建议新用户优先使用 Python 3.12。Windows、Linux 和容器部署仍在路线规划中。

## 整体架构：多个助手，一套记忆体系

```mermaid
flowchart TD
    A[ChatGPT / Dot] -->|获准的宿主连接| B[用户自己的 Notion]
    C[macOS Codex] -->|指定会话日志| D[PAME 本地引擎]
    E[Claude Code / 其他助手] -->|暂存审核或明确提交| D
    A -->|显式结构化提交备选| D
    D --> F[Markdown 原文及档案]
    D --> G[SQLite 索引与版本]
    D -->|可选发布| B
    B --> H[专题档案 / 可选 Memories]
    B --> I[Memory Registry]
    B --> J[Guide / Skill]
    B -.->|读取已授权记忆| A
```

**两条记忆路径：** 引擎管理的记录保存在本地并可选择发布到 Registry；获准助手也可在当前对话内直接写入自己工作区的 Notion 专题档案。直接写入 Notion 的记录目前不会自动镜像回本地。没有 Notion 工具时，使用显式结构化提交作为备选路径。同一事件保持一个内容主记录，不重复建立独立主档案。

## 选择适合你的开始方式

| 我想要… | 推荐方式 |
| --- | --- |
| 先体验，不连接云端 | 安装 → `pame setup` → 提交虚构示例 |
| 整理以前的聊天 | 纯本地历史导入，审核后再决定是否发布 |
| 让 ChatGPT / Dot 使用长期记忆 | 配置自己的 Notion → 生成 V4.0 指令 → 设置宿主连接与授权 |
| 让 Codex 自动归档指定会话 | 检查排除规则 → 授权单个日志 → 可选启动后台服务 |

没有编程经验？从[零基础安装与首次验收](docs/getting-started.zh-CN.md)开始。

## 一条记忆如何进入档案

```mermaid
flowchart LR
  A[明确选择的文件或单个会话日志] --> B[可见文字与来源标识]
  B --> C[排除规则与证据检查]
  C --> D[SQLite版本和本地原文]
  D --> E[Markdown索引]
  D --> F[可选的Notion Registry]
  F --> G[关联主记录的短摘要]
```

先查短记忆，再进入专题，必要时按来源ID核实原话。引擎管理的记录发布后以Registry为唯一内容主记录，本地保留原始证据。派生摘要应引用主记录ID、版本和哈希。发现本地或远端人工修改冲突时，先核实再继续。

## 快速安装

在 macOS 上使用 Python 3.9+（推荐 3.12）。运行期仅依赖标准库，构建时使用 setuptools。以下命令适用于已获准访问仓库的用户；公开后其他用户也可克隆。

```sh
git clone https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine.git
cd personal-ai-memory-engine
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pame setup
pame submit --file examples/capture_fictional_v1.json
pame submit --file examples/capture_fictional_v2.json
pame status
```

两个虚构样本演示同一条事实的纠正。再次提交v2会跳过重复内容。虚构记录与真实Markdown分开存储。初始化默认使用 `~/.pame`，不联网也不启动监听。安装本身可能需要联网下载构建依赖。自定义目录时先将环境变量 `PAME_HOME` 指向仓库外的新空目录，以后使用同一设置。

## 导入历史聊天

```sh
python examples/make_demo.py "$HOME/pame-demo.zip"
pame history "$HOME/pame-demo.zip"
```

将样本替换为支持的ChatGPT mapping JSON，或包含conversations JSON的ZIP。离线导入器在数据目录的history下独立保存台账、JSONL和Markdown，保留节点版本和分支，不自动上传。查看报告中的格式和附件缺口。超大JSON成员可能占用较多内存。

## 提交新的决定

参考examples里的JSON，设置新的稳定输入ID和消息ID，将fictional设为false，版本从1开始。保留来源会话、角色、完整原话、时间或null，以及已知父节点。更新时沿用输入ID并递增版本。纠错需要引用原句及被替代的事实ID。

```sh
pame submit --file decision.json
pame submit --file decision.json --archive-real
pame submit --file decision.json --archive-real --publish
```

三条命令分别用于预览真实资料、本地入库和同时发布到Notion。手动提交立即执行，断网后可用相同文件重试。后台重试队列处理会话日志事件。MCP可将同一结构放入structuredContent.memory_input。单条用户Markdown使用memory-meta围栏，元数据中用不含text的markdown_message对象替代messages，围栏后紧接原文。详见[输入解析器](memory_engine/capture_protocol.py)。

## 可选的Notion与助手接入

按[零基础 Notion 配置步骤](docs/getting-started.zh-CN.md#4-可选连接自己的-notion)创建自己的内部集成，授予读取、插入和更新权限，仅连接到一个专用空白父页面。准备工作区和父页面UUID。可通过密码管理器设置PAME_NOTION_TOKEN，或在macOS钥匙串访问中新建通用密码，服务名为 `PAME.Public.Notion`，账户为 `internal-integration`。后台服务请使用钥匙串。不要把令牌写入Git。

```sh
pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"
```

命令在指定父页下建立Registry、记忆入口和分类导航。分类页链接到Registry，可按Category筛选。命令还会重新生成带工作区链接的模板，定制前先备份。若远端创建回执不确定，请核实父页及本地navigation.json后再恢复，勿删除标记强制重建。首次配置新工作区仍需真实沙盒验证。

### 完整 V4.0 助手接入（ChatGPT 与 Dot）

初始化与 Notion 配置会在私人数据目录 `templates/v4/` 生成双语八份 V4.0 文件：操作指南、记忆技能、ChatGPT 自定义指令及 Dot 行为指令。阅读[完整接入教程](docs/assistant-setup.zh-CN.md)，发布两份参考页面，生成带真实页面链接的指令，并按意愿启用长期授权。已有数据目录也可执行 `pame templates` 刷新生成稿。该命令不安装连接器、不修改助手设置、不启动监听。

已授权且具备 Notion 工具的助手可在当前可访问对话内主动识别与归档；这不同于本地后台监听。直接写入的专题记忆在另行导入核验前仅存云端；原生 Memories 可选且不是 PAME 自动创建的。没有写入工具时可明确提交结构化输入。语音、自动调用依赖宿主，不保证挂断后触发或完整转写采集。含真实链接的生成文件请保持私有。

## 客户端与日常管理

| 客户端 | 可用方式 | 边界 |
| --- | --- | --- |
| macOS Codex | 固定一个JSONL日志，使用kqueue和可选登录服务 | 需要兼容的本地记录与文件权限 |
| ChatGPT、Dot | V4.0 对话内主动记忆（需获准 Notion 工具），或明确 JSON/MCP 提交 | 依赖宿主；无后台监听及直接写入记录的自动本地镜像 |
| Claude Code | 固定会话文件或显式Hook输入 | 仅暂存，不安装Hook |
| Claude桌面及其他客户端 | 显式结构化文件 | 不读取账号全部历史 |

```sh
pame authorize --thread "$THREAD_ID" --journal "$JOURNAL"
pame sync
pame install
pame start
pame status
pame recent
pame pending
pame pause
pame resume
pame stop
pame uninstall
```

授权会从指定日志开头读取已有记录。完成Notion配置后，可在authorize命令追加 `--publish` 允许发布。停止时用sync单次同步，运行时由服务处理新增事件。保持虚拟环境路径不变。每个macOS用户支持一个公开版服务。

使用 `pame whitelist list` 检查范围，使用 `pame whitelist disable-current` 或 `pame whitelist enable-current` 关闭或恢复固定会话。暂停和停止保留数据，恢复后会补读。排除故障后才使用 `pame retry`。卸载服务后可运行 `python -m pip uninstall personal-ai-memory-engine` 移除程序，数据仍保留，请单独备份。

Claude Code需要在数据目录的 `02-Processed/runtime-v1/settings.json` 中为claude_sessions添加明确会话ID，对应对象包含enabled为true和精确path。运行 `pame capture-claude --session-id ID --path FILE`，或将兼容的Hook输入传给 `pame hook-claude` 的标准输入。审核暂存结果后再提交。

## 隐私、规则和限制

采集前编辑policy.json。priority_people与priority_projects按文字匹配P0，不据此确认身份。P0保留可见上下文，P1侧重项目依据，P2采用带标记的摘录。default_priority控制未指定的级别。可从七类内置键选择导航分类。exclude_terms拦截命中的归档输入，无法清除原始日志、私人暂存或独立历史导入器中的资料，导入前请自行筛选。

图片转写与历史AI解释分开输入，未审核的图片引用暂缓。没有内置OCR、完整语音录制、持续语音采集或自动语义模型。助手参与文字化或语义整理时，能力和数据处理仍由其宿主决定。当前发行源码的图像规则含特定领域的默认排除项，使用前请检查 `memory_engine/image_memory_policy.json` 及实际导入行为。凭证识别可能漏检。本地文件未加密，建议启用磁盘加密并保护备份。发布会将允许的内容发往Notion。程序没有运行遥测，不需要AI订阅。

**队列为什么停止？** 检查权限和远端人工修改。写入结果不确定时先核实再重试。**为何缺少某条消息？** 检查白名单、日志格式和未写完的行。未提供的时间和分支保持未知。

## 路线图

| 计划版本 | 方向 |
| --- | --- |
| v1.0.0 | macOS 首版；完善文档、V4.0 助手接入和新 Notion 工作区验收 |
| v1.1.0 | Windows：服务、文件监听、凭证及锁的替代实现和验证 |
| v1.2.0 | Linux 与 Docker：本地运行、容器部署及权限隔离 |
| v1.3.0 | 更友好的本地管理界面、配置及诊断体验 |
| v2.0.0 | 多设备同步、冲突处理与更完整的跨平台自动化 |

这是拟议路线，而非发布时间承诺；优先级会根据实际测试和社区需求调整。后续仍需完善英文输出标签、附件支持及用户可控的同步路径。

## 参与项目

如果 PAME 对你有帮助，欢迎 Star、提交 Issue 或参与贡献。反馈时请提供版本、操作系统、脱敏的错误信息和最小可复现示例，不上传任何私人记忆、Token 或真实工作区配置。详见[贡献指南](CONTRIBUTING.md)。

采用 MIT 许可；授权范围以[许可证](LICENSE)和[来源说明](NOTICE.md)为准。ChatGPT、Codex、Dot、Claude 与 Notion 的名称仅用于说明兼容路径，不代表官方合作或背书。
