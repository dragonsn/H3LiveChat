# ComfyUI 路径与 LoRA 候选列表

在「引擎启动参数」中选择「本机安装」，也可以直接填入 ComfyUI 根目录，按回车或移出输入框保存。切换后立即更新候选列表，保留已选 LoRA、强度和模式。加载新选中的 LoRA 仍需应用并重启引擎。

路径保存在发布目录的 `runtime/engine.json` 中，字段为 `comfyui_path`。旧配置默认使用 Easy-Install。「重置为默认」同时恢复路径和基线参数。扫描优先读取 `extra_model_paths.yaml`，没有该文件或未配置 LoRA 时使用当前根目录下的 `models/loras`。

## 隔离实测

| 场景 | 结果 |
| --- | --- |
| [Easy-Install](default.png) | 递归扫描 D:/AI/models/loras，去重后 2126 项，提示缺失的 ltx23 子目录 |
| [ComfyUI_26_3_26](zero.png) | 0 项，提示 D:/AI/ComfyUI_windows_portable/ComfyUI/models/loras 不存在 |
| Web 进程重启 | 重启后仍为 ComfyUI_26_3_26，0 项 |
| 手动切回、重置接口 | 均恢复 Easy-Install 和 2126 项 |
| 7 种无效输入 | HTTP 422，原配置及 LoRA 保留 |
| Chrome 390 像素宽 | 下拉切换、手输、刷新、空列表、翻页、重置均通过，无脚本错误。浏览器测试模拟了 Tela 重启 |

接口 `GET /api/engine/loras` 的 `roots` 为可用目录，`scanned` 为消除嵌套后实际遍历的目录，`missing` 为不可用目录，`count` 为全部文件数，`total` 为匹配数。

## 验证与发布

在项目根目录运行 `.venv/Scripts/python.exe -B scripts/test_comfy_path.py -v` 可在临时目录验证回退、路径切换、配置校验与去重。未发布时测试会先在临时副本应用补丁。

`./scripts/deploy_comfy_path.ps1` 使用 8870 部署锁，检查 Web 进程归属、会话和连接，空闲时应用补丁并独立重启 Web。支持 `-CheckOnly` 和 `-Rollback`。脚本不重置用户配置。
