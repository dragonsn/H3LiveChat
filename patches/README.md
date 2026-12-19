# patches/

本目录是 **H3LiveChat Web / 应用侧**的增量补丁（Apache-2.0，随本仓库一并授权）。

**Tela 原生侧的补丁不在本仓库**：它们派生自 Tela 的源码，受 Tela 自身许可（Business Source License 1.1）约束，
维护在私有仓库 `dragonsn/tela` 的 `patches/` 目录，二进制在该仓库的 GitHub Release 中。

| 补丁 | 位置 |
|---|---|
| `anchor-native.patch` | `dragonsn/tela:patches/` |
| `context-18769-tela.patch` | `dragonsn/tela:patches/` |
| `latent-handoff-tela.patch` | `dragonsn/tela:patches/` |
| `live-latent-7-tela.patch` | `dragonsn/tela:patches/` |
| `perf-top5-native.patch` | `dragonsn/tela:patches/` |
| `perf-top5-sweep.patch` | `dragonsn/tela:patches/` |
| `perf-top5-vertical-native.patch` | `dragonsn/tela:patches/` |
| `split-history-native.patch` | `dragonsn/tela:patches/` |
| `tela-0.5.19-handoff.patch` | `dragonsn/tela:patches/` |

文档中的原生补丁链接指向此索引。文件在私有仓库的 `h3livechat` 分支，需另有访问权限。当前目录不分发这些文件，旧版本里的原生补丁仍受 Tela 许可约束。

## 历史角色补丁

公开版本已从 `appearance.patch`、`role-switch.patch` 和 `wardrobe.patch` 中移除旧角色目录的文件差异。`einstein.patch`、`multilang.patch`、`multilang-director.patch` 和 `stutter-network.patch` 的历史示例也已清理。请以当前 `characters/characters.json` 为准。这七份补丁仅用于阅读变更，原部署清单的哈希和应用上下文不再适用。

## 离线核对

假定私有仓库克隆在 H3LiveChat 的同级目录 `../tela`。其他位置可设置 `TELA_REPO`。在 H3LiveChat 根目录的 PowerShell 中，将干净的 Tela 0.5.19 源码导出到一个**尚不存在**的本地测试目录。不要在已打补丁的分支上叠加这些差异。

```powershell
if (-not $env:TELA_REPO) { $env:TELA_REPO = (Resolve-Path ../tela).Path }
$dest = 'tools/tela-source/v0.5.19'
if (Test-Path $dest) { throw "Choose a clean scratch checkout first" }
New-Item -ItemType Directory -Path $dest | Out-Null
$archive = Join-Path (Resolve-Path $dest).Path 'native.tar'
git -C $env:TELA_REPO -c core.autocrlf=false archive -o $archive 1210246 native
if ($LASTEXITCODE) { throw 'Export failed' }
& "$env:SystemRoot/System32/tar.exe" -xf $archive -C $dest
if ($LASTEXITCODE) { throw 'Extraction failed' }
git -c core.autocrlf=false apply --check --no-index --directory=tools/tela-source/v0.5.19 "$env:TELA_REPO/patches/latent-handoff-tela.patch"
```

`context-18769-tela.patch`、`latent-handoff-tela.patch` 和 `tela-0.5.19-handoff.patch` 分别基于上述快照。其他补丁的基线和应用目录见私有仓库的 `patches/README.md`。文档里的 `releases/`、`tools/` 和录制数据是本地资料，不随 Git 分发。
