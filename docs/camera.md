# 8870 相机指令修复 · 2026-12-16

[六段 H3 输出合辑](camera/camera.mp4)（29.75 秒）保留 H3 原声与完整画面，只在画面上方添加指令。原片见 camera/shot-1.mp4 至 shot-6.mp4，shot-0 是建立虚构角色 Mira 的起始片段。

## 故障链路

旧中文摄影说明见 patches/multilang-director.patch 第 22 行。patches/multilang.patch 第 90 行引入了只切换语言时清空镜头的分支。patches/transform.patch 把中文说明换成统一英文。camera 仍然是 500 字符的字符串，latent.request 也一直把非空的 camera 放在画面描述最前面。

[修复前模型记录](camera/before.json)中，StraTa 六次都写了 camera，action 为空。三条中文指令和 rotate the camera 同时返回 switch_only=true，解码时镜头被清掉，仅 zoom in 和 zoom out 正常进入组装提示。该记录是隔离导演与请求组装测试，未提交渲染。

[补丁](../patches/camera.patch)保留单份导演提示，加入正反例。经过校验的非空 camera 优先于互相矛盾的 switch_only。保留继承动作，续段不重复运镜。临时角色的 ID 包含外观描述，模型改写同名角色时会误切镜头，现将运镜时重述的同名临时角色视为当前角色。若要同时换成另一个同名临时角色，建议分两轮。prompt 接口补记 camera 和 action。

## 验证

- [StraTa](camera/after.json) 和 [DeepSeek](camera/fallback.json) 各六次通过。后者在独立测试进程模拟主服务连接失败，实际调用备用模型。额外验证了日文、同时挥手、只转身、询问概念、切换英语并拉远及否定运镜。
- [8870 实际请求](camera/live.json) 六次均为 camera，action 为空且模式为 keep，均保留同一个 guest ID。按序核对 runtime 的 request、submitted 和成片。两组都能看到景别变化和温室背景视差。人物有自然转身和手势，角度与姿态由 H3 生成，未做机械角度标定。
- [31 项测试](camera/tests.txt)通过。[部署日志](camera/deploy.txt)记录两次空闲切换，第二次补上同名角色连续性。[结束状态](camera/health.json)为零会话，Tela 正常休眠。

复测使用项目虚拟环境运行以下命令。线上测试仅在空闲时启动，结束时只关闭自建会话。

```powershell
.\.venv\Scripts\python.exe -m unittest scripts.test_camera scripts.test_multilang scripts.test_transform
.\.venv\Scripts\python.exe scripts/measure_camera.py retest
.\.venv\Scripts\python.exe scripts/measure_camera.py backup_test --force-fallback
.\.venv\Scripts\python.exe scripts/record_camera.py --live
.\.venv\Scripts\python.exe scripts/combine_camera.py docs/camera
```

合并补丁对应本次修复前后的两个版本。回滚使用 scripts/deploy_camera.ps1 -Rollback，脚本会检查文件摘要、Web 进程归属和服务空闲状态。

