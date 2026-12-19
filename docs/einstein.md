# 8870 爱因斯坦英文对话（历史版本）

此版本已由[对话换角色](role-switch.md)替代。当前新通话默认爱因斯坦和英语，允许对话换人。

2026-12-15 已在[本机通话页](http://127.0.0.1:8870/)上线。新会话固定为爱因斯坦，默认用英语回答。可以直接输入文字，点击 Join call 才申请麦克风。可用语音、文字或语言菜单切换语言。

[首页截图](einstein/home.png) · [中文提问、英文回答](einstein/turn1.png) · [语音切换普通话](einstein/turn3.png) · [拒绝换角色并切回英语](einstein/turn4.png)

## 改动

- 移除角色选择、旧角色偏好、摄像头入口、自拍预览和采集脚本。首页通过 `Permissions-Policy: camera=()` 禁用摄像头。保留麦克风和角色画面。
- 角色目录和动作资源只返回爱因斯坦，创建和设置接口拒绝其他角色。导演只允许更新服饰、环境、姿势等字段，禁止改名、换身份和换脸。旧演示页不再对外提供。
- 旧快照虽然标记为爱因斯坦，实际人物不同。新版单独使用 `state/einstein.json` 和 `runtime/einstein-idle`，不恢复旧版混合角色会话。原 `state/current.json` 哈希未变，历史 runtime 保留。测试结束后仅将本次测试产生的七段对白快照归档到 qa-records，让首位用户看到原始预设。

## 验证

- [部署记录](einstein/deploy.txt)显示两次检查均为零会话、零连接、引擎休眠。通过 WMI 启动独立 Web 进程，启动器退出后健康检查通过。
- [Chrome 四轮实测](einstein/browser.txt)中，首页没有请求媒体权限，加入通话只调用一次纯音频采集。用 Chrome 模拟设备和预录语音经过 PCM、WebSocket、真实语音识别及 H3 播放。说“说普通话”后切到中文，再用英文要求变成巫师，仍然以爱因斯坦身份用英语回答。
- [七段媒体检测](einstein/media.json)均为 320×512、24 fps、H.264 和 AAC，未报告降级。两轮多段回答的三处续接，从上一段播放结束到下一段首帧分别为 15.8、15.0、15.4 毫秒。[浏览器事件](einstein/browser.json)记录了每段首声和播放结束，无播放器报错。没有新增模型或调整渲染、采样、后处理参数。
- [回归测试](einstein/tests.txt)包括 20 项语言与会话测试、6 项长对白测试、375 像素宽界面切换、系统音量和麦克风恢复。均通过。
- 范围限于本机 Chrome 测试。未测试实体麦克风、真机 Safari 或长时间画面漂移。初始待机素材为黑白，生成对白后画面会转为彩色，多轮后光影和人物细节有变化。

## 代码

实际运行目录为 `releases/latent-20261214-live`，由 Git 忽略。仓库保留[可逆补丁](../patches/einstein.patch)、[哈希清单](einstein/files.json)、[部署脚本](../scripts/deploy_einstein.ps1)和[实测脚本](../scripts/test_einstein_live.py)。部署脚本支持 `-CheckOnly` 和 `-Rollback`，均先检查文件版本和服务占用。
