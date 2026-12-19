# 角色身份与 H3 提示词

## 原因

Git 中的根目录 `app/` 是旧基线。8870 运行 `releases/latent-20261214-live`，后续改动以补丁留存。多语言补丁之后，[einstein.patch](../patches/einstein.patch) 删除了 `FIELDS` 的姓名和身份以及原先的身份合成逻辑。[role-switch.patch](../patches/role-switch.patch) 恢复切换角色时只给 guest 传了外貌。[transform.patch](../patches/transform.patch) 又明确要求不在 `changes` 写身份。[camera.patch](../patches/camera.patch) 是这次修改的直接基线。

## 修改

[身份补丁](../patches/identity.patch) 为 guest 增加必填的 `role.identity`，命名人物写英文名、已知国籍和职业，非人角色写物种或物体。姓名在 `role.name`，外貌在 `role.visual`。角色切换统一生成 `fields.identity`，与同一帧的角色数据一起提交。预设沿用角色库已有的姓名与身份描述。旧 guest 只有姓名和外貌时，恢复这两部分，不自动补写缺失的职业。重新选角后可获得完整的新身份。

身份属于角色，不能用普通服装或场景编辑改写。镜头重置、后续对白、静默待机与跨语言切换沿用当前身份。新角色沿用原有切镜与清除动作、沉默的规则。移除了旧代码中一见 identity 就强制变成人的分支。[预设补丁](../patches/identity-catalog.patch) 以 guest ID 区分无参考图的预设与临时角色。

## 验证

- 旧版导演记录包括切换临时角色、相机拉近、切日语、死亡沉默四轮。[猪](identity/pig.json) 验证非人形态。StraTa 主模型全部成功，未触发 DeepSeek。重放原始 JSON 时由原生 worker 写请求，在 GPU 检查前停止，续接使用占位尾帧。两组只验证文本，没有发送到渲染器。
- [虚构角色状态](identity/actor.json) 来自 8870 实际会话。对照 [首段请求](identity/actor.request.json)、[首段视频](identity/actor.mp4)、[语音核对](identity/actor-asr.json)、[续段请求](identity/actor-idle.request.json) 与 [待机视频](identity/actor-idle.mp4)。两段的身份相同，首段 124 帧，续段 79 帧。模型生成了底部乱码，待机没有音轨但有口型动作。首段和续段的服装在外貌和 outfit 中各描述了一次。
- [回归测试](identity/tests.txt) 覆盖多语言、镜头、切换角色、变身、歌唱和身份保持。[重连测试](identity/reconnect.txt) 在隔离目录执行。[主补丁上线记录](identity/deploy.txt) 包含两次空闲检查、进程核对、状态哈希。

## 部署状态

主补丁已在 8870 上线，独立进程 PID 40648。虚构演员验证会话已关闭。随后[健康检查](identity/postdeploy.json)显示 1 个活跃会话，未重启服务。预设补丁仅在隔离副本通过测试，尚未上线。两个补丁均已[校验应用和回滚哈希](identity/roundtrip.txt)。

## 复查

```powershell
$env:H3_TEST_RELEASE=(Resolve-Path qa-records/identity-fix).Path
.venv/Scripts/python.exe -X utf8 -m unittest scripts.test_identity scripts.test_multilang scripts.test_camera scripts.test_singing scripts.test_transform
.venv/Scripts/python.exe -X utf8 scripts/verify_identity.py --replay
```

去掉 `--replay` 可重新请求导演。空闲时可用 `scripts/render_identity.py` 运行虚构演员验证。部署顺序为 `scripts/deploy_identity.ps1` 和 `scripts/deploy_identity.ps1 -Catalog`。两者均支持 `-CheckOnly` 和 `-Rollback`，回滚按相反顺序执行。

