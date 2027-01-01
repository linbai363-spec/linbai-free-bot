# 林白限免提醒机器人

Telegram 机器人，部署在 DeployVera 免费容器上。纯 Python 标准库，无第三方依赖。

- 每 10 分钟查 iOS 限免（oodata RSS）和免费福利（反斗限免 RSS），有新条目推送给订阅者
- 命令：`/start` 订阅、`/free` 最新限免、`/more` 最新福利、`/stop` 取消订阅
- 环境变量：`BOT_TOKEN`（必填，BotFather 给的 token）、`PORT`（健康检查端口，默认 8080）、`CHECK_INTERVAL`（检查间隔秒数，默认 600）
- 订阅者和已推送记录存在 `state.json`（容器重启可能丢失，重新发 /start 即可）
