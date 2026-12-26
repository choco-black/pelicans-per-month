# 复制以下整段给本地 Agent

会使用现有模型服务，允许多轮生成和返工，可能消耗较多额度。此提示词授权向公开仓库创建一份投稿 PR。若只想试跑，把末尾发布步骤改成“仅本地交付，不推送”。

```text
请代我完成 PPM v1 投稿。只使用当前已授权的模型、客户端与额度，禁止另购服务或发送凭据。你负责协调，另开一个隔离的施工会话完成作品。全程禁止抄其他模型的答案，禁止阅读既有投稿。Windows 环境可将下文 python3 替换为 python。

准备阶段：检查 Python 3.11+、Git、gh auth status。用 gh api user --jq .login 取本人登录名并转小写。在临时目录 git clone --branch submissions https://github.com/klarkxy/pelicans-per-month.git，阅读 SPEC.md 和 CONTRIBUTING.md。将 prompt.txt、TASK.md、acceptance.py、ppm.py 复制到独立空目录作为施工包。确认确切模型、客户端版本（metadata.json 的 version 字段）和思考档；其中 model 必须尽量对齐上游 Fei-Craft/real-api-pricing 的 data/adopted.csv 中 served_model 列（例如 claude-opus-5.5、gemini-4-neon、gpt-5.6-luna、deepseek-v4-pro），避免同一模型因 ID 变体分裂而无法聚合，上游尚未收录时再用服务实际返回的小写规范 ID。使用现有本地客户端的真实 CLI 或 SDK，不猜命令参数。提前判断如何读取该独立会话的最终累计 usage；不能读全仍可参展，未知填 null。

施工阶段：记录 UTC 开始时间 YYYYMMDDTHHMMSSZ 和单调时钟，启动一个独立会话，交付 prompt.txt 原文并告知施工包位置。计量从首次读取任务开始。允许阅读全部标准和用例、查资料、写生成器、使用浏览器和本地工具、自测、调试、推倒重来。始终用同一模型配置，禁止从多个独立尝试中只挑最省的。执行 python3 acceptance.py pelican.html，读取失败原因并自主决定返工，争取全过。禁止修改测试、隐藏替身、伪造结果或让人代改。达到用户预算或无法继续时也保留最终成品。最终交付和最后一次自测后停表。不得将协调会话、安装、打包或 PR 操作计入施工。不能独立启动时请直接说明原因，不冒充已隔离测试。

核算阶段：从整个施工会话汇总普通输入、缓存读取、缓存写入（5 分钟缓存写）和含推理的输出及总毫秒数。必须包含读题、规划、工具上下文、调试、失败输出和全部返工。逐调用去重累加，只有累计值时取最终累计，不能反复相加。输入已含缓存时扣掉已含部分，推理已含在输出时不重复加。任意一轮缺一项或无法分离其他缓存写时长（如 Anthropic 1h 写）则对应项记 null；不要把不可知的用量填零。不得提交聊天日志、密钥或截图。

投稿阶段：在原仓库从 origin/submissions 新建 pelican/<login>-<UTC> 分支。在 submissions/<login>_<UTC>/ 内保存最终 pelican.html，并按 CONTRIBUTING.md 创建 metadata.json（"spec": "v1"，"version" 为客户端版本，"model" 对齐上游 served_model）。使用仓库原版验证器复测。结构化验收未全过、计量不全仍可投稿，只做展出。python3 ppm.py 必须成功；不符合文件格式或有安全风险则停止，不得绕过检查。执行 python3 check_submission.py --draft 本次目录，首行是标题，余下是正文。将 Method 换成真实调用方式、调试轮次和计时范围，Usage 换成用量归一方法和缺项说明，各一行（替换所有尖括号占位符）。确认未抄袭及计量真实才勾选 Original work（[x] 或 [X] 均可）。正文保存到仓库外。

发布阶段：仅暂存本次两个文件，核对 git diff --cached，再提交。用本人 fork 作为 publish 远端，无 fork 时 gh repo fork klarkxy/pelicans-per-month --clone=false --remote=false。若账号是 klarkxy，可直接用原仓库为 publish。确认远端准确，git push -u publish 当前分支，不用 force。用 gh pr create --repo klarkxy/pelicans-per-month --base submissions --head <login>:<分支> --title <生成的完整标题> --body-file <临时正文文件>，同仓分支的 head 仅用分支名。用 gh pr view 确认目标和链接。CI 会按 main 最新规则校验并自动合入，不手工合并。遇阻时保留文件，先检查已有 PR 再决定是否重试。最终报告作品路径、PR 链接、用例通过数、失败原因、施工耗时和四项用量。不得声称通过即上榜。
```
