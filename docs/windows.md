# Windows 首次配置

1. **准备程序和机器人。** 在 QQ 开放平台为小D开启群 @ 事件、主动群消息、Markdown 和详情链接所需的域名权限，让小D加入项目内部群。安装 Python 3.10+ 和 Hermes。在 Hermes 的 QQ 适配器中配置小D的 `QQ_APP_ID`、`QQ_CLIENT_SECRET`。测试与生产要使用对应环境下同一个应用的身份。
2. **安装服务与插件。** 在仓库根目录的 PowerShell 中执行以下命令。使用自定义 Hermes 配置目录时，将复制目标改成实际网关对应的配置目录。

   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install .
   $plugins = Join-Path $env:USERPROFILE '.hermes\plugins'
   New-Item -ItemType Directory -Force $plugins | Out-Null
   Copy-Item .\hermes_plugin (Join-Path $plugins 'orion-bind') -Recurse
   hermes plugins enable orion-bind
   ```

3. **取得群 OpenID。** 重启 Hermes 网关。让有权使用插件命令的管理员在目标群 @ 小D，发送 `/orion-group`。回复中的值取自这条群事件的群身份。也可由管理员在已验证的 QQ 入群或群 @ 事件中读取 `d.group_openid`。把它填入三个进程的 `ORION_INTERNAL_GROUP`。在 Hermes 的群准入设置中允许这个群，若启用了命令权限控制，让成员能够运行 `/orion-bind`。
4. **填写三处配置。** 用密码管理器生成两份独立的高强度随机密钥，各至少 32 字符。下表中的地址仅作示例，替换为各进程实际能访问的地址。通过服务管理器设置持久环境变量，重新启动进程使配置生效。开发 shell 的 `$env:变量名` 仅对该 shell 和它的子进程有效。

   | 进程 | 填写内容 |
   | --- | --- |
   | Orion 后端 | 部署方先应用配套的 QQ 投递和绑定表。设置 `ORION_QQ_ENABLED=true`、群、`ORION_QQ_WEBHOOK_SECRET`、`ORION_QQ_CALLBACK_SECRET`、`ORION_QQ_WEBHOOK_URL=https://notify.example.invalid/webhooks/orion-task`、`ORION_QQ_FRONTEND_URL=https://work.example.invalid/orion` |
   | 通知服务 | 群、同一份 webhook 密钥、小D的 App ID 与 Secret。将 `ORION_RECEIPTS_DB` 设为服务账号可写的持久文件，例如 `C:\ProgramData\OrionNotifier\receipts.sqlite3`，先创建父目录。在服务所在目录运行 `.\.venv\Scripts\orion-qq-notifier.exe`。同机可用回环地址，异机为该监听端口配置 HTTPS 代理 |
   | Hermes 网关 | 群、小D的 App ID 与 Secret、同一份回调密钥，以及 `ORION_BIND_URL=https://work.example.invalid/orionrest/integration/qq/events`。根据实际部署填写后端代理前缀 |

5. **绑定成员。** 执行人登录 Orion，在项目详情的「项目信息 → QQ 群通知」生成一次性码，复制完整指令，在五分钟内在目标群 @ 小D并粘贴发送。收到「绑定成功」后，在 Orion 点「检查绑定状态」。每位执行人使用自己的账号和 QQ 完成一次。
6. **验收主动派工。** 先完成绑定，另选一个群里无人发言的时段，PM 在 Orion 向该执行人派发一条带截止时间的测试任务。记录事件 ID，刷新「最近投递」，确认显示「QQ 已发送」。在手机上核对群里只有一条消息、@ 标签点开是本人、手机收到提醒，详情链接登录后能打开对应任务。若显示「结果待核查」，按事件 ID 核对回执和群消息后再处理。

关闭 `ORION_QQ_ENABLED` 并重启 Orion 可让后续通知回到既有邮件渠道。保留原回执库以便核查在途事件。
