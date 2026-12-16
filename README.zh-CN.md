# Personal AI Memory Engine（PAME）

**Your memory. Your data. Any AI.**

[English](README.md) · [版本说明](RELEASE.md) · [贡献指南](CONTRIBUTING.md)

把不同助手里的决定和原话保存在自己控制的目录中。改正一条事实时，旧版本仍能查到。需要核实某次讨论时，可以从专题一路追溯到消息和分支。

## 工作流程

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

在macOS上使用Python 3.9以上版本，进入新克隆的仓库。运行期只依赖标准库，构建时使用setuptools。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pame setup
pame submit --file examples/capture_fictional_v1.json
pame submit --file examples/capture_fictional_v2.json
pame status
```

两个虚构样本演示同一条事实的纠正。再次提交v2会跳过重复内容。虚构记录与真实Markdown分开存储。初始化默认使用 `~/.pame`，不联网也不启动监听。自定义目录时先将环境变量 `PAME_HOME` 指向仓库外的新空目录，以后使用同一设置。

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

创建自己的内部集成，授予读取、插入和更新权限，仅连接到一个专用空白父页面。准备工作区和父页面UUID。可通过密码管理器设置PAME_NOTION_TOKEN，或在macOS钥匙串访问中新建通用密码，服务名为 `PAME.Public.Notion`，账户为 `internal-integration`。后台服务请使用钥匙串。不要把令牌写入Git。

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

图片转写与历史AI解释分开输入，未审核的图片引用暂缓。没有内置OCR、完整语音录制、持续语音采集或自动语义模型。凭证识别可能漏检。本地文件未加密，建议启用磁盘加密并保护备份。发布会将允许的内容发往Notion。程序没有运行遥测，不需要AI订阅。

**队列为什么停止？** 检查权限和远端人工修改。写入结果不确定时先核实再重试。**为何缺少某条消息？** 检查白名单、日志格式和未写完的行。未提供的时间和分支保持未知。

主要验证平台为macOS。Linux尚未验证且没有本项目的launchd流程。Windows缺少所需POSIX锁，当前不支持。后续计划包括Notion沙盒测试、英文输出、其他系统的事件监听和附件支持。

采用MIT许可。详见[许可证](LICENSE)和[来源说明](NOTICE.md)。
