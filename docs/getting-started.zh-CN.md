# PAME 零基础安装与首次使用（macOS）

[English](getting-started.md) · [返回首页](../README.zh-CN.md) · [V4.0 助手接入](assistant-setup.zh-CN.md)

你不需要先学会编程。这个教程先用虚构数据建立一个完全本地的记忆库，然后再按需连接 Notion 和 AI 助手。首版正式支持 macOS；Windows、Linux 暂不建议按本教程部署。

## 1. 安装 Python，打开终端，获取源码

1. 前往 [Python 官方 macOS 下载页](https://www.python.org/downloads/macos/)，选择 Python 3.12 系列适合你 Mac 的安装包，下载后打开 `.pkg` 按提示安装。本项目最低声明 Python 3.9，推荐 3.12 与当前 CI 一致。
2. 按 `Command + 空格` 搜索「终端」或 `Terminal`，打开。每次复制命令，按回车执行；不需要复制代码框的边界。
3. 在终端运行 `python3 --version`，确认显示 Python 3.9 或更高。若刚安装仍找不到，重新打开终端并检查 Python 官方安装说明。
4. 打开 [PAME 仓库](https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine)。选择 `Code → Download ZIP` 下载源码，解压到「下载」或自己建立的代码目录。发布前的私有预览仅限获准账号。或使用下方 Git 方式（若系统提示安装 Command Line Tools，按提示操作）：

```sh
cd "$HOME/Downloads"
git clone https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine.git
cd personal-ai-memory-engine
```

ZIP 用户无需执行 `git clone`。在终端输入 `cd `（末尾有空格），将解压后的源码文件夹拖进终端，按回车。可用 `ls` 检查是否有 `pyproject.toml` 和 `README.md`。后续所有示例命令均从这个源码目录执行。

参考：[GitHub 官方下载说明](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-files-from-github)。

## 2. 安装 PAME，建立自己的私人记忆库

逐行运行：

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pame setup
pame status
```

- `.venv` 是这个项目独立的 Python 环境，不需要 `sudo` 或改动其他软件。安装可能需要联网获取构建依赖。
- `pame setup` 在 `~/.pame` 创建默认私人数据目录，生成索引、配置与双语模板；不自动连接 Notion，不启动监听，也不导入你的任何聊天。
- `pame status` 在未授权会话时可显示本地记录统计和监听未配置状态，这不是故障。

如需自定义数据目录，请在首次 setup 前设置一个**源码仓库之外的全新空目录**：

```sh
export PAME_HOME="$HOME/PAME-private-data"
pame setup
```

后续每次使用同一目录，继续设置同一个 `PAME_HOME`，或将 `--root` 放在子命令之前（如 `pame --root "$HOME/PAME-private-data" status`）。不要把私人数据目录设在 Git 仓库内，也不要把示例文件改成真实个人数据后提交到 Git。

在 Finder 中按 `Command + Shift + G` 输入 `~/.pame`（自定义目录则输入对应路径）即可查看。数据目录包括 `01-Raw`、`02-Processed`、`03-Memory`、`04-Index`、`05-Reports`、`templates`。原文和索引分别存放；不同导入方式的详细文件位置见实际报告和目录内容。

## 3. 保存第一条记忆、验证更新及重复提交

不需要真实聊天记录，先运行仓库自带的虚构示例：

```sh
pame submit --file examples/capture_fictional_v1.json
pame submit --file examples/capture_fictional_v2.json
pame submit --file examples/capture_fictional_v2.json
pame status
```

第一条创建虚构记录，第二条演示事实纠正，第三条演示相同版本不会重复入库。检查返回的状态及本地统计；虚构样本与真实 Markdown 档案隔离。可以直接查看两个示例 JSON，理解来源、角色、原文、版本和更正依据。成功后你已具备纯本地记忆库，无需 Notion 账号，也无需 AI 订阅。

**只想离线使用？可以到这里为止。** 需要迁移旧对话时参考[首页历史导入](../README.zh-CN.md#导入历史聊天)，先用虚构导出测试，再选择真实导出文件。历史导入不会自动上传，独立导入器不等同于实时排除过滤；先自行筛选资料。

## 4. 可选：连接自己的 Notion

如果你希望不同 AI 使用同一个记忆中心，请使用自己的 Notion 工作区。首版已有初始化实现，但尚未完成全新真实工作区的联网部署闭环验收；建议先使用独立的空白父页，避免影响现有资料。

### 4.1 创建专用父页面和内部集成

- 在自己的 Notion 中新建一个私有空白页面，例如 `PAME Memory`，不要公开分享。复制页面链接。
- 进入 [Notion 官方内部集成说明](https://www.notion.com/help/create-integrations-with-the-notion-api) 所指向的开发者管理入口，创建内部集成（internal connection / integration），选择自己的工作区，并授予读取、插入及更新内容的必要权限。
- 在刚创建的父页面菜单中添加该集成的连接，使其获得页面访问权限。集成创建成功并不等于已经能读取页面。
- 复制 Token，存入 macOS「钥匙串访问」的新通用密码项：服务/项目名称 `PAME.Public.Notion`，账户 `internal-integration`，密码为 Token。使用后台服务时采用该方式。不要截图、发给 AI 或保存至 Git。如果系统版本的钥匙串 UI 不同，请参考 macOS 凭证管理说明；也可从受信密码管理器向本地进程提供 `PAME_NOTION_TOKEN` 环境变量。

### 4.2 获取工作区 ID 和父页 ID

父页链接包含一个页面 UUID。PAME 可从包含 UUID 的 Notion 链接提取 ID；使用页面自身链接，不要使用带其他数据库视图 ID 的复杂链接。

工作区 ID 不等同于页面或集成 ID。以下命令使用已存入钥匙串的 Token 调用当前发行源码使用的 Notion API 版本，只输出工作区 ID，不输出 Token。先确认你已激活 `.venv`：

```sh
WORKSPACE_ID=$(python - <<'PYTHON'
import json, os, subprocess, urllib.request
token = os.environ.get('PAME_NOTION_TOKEN') or subprocess.check_output(
    ['security', 'find-generic-password', '-s', 'PAME.Public.Notion',
     '-a', 'internal-integration', '-w'], text=True).strip()
request = urllib.request.Request('https://api.notion.com/v1/users/me', headers={
    'Authorization': 'Bearer ' + token, 'Notion-Version': '2026-12-01'})
with urllib.request.urlopen(request, timeout=30) as response:
    print(json.load(response)['bot']['workspace_id'])
PYTHON
)
```

如果失败，检查集成类型、Token、权限与 API 回执；不要猜 ID 或使用其他人的工作区。API 版本随引擎实现变化；升级后以当前源码和官方 API 文档为准。

再运行（将引号内的提示文字替换为你刚复制的真实父页面链接）：

```sh
PARENT_ID='粘贴自己的 Notion 父页面链接'
pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"
```

成功后打开自己的 Notion 父页，核对 Personal Memory Registry、PAME Memory Index 及分类导航是否生成。此命令还会刷新本地带链接的模板。若失败且疑似已经创建了页面，先检查实际父页和私人目录中的 `navigation.json`，不要删除状态标记并盲目重试。

### 4.3 了解两条记忆路径

| 路径 | 保存位置 | 适合场景 |
| --- | --- | --- |
| PAME 引擎管理 | 本地 Markdown / SQLite，按授权发布 Registry | 历史迁移后的明确输入、版本化记录、Codex 归档 |
| 助手直接写入 | 用户 Notion 的获准专题页；可选已存在的 Memories | 日常对话中主动保存长期信息 |

原生 Memories 不由 PAME 自动创建。助手直写内容目前不会自动同步回本地；不要把同一事件以两个独立主记录重复保存。

## 5. 接入 ChatGPT、Dot 和 V4.0 主动记忆

继续阅读[完整助手接入教程](assistant-setup.zh-CN.md)。最短路径如下：

1. 在已激活虚拟环境的终端执行 `pame templates`。找到 `templates/v4/zh-CN` 内的四份中文文件（英文在 `en`）。
2. 在自己的 Notion 新建 Agent Operating Guide 和 Personal Memory Skill 两个页面，将生成正文分别粘贴进去。普通参考页面不等于原生 Skill 注册；若宿主支持 Skill，可另行配置。
3. 复制两页的实际链接，替换下面的提示值：

```sh
GUIDE_PAGE_URL='粘贴自己的操作指南链接'
SKILL_PAGE_URL='粘贴自己的记忆技能链接'
pame templates --guide-page "$GUIDE_PAGE_URL" --skill-page "$SKILL_PAGE_URL"
```

4. 如果同意在当前可访问的对话内长期主动保存获准记忆，执行 `pame templates --enable-capture` 重新生成含授权的指令。该命令只生成文件，不自动修改 AI 设置或启用后台服务。
5. 在支持相应能力的 ChatGPT 自定义指令或 Dot 行为设置中粘贴生成指令，并通过该宿主自己的 Notion 连接授予必要页面权限。不要将 Token 发给助手。
6. 进行一次虚构事实保存、Notion 页面读回和第二个获准助手检索的测试。只读取实际结果，不用事后补写冒充自动触发。语音需单独确认宿主实际能够访问的转写或事实。

如果客户端没有 Notion 写入工具，请让助手生成结构化 JSON 文件，保存在私人数据目录，使用[显式提交](../README.zh-CN.md#提交新的决定)路径。工具不可用时不承诺主动保存；手机端或网页端访问 Notion 同样取决于宿主实际权限和功能。

## 6. 可选：授权一个 Codex 会话的后台归档

默认不监听任何会话。先在私人 `policy.json` 中编辑重点人物、项目及排除词，阅读[隐私与限制](../README.zh-CN.md#隐私规则和限制)。当前排除规则不保证从原始日志、暂存或独立历史导入器中清除资料。

选择一个你拥有且明确允许归档的 Codex 本地 JSONL 会话日志，确认兼容格式和真实会话 ID。授权会读取该日志内**已有和新增**记录。如果只想从现在开始，先确认输入范围；不要授权包含不希望保存的历史的日志。

```sh
pame authorize --thread "$THREAD_ID" --journal "$JOURNAL"
pame sync
pame status
```

这里的两个环境变量需由你填写为实际会话 ID 和精确日志路径；不需要扫描整个账户。只有你已经完成 Notion 配置且同意发布时，才在 `authorize` 后附加 `--publish`。确认单次归档和状态后，可选安装登录服务：

```sh
pame install
pame start
pame status
```

若文件访问受 macOS 隐私设置限制，先确认实际 Python 解释器和所需目录。优先将数据放在可访问的私人目录；只有必要且你理解权限范围时才为对应解释器配置系统权限，不要给所有程序授予完全磁盘访问。保持安装用的虚拟环境路径不变。

## 7. 日常维护、暂停、备份与卸载

| 命令 | 用途 |
| --- | --- |
| `pame status` | 查看状态及统计 |
| `pame recent` / `pame pending` | 查看近期处理及待同步项 |
| `pame whitelist list` | 查看已授权的固定会话 |
| `pame pause` / `pame resume` | 暂停或恢复独立后台监听 |
| `pame stop` | 停止服务，保留已有数据 |
| `pame retry` | 解决故障后再重试，不用于盲目覆盖冲突 |
| `pame uninstall` | 移除后台服务（不删除数据） |

再次打开终端时，进入原源码目录并运行 `source .venv/bin/activate`；如果设置了自定义 `PAME_HOME`，恢复同一设置。备份完整私人数据目录至自己控制的受保护存储。当前本地文件未独立加密，推荐启用 FileVault 等磁盘保护；不要把数据目录、真实模板、日志或 Token 提交 Git。

卸载软件前先停止并移除已安装的服务，之后运行 `python -m pip uninstall personal-ai-memory-engine`。私人记忆不会因此删除；如需移除它们，应自行确认备份及本地和 Notion 副本。

**常见问题：** `pame: command not found` 通常先检查是否激活原虚拟环境及安装是否成功；Notion 404 或权限错误先检查集成是否连接父页；同一日志重复记录或队列阻塞，先核对状态和来源，不直接删除数据库。Windows/Linux 暂无正式安装承诺。
