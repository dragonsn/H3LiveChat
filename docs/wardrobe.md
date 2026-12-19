# 角色身份和换装

## 问题来源

旧会话的身份字段只记录姓名与职业。`wearing a chic modern outfit` 出现在 `guest.visual` 中。原来的 `conversation.SYSTEM` 和 ROLE schema 让导演描述最终可见形态，未区分固定特征和当次穿着。旧版 StraTa 输出 也能看到导演自行补写穿着，而当轮 changes 为空。原 `identity.current_name` 只负责称呼。

`director.guest_profile` 原样保存 visual。角色切换和提交把身份写进 fields.identity，`director.describe` 又在每个画面同时加入 visual 和当前字段。`latent.request` 和 `idle.idle_request` 都调用它，因此对话和待机都可能同时出现两套衣着。

## 补丁

[wardrobe.patch](../patches/wardrobe.patch) 基于 8870 当前发布目录，已合入原 identity-catalog 的预设区分逻辑。不要再叠加 identity-catalog。导演的 identity 只描述姓名、职业、国籍或物种，visual 保留体貌和气质。服装、眼镜、帽子、配饰、场景和灯光各自使用 changes 数组里的 field/value。空字符串删除该字段，无指令时保留当前值。

新建角色和装配旧提示词时均处理混入的英文造型短语。处理只作用于角色文案。历史自由文本按常见英文句式拆分，罕见表达仍可能漏拆或误拆。没有批量改写历史文件。换装时导演若重新输出同名 guest，沿用原角色和其余字段。旧预设的马甲、眼镜、场景和灯光只在选角时初始化，不再在每段固定中近景。

## 验证

- [StraTa 四轮原始输出及画面提示词](wardrobe/cast.json) 记录选角、红裙、相机拉近和日语。[猪变身](wardrobe/pig.json) 保留非人形态。[虚构演员两轮换装](wardrobe/actor.json) 中，导演第一轮在 visual 和 outfit 都写了青绿色西装，装配后西装只出现一次。换成红裙时保留第一轮发型。
- [历史文案重放](wardrobe/legacy.json) 使用问题中的 visual，验证替换和空值删除。空字段的语义是清除该字段，不保证模型据此生成某种穿着。
- [文本测试](wardrobe/probe.txt) 调用 StraTa 主模型，禁用备用模型。原生 worker 在 GPU 调用前中止，使用占位尾帧。记录每轮首个请求和待机提示，未渲染这些角色。[重放断言](wardrobe/replay.txt)、[51 项回归](wardrobe/tests.txt)、[重连](wardrobe/reconnect.txt) 和[补丁正反向哈希](wardrobe/roundtrip.txt) 均通过。
- [空闲检查](wardrobe/idle-check.txt) 记录 8870 会话状态。部署脚本同时检查 Web 所有权、活动连接、Tela 休眠、版本和文件哈希。画质配置、启动器和 state/current.json 均未修改。

## 复查

```powershell
$env:H3_TEST_RELEASE=(Resolve-Path qa-records/wardrobe-fix).Path
.venv/Scripts/python.exe -X utf8 -m unittest scripts.test_identity scripts.test_camera scripts.test_multilang scripts.test_transform scripts.test_singing
.venv/Scripts/python.exe -X utf8 scripts/verify_wardrobe.py --replay
./scripts/deploy_identity.ps1 -Wardrobe -CheckOnly
```

空闲部署使用 `./scripts/deploy_identity.ps1 -Wardrobe`，回滚增加 `-Rollback`。上线后在空闲时运行 `scripts/render_wardrobe.py` 可验证虚构成年角色的青绿色西装和红色连衣裙。

## 上线结果

[部署日志](wardrobe/deploy.txt) 记录两次空闲检查、独立 Web 进程 PID 73040 和一致的状态哈希。[上线健康检查](wardrobe/postdeploy.json) 已通过。限时内完成了提示词验证，未渲染新视频。
