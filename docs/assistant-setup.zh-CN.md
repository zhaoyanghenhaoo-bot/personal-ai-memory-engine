# ChatGPT 与 Dot 接入 PAME V4.0

[English](assistant-setup.md) · [项目首页](../README.zh-CN.md) · [零基础安装与 Notion 配置](getting-started.zh-CN.md)

这是对话内主动记忆流程，不是全账号聊天采集器。通过自己授权的 Notion 连接和页面保存，或明确提交给 PAME。安装软件本身不能授予连接权限或启用助手的主动归档。

## 1. 初始化

按[零基础安装教程](getting-started.zh-CN.md)安装并运行 `pame setup`。已有数据目录时继续使用原来的 `PAME_HOME` / `--root`。运行 `pame templates` 可重新生成 `templates/v4/en` 和 `templates/v4/zh-CN` 下的双语文件：操作指南、记忆技能、ChatGPT 自定义指令、Dot 行为指令，共八份。生成文件保存在私人数据目录，刷新会替换生成稿；自行定制前另存私人副本。写入真实 ID 后不能提交 Git。通用模板源码在 `memory_engine/template_assets/`。

## 2. 配置 Notion 并选择归档路径

按[Notion 配置教程](getting-started.zh-CN.md#4-可选连接自己的-notion)在自己的工作区建立专用父页、内部集成和凭证。`pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"` 创建 Registry、记忆总索引、分类导航，并刷新带对应链接的模板。首版仍未在全新真实 Notion 工作区完成联网部署验证，本地安装成功不代表云端可用。

助手直接写入时，在授权的索引/分类下使用独立专题记录；若存在用户指定且可访问的原生 Memories，可保存简明事实，PAME 不自动创建原生 Memories。引擎管理记录则通过结构化提交及可选 Registry 发布。不要手工修改引擎管理的 Registry 行或建立第二主记录。助手直接写入的云端内容在明确传递并核验前不会自动镜像到本地。

在自己的 Notion 创建两个普通页面：Agent Operating Guide 和 Personal Memory Skill，分别粘贴生成的指南与技能正文。也可以让已授权的 Notion 助手按正文创建并核对目标。普通页面不等于已注册的原生 Skill；宿主支持 Skill 时可自行配置，其他情况按普通指令页面读取。不要把集成 Token 发给助手；使用宿主支持的独立 Notion 连接，仅授权所需页面。

复制两个新页面链接，替换以下引号中的提示值，在终端生成带真实链接的启动指令：

```sh
GUIDE_PAGE_URL='粘贴自己的操作指南链接'
SKILL_PAGE_URL='粘贴自己的记忆技能链接'
pame templates --guide-page "$GUIDE_PAGE_URL" --skill-page "$SKILL_PAGE_URL"
```

命令只在本地记录指定页面 ID，不创建或远程验证这两个页面；请确认它们属于自己的工作区。如需刷新指南和技能中的自引用，可复制新版正文。明确同意长期授权后，可运行 `pame templates --enable-capture`（也可和两个页面参数一起使用），生成含长期授权的指令。仅在接受授权范围时粘贴。运行命令本身不修改助手设置，也不启动后台监听。

## 3. ChatGPT 接入

打开设置 → 个性化 → 自定义指令（实际界面名称可能不同），粘贴生成的 ChatGPT Instructions，保留其他个人偏好。若遇长度限制，优先保留真实 Guide/Skill 链接、授权句和工具边界，让助手读取完整页面。若账号支持，连接 Notion。在新对话让助手实际读取指南和 Skill，核对记忆索引；不要把口头承诺当作工具执行结果。

## 4. Dot 接入

若账号可使用 Dot，进入它的自定义/行为设置，粘贴生成的 Dot Instructions。使用宿主支持的 Notion 连接，验证能否读取同一指南并写入获准目标。文字、语音、转写与工具能力取决于宿主。通话中若工具支持，可保存可访问的确认事实；通话结束后只有实际取得相关转写且发生触发时才能处理。PAME 不实现持续录音或保证挂断后自动回调。

## 5. 一次实际验收

启用长期授权后，在对话中说一句明确标记为虚构的长期测试事实，例如「虚构 PAME 测试：示例项目采用蓝色标签」。随后询问在此条检查消息前是否已保存，要求本次只检查不补写；打开 Notion 链接并让另一个获准助手检索。虚构记录与真实档案隔离。验证语音时使用另一条无敏感内容的虚构事实，核对能否写入及是否具有实际转写证据。未自动写入时使用明确提交路径，不代表后台采集已实现。不必反复验收。

## 6. 显式提交备选路径

让助手按 Skill 和仓库示例整理私下交付的 0.4 JSON，保存在源码仓库之外。`pame submit --file record.json` 预览真实数据，加 `--archive-real` 本地归档，获准且配置 Notion 后可加 `--publish` 发布。保持唯一内容主记录，不将已直接保存的 Notion 事实重复建成独立主档案。并非所有 ChatGPT/Dot 宿主都能直接调用本机终端。

撤销长期授权时，用默认未启用的生成指令替换已启用版本，并要求助手停止主动保存；必要时限制或移除 Notion 连接。此操作不会删除已保存内容或影响独立的 Codex 后台服务。对已授权监听使用 `pame pause` 或 `pame stop`。
