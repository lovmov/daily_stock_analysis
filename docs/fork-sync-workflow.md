# Fork 仓库同步工作流（不动上游，只推自己的 fork）

> 适用仓库：`lovmov/daily_stock_analysis`（你的 fork）  
> 上游仓库：`ZhuLinsen/daily_stock_analysis`（只读，无 push 权限）  
> 本地镜像：`/home/ubuntu/workspace/dsa_upstream_sync`

---

## 一、核心原则

| 远程 | 用途 | 权限 | 说明 |
|------|------|------|------|
| `upstream` | 上游官方仓库 `ZhuLinsen/daily_stock_analysis` | **只读（fetch）** | 只用来拉取上游更新，**永远不 push** |
| `lovmov` | 你自己的 fork `lovmov/daily_stock_analysis` | **读写（push/pull）** | 所有本地改动最终推送到这里 |

**铁则**：`git push upstream` 一定会 403 被拒绝，不要尝试。所有 `git push` 的目标远程必须是 `lovmov`。

---

## 二、标准同步流程（分支合并模式）

适用场景：上游有新提交，你想把上游更新和你的本地改动（AnySearch 等定制）合并在一起，再推到你的 fork。

在 `/home/ubuntu/workspace/dsa_upstream_sync` 目录下执行：

```bash
# 0. 确认当前在自己的功能分支（不要直接在 main 上修改）
git branch --show-current
# 示例输出：feat/anysearch-top-priority

# 1. 只拉取上游更新（不动上游，只下载）
git fetch upstream

# 2. 查看上游比你的分支多了什么（可选，先审阅再合并）
git log --oneline upstream/main..HEAD          # 你有但上游没有的提交
git log --oneline HEAD..upstream/main          # 上游有但你没有的提交

# 3. 把上游更新合并到你的本地分支（可能产生冲突，需手动解决）
git merge upstream/main --no-ff
# 或使用 rebase（更线性，但会改写提交历史，仅在你确定没推过时使用）：
# git rebase upstream/main

# 4. 解决冲突（如果有）
# 编辑冲突文件，然后：
git add <冲突文件>
git commit  # 合并提交会自动打开编辑器写提交信息

# 5. 验证代码可用
python -m py_compile src/search_service.py src/core/config_registry.py src/core/market_review_runtime.py

# 6. 推送到你自己的 fork（注意：远程名是 lovmov，不是 upstream，也不是 lovlov）
git push lovmov <你的分支名>:main
# 示例：
git push lovmov feat/anysearch-top-priority:main
```

> 第 6 步中的 `<你的分支名>:main` 表示“把本地的 `<你的分支名>` 推到远程的 `main` 分支”。如果你当前就在 `main` 分支，也可以简写 `git push lovmov main`。

---

## 三、单文件快速改动流程（无需本地合并）

如果你只改了一个或两个配置/文档文件（如 `.env.example`、`docs/full-guide.md`），不需要整套合并流程，直接在 GitHub WebUI 或通过 API 编辑提交即可：

### 方法 A：GitHub WebUI（最简单）
1. 打开 https://github.com/lovmov/daily_stock_analysis
2. 找到要改的文件，点击笔形图标（Edit this file）
3. 修改后直接 commit 到 `main` 分支（或新建分支再 PR）

### 方法 B：GitHub API（适合脚本化）
```bash
# 示例：把本地修改后的文件推到 lovmov/daily_stock_analysis/main
# 需要先获取当前文件的 sha，再 PUT 新内容
SHA=$(gh api repos/lovmov/daily_stock_analysis/contents/<路径> --jq '.sha')
B64=$(base64 -w0 <本地修改后的文件>)
printf '{"message":"chore: update <文件>","content":"%s","sha":"%s","branch":"main"}' "$B64" "$SHA" > /tmp/payload.json
gh api -X PUT /repos/lovmov/daily_stock_analysis/contents/<路径> --input /tmp/payload.json
```

---

## 三、常见问题与冲突处理

| 现象 | 原因 | 处理方式 |
|------|------|----------|
| `git push upstream` 报 403 | upstream 没有 push 权限 | 改用 `git push lovmov <分支>:main` |
| `merge` 产生冲突 | 上游和你的本地改动了同一行 | 编辑冲突文件，保留需要的内容，`git add` 后 `git commit` |
| `rebase` 后推送被拒绝（non-fast-forward） | rebase 改写了历史 | 使用 `git push lovmov <分支>:main --force-with-lease`（**仅在分支只你自己用时**） |
| 不确定上游有什么新改动 | — | 先 `git fetch upstream`，再 `git log --oneline HEAD..upstream/main` 查看 |

---

## 四、检查清单（推送前）

- [ ] 当前分支不是直接在 `upstream/main` 上提交的（最好在自己的功能分支）
- [ ] 已 `git fetch upstream` 并审阅上游新增内容
- [ ] 本地代码已 `py_compile` 通过，无语法错误
- [ ] 推送目标远程是 `lovmov`，不是 `upstream`
- [ ] 推送目标分支是 `main`（或你指定的目标分支）

---

## 五、本仓库已记录的 fork 定制改动

所有 fork 相对上游的独立改动已汇总在：

```
docs/fork-customizations.md
```

同步上游后，请对照该文档核对改动是否丢失，必要时按“恢复要点”重新应用。

---

> 最后提醒：步骤 4 的远程名永远是 `lovmov`（你的 fork），绝对不要写成 `lovlov` 或 `upstream`。