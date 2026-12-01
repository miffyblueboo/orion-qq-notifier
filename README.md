# Orion QQ Notifier

让派工系统主动向一个配置好的 QQ 群发送通知。成员可以在群里绑定账号，随后直接收到包含任务、截止日期和详情链接的 Markdown 消息。发送过程调用 QQ 官方机器人 API，无需有人先在群里说话。

项目包括一个 Python webhook 服务和一个 Hermes 群成员绑定插件。接入方负责业务触发、收件人选择、一次性绑定码、事务提交和邮件回退。服务负责验签、核对目标群和保存投递回执。它也可以接入实现同一协议的其他系统。

## 安装

需要 Python 3.10 或更新版本，以及已开通群消息、主动发送和 Markdown 能力的 QQ 机器人。克隆项目后执行以下命令。Windows 部署与首次验收见 [Windows 配置指南](docs/windows.md)。

```shell
python -m venv .venv
. .venv/bin/activate
python -m pip install .
```

启动服务前，给运行进程配置环境变量。

| 变量 | 使用者 | 含义 |
| --- | --- | --- |
| `ORION_INTERNAL_GROUP` | 服务、插件、接入方 | 同一机器人看到的目标群 OpenID |
| `ORION_QQ_WEBHOOK_SECRET` | 服务、接入方 | 入站签名密钥，至少 32 字符 |
| `QQ_APP_ID`、`QQ_CLIENT_SECRET` | 服务、Hermes QQ 适配器 | 同一机器人应用的凭据 |
| `ORION_RECEIPTS_DB` | 服务 | SQLite 回执文件，默认当前目录的 `receipts.sqlite3`。请使用持久化路径 |
| `ORION_LISTEN_HOST`、`ORION_LISTEN_PORT` | 服务 | 默认 `127.0.0.1`、`8787`，跨机器接入通过 HTTPS 反向代理 |
| `ORION_BIND_URL` | 插件 | 接入方绑定回调的完整 HTTPS 地址，本机测试可用回环 HTTP |
| `ORION_QQ_CALLBACK_SECRET` | 插件、接入方 | 绑定回调的独立签名密钥，至少 32 字符 |

运行 `orion-qq-notifier`。将 `hermes_plugin` 目录复制为所用 Hermes 配置目录下的 `plugins/orion-bind`，运行 `hermes plugins enable orion-bind` 并重启网关。插件需要支持将 `source`、`platform` 传给命令处理器的 Hermes 网关，开发时按 Hermes v0.23.5 的命令接口核对。

## 通知协议

发送 `POST /webhooks/orion-task`，内容类型为 `application/json`。每个业务事件分配一个小写 UUID，重试沿用相同 ID 和内容。下面使用虚构的群和成员。

```json
{
  "event_type": "orion.task.dispatched",
  "eventId": "00000000-0000-4000-8000-000000000001",
  "groupOpenid": "example-group",
  "message": "<qqbot-at-user id=\"example-member\" /> 请完成演示任务，周五截止。[查看详情](https://work.example.invalid/tasks/7)"
}
```

`X-Request-ID` 填事件 ID，`X-Webhook-Timestamp` 填 Unix 秒。将时间戳的 ASCII 字节、一个英文句点和原始 JSON 字节连接，用 webhook 密钥做 HMAC-SHA256，小写十六进制结果填入 `X-Webhook-Signature-V2`。服务接受五分钟以内的签名，请求体上限 64 KiB。接入方应转义任务标题等用户输入，只为已经绑定的目标成员生成 @ 标签。[QQ 群聊 @ 规则](https://bot.q.qq.com/wiki/develop/api-v2/server-inter/message/trans/text-chain.html)

| 事件 | 用途 |
| --- | --- |
| `orion.project.created`、`orion.project.summary` | 立项、每日变动 |
| `orion.task.dispatched`、`orion.task.batch`、`orion.task.reassigned` | 单次、批量派工和转派 |
| `orion.task.comment`、`orion.task.reminder` | 评论、今日截止或逾期 |
| `orion.inspection.reminder` | 运维巡检 |
| `orion.field.assigned`、`orion.field.reviewed` | 外勤指派和审批结果 |

服务使用 `msg_type=2`，消息体只含类型和 Markdown。QQ 返回 HTTP 200 和消息 ID 后才返回最终确认。

```json
{"status":"delivered","target":"qqbot","delivery_id":"00000000-0000-4000-8000-000000000001"}
```

| 响应 | 接入方处理 |
| --- | --- |
| 200，且上述三个字段匹配 | 标记 QQ 已发送。再次提交相同事件会复用回执 |
| 200/202 且状态为 `accepted` | 使用异步接收器时仅记为已接收。本服务同步等待 QQ 回执 |
| 400、401、403、409、422 | 分别检查协议、签名、群、ID 冲突、QQ 明确拒绝 |
| 429 | 限流或尚未成功取得有效凭据，可延迟并有限次重试 |
| 503、响应超时、中途重启 | 记录待核查，按事件 ID 检查 SQLite 的 `delivery.state`。成功回执另存 QQ 的消息 ID 于 <code>qq_message_id</code>。已占用或结果不确定的事件不会再次发群 |

单个服务实例及其所有工作线程共用一个回执库。保留该文件及备份；重建空库会失去旧事件的防重记录。需要防止业务回滚后发消息的接入方，应在同一数据库事务写入业务记录与待投递事件，提交后由后台投递。

## 绑定协议

用户从接入方取得一次性码，在目标群 @ 机器人并发送 `/orion-bind <码>`。插件只接受来自 QQ 群事件的群及发送者身份。回调 JSON 包含 `type=bind`、`code`、`groupOpenid`、`memberOpenid`。签名算法同上，使用回调密钥。接入方负责校验目标群、有效期、绑定冲突并原子核销；成功返回 HTTP 200 和 `{"code":200}`，无效码返回 422。

## 测试与许可

```shell
python -m pip install mypy
python -m mypy qqnotifier hermes_plugin
python -m unittest discover -s tests -v
```

测试使用临时 SQLite 和回环地址的模拟 QQ HTTP 服务，无需机器人凭据。独立实现采用 [MIT 许可证](LICENSE)。服务依赖 Waitress，按其发行包的 ZPL 2.1 许可使用。Hermes 由部署者单独安装。
