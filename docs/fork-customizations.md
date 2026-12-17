# Fork 定制改动清单（lovmov/daily_stock_analysis）

> **用途**：本仓库是 `ZhuLinsen/daily_stock_analysis` 的 fork。下表登记了 fork 相对上游 `main` 分支的**全部独立改动**。
> 当从上游同步（merge / rebase / 重新 clone）时，上游会覆盖这些文件；本清单用于核对改动是否丢失，并在必要时重新应用。
>
> **基线说明**：本清单基于上游 `main` 与 fork `main` 的 GitHub Compare API 结果（状态 `diverged`，fork 领先 23 个 commit、落后 141 个 commit，共 15 个文件差异）整理。
>
> **最后核对**：2026-12-17

---

## 一、改动总览

| # | 状态 | 文件 | 改动量 | 改动主题 |
|---|------|------|--------|----------|
| 1 | modified | `.env.example` | +3/-0 | 新增 `ANYSEARCH_API_KEYS` 搜索配置 |
| 2 | modified | `.github/workflows/00-daily-analysis.yml` | +4/-5 | 移除 GitHub schedule 定时触发；新增 `FUYAO_API_KEY` |
| 3 | modified | `data_provider/base.py` | +220/-148 | 接入同花顺 Fuyao 行情数据源 |
| 4 | **added** | `data_provider/fuyao_fetcher.py` | +647/-0 | **新增文件**：同花顺 Fuyao 数据源实现 |
| 5 | modified | `data_provider/realtime_types.py` | +15/-9 | 新增 `FUYAO` 实时源枚举；熔断器日志改为英文 |
| 6 | modified | `docs/full-guide.md` | +2/-1 | 新增 `ANYSEARCH_API_KEYS` 配置说明；更新搜索顺序 |
| 7 | modified | `src/config.py` | +3/-1 | 新增 `fuyao_api_key`；单股超时 300 → 600 秒 |
| 8 | modified | `src/core/config_registry.py` | +25/-0 | 新增 `ANYSEARCH_API_KEYS` 配置项注册 |
| 9 | modified | `src/core/market_review_runtime.py` | +1/-0 | 向 `SearchService()` 传入 `anysearch_keys` |
| 10 | modified | `src/core/pipeline.py` | +17/-0 | 超长报告改用简报版推送（30,000 字节阈值） |
| 11 | modified | `src/data/stock_mapping.py` | +41/-1 | 新增 `lookup_static_stock_name()`；港股代码归一化 |
| 12 | modified | `src/market_analyzer.py` | +19/-3 | 大盘复盘注入今日/下一交易日日期上下文 |
| 13 | modified | `src/notification.py` | +20/-0 | 推送结果按 `stock_code` 去重 |
| 14 | modified | `src/notification_sender/serverchan3_sender.py` | +47/-21 | Server酱3 长报告按字节分片推送 |
| 15 | modified | `src/search_service.py` | +155/-1 | 新增 `AnySearchSearchProvider`，置于搜索优先级第 1 位 |

> **唯一被改动的 `.md` 文档是 `docs/full-guide.md`**（第 6 项），其余文档差异均来自上游新增，同步时会自动带入。

---

## 二、分主题详解

### 主题 A：AnySearch 作为首选搜索引擎（第 1、6、8、9、15 项）

**背景**：Tavily 免费额度为每月 1,000 次，15 只股票每日约 17 次搜索（15 只个股 + 2 个大盘查询），月耗约 374 次，但因 Key 非全新或失败重试放大消耗，实际已触发 `usage limit exceeded`，导致 12-16 分析因新闻搜索失败而超时取消。

**改动**：

| 文件 | 具体改动 |
|------|----------|
| `src/search_service.py` | 新增 `AnySearchSearchProvider` 类（调用 `POST https://api.anysearch.com/v1/search`，支持匿名访问，`is_available` 恒为 `True`）；`__init__` 新增 `anysearch_keys` 参数；provider 初始化顺序调整为 **AnySearch → Bocha → Tavily → Brave → SerpAPI → Anspire → MiniMax → SearXNG** |
| `src/core/config_registry.py` | 注册 `ANYSEARCH_API_KEYS` 配置项（`display_order=24`，位于 `TAVILY_API_KEYS` 之前） |
| `src/core/market_review_runtime.py` | `SearchService()` 调用新增 `anysearch_keys=getattr(config, "anysearch_api_keys", None)` |
| `.env.example` | 新增 `ANYSEARCH_API_KEYS=*** 配置示例 |
| `docs/full-guide.md` | 配置表新增 `ANYSEARCH_API_KEYS` 行；搜索顺序说明同步更新 |

**恢复要点**：`src/search_service.py` 中 `AnySearchSearchProvider` 类定义、provider 初始化顺序、`__init__` / `_constructor_kwargs` 的 `anysearch_keys` 三处，缺一不可。

**额度对比**：

| 渠道 | 免费额度 | 15 股票月耗（约 374 次） |
|------|---------|------------------------|
| AnySearch（匿名） | **每日 1,000 次** | 约 17 次/天 ✅ 充足 |
| Tavily | 每月 1,000 次 | 约 374 次/月 ⚠️ 已触发超限 |

---

### 主题 B：同花顺 Fuyao 行情数据源（第 2、3、4、5、7 项）

**背景**：需要额外的国内行情数据源作为补充。

**改动**：

| 文件 | 具体改动 |
|------|----------|
| `data_provider/fuyao_fetcher.py` | **新增文件**（647 行）：同花顺 Fuyao 数据源完整实现 |
| `data_provider/base.py` | 接入 Fuyao fetcher，注册到数据源链路（+220/-148） |
| `data_provider/realtime_types.py` | `RealtimeSource` 枚举新增 `FUYAO = "fuyao"` |
| `src/config.py` | `Config` 新增 `fuyao_api_key` 字段；`_load_from_env()` 读取 `FUYAO_API_KEY` 环境变量 |
| `.github/workflows/00-daily-analysis.yml` | Actions `env` 新增 `FUYAO_API_KEY: ${{ secrets.FUYAO_API_KEY }}` |

**恢复要点**：`data_provider/fuyao_fetcher.py` 是**新增文件**，上游同步时不会自动带入，必须手动恢复，否则 `data_provider/base.py` 的引用会 ImportError。

---

### 主题 C：GitHub Actions 定时触发改用本机 crontab（第 2 项）

**背景**：GitHub 自带 `schedule` 对 fork 仓库存在严重延迟（实测漂移 9 小时到凌晨），已移除。

**改动**：

```diff
 on:
-  # 定时触发 - 每天北京时间 18:00 (UTC 10:00)
-  schedule:
-    - cron: '0 10 * * 1-5'     # 周一到周五，UTC 10:00 = 北京时间 18:00
-  
-  # 手动触发
+  # 手动触发（定时由本机 crontab 每天 17:30 调用 workflow_dispatch + force_run 触发）
+  # GitHub 自带 schedule 对 fork 仓库有严重延迟（实测漂移 9 小时到凌晨），已移除
   workflow_dispatch:
```

**恢复要点**：恢复后 fork 将恢复被上游 `schedule` 覆盖的问题，日报仍只在工作日 18:00（北京时间）触发一次。

---

### 主题 D：单股分析超时 300 → 600 秒（第 7 项）

**背景**：12-16 分析因单只股票分析在 300 秒内未完成而被取消（`单只股票分析超时（300.0s）`，`Error: The operation was canceled.`）。

**改动**（`src/config.py`）：

```diff
-    per_stock_timeout_seconds: int = 300  # 单股超时隔离上限（秒，0 表示不限时）
+    per_stock_timeout_seconds: int = 600  # 单股超时隔离上限（秒，0 表示不限时）
```

**恢复要点**：**该改动未记录在任何上游可见文档中**，仅存在于 fork。上游同步覆盖后，日报会退回 300 秒超时，Nemotron 等慢响应模型下更易被取消。

---

### 主题 E：Server酱3 长报告分片与简报降级（第 10、13、14 项）

**背景**：Server酱3 的 `desp` 字段有长度上限，超出会返回 `400 Data too long`；完整决策仪表盘报告常超过该限制。

**改动**：

| 文件 | 具体改动 |
|------|----------|
| `src/notification_sender/serverchan3_sender.py` | 新增 `_split_by_bytes()` 静态方法（30,000 字节 / 最多 4 片）；发送循环改为逐片推送，标题附 `（i/n）`；超长时末片追加截断提示 |
| `src/core/pipeline.py` | 完整报告超过 30,000 字节时改用 `generate_brief_report()` 简报版推送（完整报告仍由 `_save_local_report` 保存并上传 Artifact） |
| `src/notification.py` | 推送结果按 `stock_code` 去重（保留首次出现），避免重复股票挤出其他股票 |

---

### 主题 F：大盘复盘日期上下文（第 12 项）

**背景**：LLM 自行推算「明日」容易出错（跨周末、节假日不准）。

**改动**（`src/market_analyzer.py`）：

- 新增 `_WD` 星期常量，计算今日与**下一交易日**日期（自动跳过周末）
- 模板标题 `### 六、明日交易计划` → `### 六、明日交易计划（{next_trading_context}）`
- 提示词注入 `Today:` / `Next trading day (the "tomorrow" plan refers to):` 字段
- 约束提示：标题必须严格按模板输出，LLM 不得自行添加或修改日期、星期

---

### 主题 G：港股代码归一化与静态名称查询（第 11 项）

**改动**（`src/data/stock_mapping.py`）：

- 新增 `lookup_static_stock_name()`：跨原始 / 大写 / 外资规范化键查找 `STOCK_NAME_MAP`
- 港股代码归一化：`HK700` / `HK00700` / `700.HK` / `0700.HK` / 裸 4 位 `0700` → 5 位 `00700`
- `_CONTAINS_CJK_RE` 正则改为字面量 `[一-鿿]`

---

## 三、同步上游后的核对步骤

1. 执行 Compare 确认差异范围：
   ```bash
   gh api "repos/ZhuLinsen/daily_stock_analysis/compare/main...lovmov:main" \
     --jq '.files[] | "\(.status)\t\(.filename)\t+\(.additions)/-\(.deletions)"'
   ```
2. 对照本清单「改动总览」逐项核对，缺失项按对应主题的「恢复要点」重新应用。
3. 重点复查（本清单中易被遗漏且影响面大的三项）：
   - `data_provider/fuyao_fetcher.py`（**新增文件**，丢失会直接 ImportError）
   - `src/config.py` 的 `per_stock_timeout_seconds=600`（**仅存在于 fork，无文档记录**）
   - `.github/workflows/00-daily-analysis.yml` 的 `schedule` 移除（恢复后定时漂移问题会重现）
4. 恢复后执行语法与配置校验：
   ```bash
   python -m py_compile src/search_service.py src/config.py src/core/config_registry.py \
     src/core/market_review_runtime.py src/core/pipeline.py src/market_analyzer.py \
     src/notification.py src/data/stock_mapping.py data_provider/base.py \
     data_provider/realtime_types.py data_provider/fuyao_fetcher.py \
     src/notification_sender/serverchan3_sender.py
   ```

---

## 四、维护约定

- 新增 fork 定制改动时，**同步更新本清单**并在「改动总览」表中登记。
- 本清单本身是 fork 独有文件，上游无对应内容；若本文件在同步中丢失，说明被强制覆盖，需重新创建。
- 清单中的 commit SHA 记录的是提交到 fork `main` 分支时的值，仅供追溯参考，实际以 Compare API 结果为准。
