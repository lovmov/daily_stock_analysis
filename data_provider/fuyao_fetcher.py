#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺 Fuyao 数据源 Fetcher

基于同花顺开源数据服务 (https://fuyao.aicubes.cn) 实现，
提供 A 股日K线、实时行情、指数行情、涨停池、板块排行等能力。

API 文档: https://fuyao.aicubes.cn/llms-full.txt

环境变量:
    FUYAO_API_KEY: 同花顺 Fuyao API Key（sk-fuyao-... 格式）
"""

import json
import logging
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from .base import BaseFetcher, STANDARD_COLUMNS, normalize_stock_code
from .realtime_types import RealtimeSource, UnifiedRealtimeQuote

logger = logging.getLogger(__name__)

FUYAO_BASE_URL = "https://fuyao.aicubes.cn"
FUYAO_TIMEOUT = 30
FUYAO_RETRY_CODES = {4001, 5001, 5002, 5003}
FUYAO_MAX_RETRIES = 3


def _code_to_thscode(stock_code: str) -> str:
    """将纯数字股票代码转为 fuyao thscode（带市场后缀）。

    沪深代码规则：
    - 6xxxx, 9xxxx: 上交所主板/科创板 -> .SH
    - 5xxxx: 上交所ETF -> .SH
    - 15xxxx, 16xxxx: 深交所ETF/LOF -> .SZ
    - 0xxxx, 3xxxx, 2xxxx: 深交所主板/创业板 -> .SZ
    - 8xxxx, 4xxxx: 北交所 -> .BJ
    """
    code = normalize_stock_code(stock_code)
    code = code.replace(".", "")
    if code.startswith(("6", "9")):
        return f"{code}.SH"
    if code.startswith(("5")):
        return f"{code}.SH"
    if code.startswith(("15", "16")):
        return f"{code}.SZ"
    if code.startswith(("0", "3", "2")):
        return f"{code}.SZ"
    if code.startswith(("8", "4")):
        return f"{code}.BJ"
    return f"{code}.SH"


def _is_etf_code(code: str) -> bool:
    """粗略判断是否为 ETF/LOF/基金代码（需走 fuyao 的 fund 接口，而非 a-share）。"""
    c = normalize_stock_code(code)
    return c.startswith(("15", "16", "50", "51", "56", "58"))


def _fuyao_get(path: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """调用 fuyao API，支持自动重试"""
    api_key = _get_api_key()
    if not api_key:
        logger.warning("[Fuyao] 未配置 FUYAO_API_KEY，跳过调用")
        return {"code": -1, "message": "no api key"}

    url = f"{FUYAO_BASE_URL}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)

    headers = {
        "X-api-key": api_key,
        "Accept": "application/json",
    }

    for attempt in range(FUYAO_MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, method="GET", headers=headers)
            with urllib.request.urlopen(req, timeout=FUYAO_TIMEOUT) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            code = body.get("code", 0)
            if code == 0:
                return body
            if code in FUYAO_RETRY_CODES and attempt < FUYAO_MAX_RETRIES:
                logger.warning("[Fuyao] retryable code=%s attempt=%d", code, attempt + 1)
                time.sleep(1 * (attempt + 1))
                continue
            logger.warning("[Fuyao] API error: code=%s message=%s", code, body.get("message"))
            return body
        except Exception as e:
            logger.warning("[Fuyao] request failed: %s attempt=%d", e, attempt + 1)
            if attempt < FUYAO_MAX_RETRIES:
                time.sleep(1 * (attempt + 1))
                continue
            return {"code": -1, "message": str(e)}

    return {"code": -1, "message": "all retries exhausted"}


def _get_api_key() -> Optional[str]:
    """从环境变量读取 API Key"""
    import os
    return os.environ.get("FUYAO_API_KEY", "").strip() or None


class FuyaoFetcher(BaseFetcher):
    """同花顺 Fuyao 数据源"""

    name: str = "FuyaoFetcher"
    priority: int = -1  # 最高优先级：fuyao 是国外可快速访问的国内数据源，优先于 efinance/akshare 避免国外访问东财卡死

    # ------------------------------------------------------------------
    # 日线数据
    # ------------------------------------------------------------------

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str) -> pd.DataFrame:
        """从 fuyao 获取历史日K线"""
        thscode = _code_to_thscode(stock_code)

        start_ms = int(datetime.strptime(start_date, "%Y-%m-%d").timestamp() * 1000)
        end_ms = int(datetime.strptime(end_date, "%Y-%m-%d").replace(hour=23, minute=59).timestamp() * 1000)

        logger.info("[Fuyao] fetching daily data: %s (%s ~ %s)", stock_code, start_date, end_date)
        if _is_etf_code(stock_code):
            result = _fuyao_get("/api/fund/market/historical", {
                "thscode": thscode,
                "interval": "1d",
                "start": start_ms,
                "end": end_ms,
            })
        else:
            result = _fuyao_get("/api/a-share/prices/historical", {
                "thscode": thscode,
                "interval": "1d",
                "start": start_ms,
                "end": end_ms,
                "adjust": "forward",
            })

        if result.get("code") != 0:
            logger.warning("[Fuyao] daily data failed for %s: %s", stock_code, result.get("message"))
            return pd.DataFrame()

        items = result.get("data", {}).get("item", [])
        if not items:
            return pd.DataFrame()

        df = pd.DataFrame(items)
        logger.info("[Fuyao] got %d bars for %s", len(df), stock_code)
        return df

    def _normalize_data(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        """标准化 fuyao 日K线数据列名"""
        if df is None or df.empty:
            return df

        df = df.copy()
        # 先把 date_ms 转成 YYYY-MM-DD 字符串（必须在 rename 之前，
        # 否则 date_ms 被改名为 date 后此分支永不执行，留下毫秒时间戳，
        # 导致 storage 按日期去重后只剩一条 → "仅有单日行情"）
        if "date_ms" in df.columns:
            df["date"] = pd.to_datetime(df["date_ms"], unit="ms").dt.strftime("%Y-%m-%d")
            df = df.drop(columns=["date_ms"])

        # fuyao 字段映射到标准列名
        rename_map = {
            "open_price": "open",
            "high_price": "high",
            "low_price": "low",
            "close_price": "close",
            "volume": "volume",
            "turnover": "amount",
        }
        df = df.rename(columns=rename_map)

        # 计算涨跌幅
        if "close" in df.columns and len(df) > 1:
            df["prev_close"] = df["close"].shift(1)
            df["pct_chg"] = (df["close"] - df["prev_close"]) / df["prev_close"] * 100
            df = df.drop(columns=["prev_close"])
        elif "pct_chg" not in df.columns:
            df["pct_chg"] = 0.0

        # 确保标准列存在
        for col in STANDARD_COLUMNS:
            if col not in df.columns:
                df[col] = 0

        return df[STANDARD_COLUMNS]

    # ------------------------------------------------------------------
    # 实时行情
    # ------------------------------------------------------------------

    def get_realtime_quote(self, stock_code: str, *, log_final_failure: bool = True,
                           analysis_target=None) -> Optional[UnifiedRealtimeQuote]:
        """获取实时行情（ETF 走 fund 接口，个股走 a-share 接口）"""
        thscode = _code_to_thscode(stock_code)
        if _is_etf_code(stock_code):
            result = _fuyao_get("/api/fund/market/snapshot", {"thscode": thscode})
        else:
            result = _fuyao_get("/api/a-share/prices/snapshot", {"thscodes": thscode})

        if result.get("code") != 0:
            return None

        items = result.get("data", {}).get("item", [])
        if not items:
            return None

        item = items[0]
        prev_price = item.get("prev_price")
        last_price = item.get("last_price")
        change_pct = item.get("price_change_ratio_pct")

        quote = UnifiedRealtimeQuote(
            code=normalize_stock_code(stock_code),
            source=RealtimeSource.FUYAO,
            price=last_price,
            change_pct=change_pct,
            change_amount=item.get("price_change"),
            volume=item.get("volume"),
            amount=item.get("turnover"),
            open_price=item.get("open_price"),
            high=item.get("high_price"),
            low=item.get("low_price"),
            pre_close=prev_price,
            turnover_rate=item.get("turnover_ratio_pct"),
            amplitude=item.get("price_amplitude_ratio_pct"),
        )
        return quote

    # ------------------------------------------------------------------
    # 指数行情
    # ------------------------------------------------------------------

    def get_main_indices(self, region: str = "cn") -> Optional[List[Dict[str, Any]]]:
        """获取主要指数行情。

        优先使用日K线最新一条（收盘后实时快照对深证/创业板会返回空，日K始终完整），
        失败时回退实时快照。字段全部补齐 MarketIndex 所需键，数值缺失用 0.0。
        """
        if region != "cn":
            return None

        index_codes = {
            "000001.SH": "上证指数",
            "399001.SZ": "深证成指",
            "399006.SZ": "创业板指",
            "000688.SH": "科创50",
            "000016.SH": "上证50",
            "000300.SH": "沪深300",
        }
        thscodes = ",".join(index_codes.keys())
        now_ms = int(datetime.now().timestamp() * 1000)
        start_ms = now_ms - 15 * 86400 * 1000

        results: List[Dict[str, Any]] = []

        # 1) 优先日K线（收盘后最可靠）
        result = _fuyao_get("/api/a-share-index/prices/historical-batch", {
            "thscodes": thscodes,
            "interval": "1d",
            "start": start_ms,
            "end": now_ms,
        })
        if result.get("code") == 0:
            for group in result.get("data", {}).get("item", []):
                thscode = group.get("thscode", "")
                bars = sorted(group.get("item", []), key=lambda b: b.get("date_ms", 0))
                if not bars:
                    continue
                last = bars[-1]
                close = last.get("close_price")
                if close is None:
                    continue
                prev_close = bars[-2].get("close_price") if len(bars) >= 2 else close
                prev_close = prev_close or close
                high = last.get("high_price") or close
                low = last.get("low_price") or close
                op = last.get("open_price") or close
                change = close - prev_close
                change_pct = (change / prev_close * 100.0) if prev_close else 0.0
                amplitude = ((high - low) / prev_close * 100.0) if prev_close else 0.0
                results.append({
                    "code": thscode.split(".")[0],
                    "name": index_codes.get(thscode, thscode),
                    "current": float(close),
                    "change": float(change),
                    "change_pct": float(change_pct),
                    "open": float(op),
                    "high": float(high),
                    "low": float(low),
                    "prev_close": float(prev_close),
                    "volume": float(last.get("volume") or 0),
                    "amount": float(last.get("turnover") or 0),
                    "amplitude": float(amplitude),
                })
        if results:
            return results

        # 2) 回退实时快照
        snap = _fuyao_get("/api/a-share-index/prices/snapshot", {"thscodes": thscodes})
        if snap.get("code") != 0:
            return None
        for item in snap.get("data", {}).get("item", []):
            thscode = item.get("thscode", "")
            last_price = item.get("last_price")
            if last_price is None:
                continue
            high = item.get("high_price") or last_price
            low = item.get("low_price") or last_price
            op = item.get("open_price") or last_price
            prev = item.get("prev_price") or last_price
            amplitude = ((high - low) / prev * 100.0) if prev else 0.0
            results.append({
                "code": thscode.split(".")[0],
                "name": index_codes.get(thscode, thscode),
                "current": float(last_price),
                "change": float(item.get("price_change") or 0),
                "change_pct": float(item.get("price_change_ratio_pct") or 0),
                "open": float(op),
                "high": float(high),
                "low": float(low),
                "prev_close": float(prev),
                "volume": float(item.get("volume") or 0),
                "amount": float(item.get("turnover") or 0),
                "amplitude": float(amplitude),
            })
        return results or None

    # ------------------------------------------------------------------
    # 市场涨跌统计
    # ------------------------------------------------------------------

    def get_market_stats(self, *, allow_cache: bool = True) -> Optional[Dict[str, Any]]:
        """获取市场涨跌统计"""
        # 获取全市场行情快照（分页拉取）
        all_items = []
        offset = 0
        limit = 100

        while True:
            result = _fuyao_get("/api/a-share/prices/snapshot", {
                "limit": limit,
                "offset": offset,
            })
            if result.get("code") != 0:
                break

            data = result.get("data", {})
            items = data.get("item", [])
            all_items.extend(items)

            total = data.get("total", 0)
            if offset + limit >= total or not items:
                break
            offset += limit

        if not all_items:
            return None

        # 统计涨跌
        up_count = 0
        down_count = 0
        flat_count = 0
        limit_up_count = 0
        limit_down_count = 0
        total_amount = 0.0

        for item in all_items:
            last_price = item.get("last_price")
            prev_price = item.get("prev_price")
            change_pct = item.get("price_change_ratio_pct")
            turnover = item.get("turnover")

            if last_price is None or prev_price is None or prev_price <= 0:
                continue

            if turnover and turnover > 0:
                total_amount += turnover

            if change_pct is not None:
                if change_pct > 0:
                    up_count += 1
                elif change_pct < 0:
                    down_count += 1
                else:
                    flat_count += 1

                # 涨停/跌停判断（A 股规则：10%/20%）
                code = item.get("thscode", "")
                pure_code = normalize_stock_code(code)
                if pure_code.startswith(("688", "30")):
                    ratio = 0.20
                elif "ST" in item.get("name", ""):
                    ratio = 0.05
                else:
                    ratio = 0.10

                if abs(change_pct) >= ratio * 100 - 0.01:
                    if change_pct > 0:
                        limit_up_count += 1
                    else:
                        limit_down_count += 1

        if up_count + down_count + flat_count == 0:
            return None

        stats = {
            "up_count": up_count,
            "down_count": down_count,
            "flat_count": flat_count,
            "limit_up_count": limit_up_count,
            "limit_down_count": limit_down_count,
            "total_amount": total_amount / 1e8,  # 转为亿元
        }
        logger.info("[Fuyao] market stats: up=%s down=%s flat=%s limit_up=%s limit_down=%s amount=%.0f亿",
                    up_count, down_count, flat_count, limit_up_count, limit_down_count,
                    stats["total_amount"])
        return stats

    # ------------------------------------------------------------------
    # 涨停池
    # ------------------------------------------------------------------

    def get_limit_up_pool(self, date: Optional[str] = None, n: int = 20) -> Optional[List[Dict[str, Any]]]:
        """获取涨停池"""
        result = _fuyao_get("/api/a-share/special-data/limit-up-pool", {})
        if result.get("code") != 0:
            return None

        items = result.get("data", {}).get("item", [])
        if not items:
            return None

        pool = []
        for item in items[:n]:
            pool.append({
                "code": normalize_stock_code(item.get("thscode", "")),
                "name": item.get("name", ""),
                "price": item.get("last_price"),
                "change_pct": item.get("price_change_ratio_pct"),
                "limit_up_time": item.get("limit_up_time"),
                "continue_day_cnt": item.get("continue_day_cnt"),
                "seal_money": item.get("seal_money"),
            })
        return pool

    # ------------------------------------------------------------------
    # 板块排行
    # ------------------------------------------------------------------

    def _rank_ths_index(self, tag: str, n: int = 5) -> Optional[Tuple[List[Dict], List[Dict]]]:
        """通用：从同花顺指数目录 + 快照排名，返回中文名称 + 涨跌幅。

        目录接口(thscode -> name)与快照接口分开，必须以目录里的 name 作为显示名，
        否则只有指数代码（如 884056.TI）无法阅读。
        """
        result = _fuyao_get("/api/a-share-index/catalog/ths-index-list", {"tag": tag})
        if result.get("code") != 0:
            return None
        items = result.get("data", {}).get("item", [])
        if not items:
            return None

        code_to_name = {
            it["thscode"]: (it.get("name") or it["thscode"])
            for it in items
            if it.get("thscode")
        }
        thscodes = list(code_to_name.keys())
        if not thscodes:
            return None

        # 分批请求快照（每批 100，避免 URL 过长/超限）
        snap_items: List[Dict[str, Any]] = []
        for i in range(0, len(thscodes), 100):
            batch = thscodes[i:i + 100]
            snap_result = _fuyao_get(
                "/api/a-share-index/prices/snapshot",
                {"thscodes": ",".join(batch)},
            )
            if snap_result.get("code") == 0:
                snap_items.extend(snap_result.get("data", {}).get("item", []))

        if not snap_items:
            return None

        ranked = []
        for item in snap_items:
            thscode = item.get("thscode", "")
            ranked.append({
                "name": code_to_name.get(thscode, thscode),
                "code": thscode,
                "change_pct": item.get("price_change_ratio_pct", 0.0),
            })

        ranked.sort(key=lambda x: x.get("change_pct", 0), reverse=True)
        top = ranked[:n]
        bottom = ranked[-n:] if len(ranked) > n else ranked[:n]
        bottom = sorted(bottom, key=lambda x: x.get("change_pct", 0))
        return top, bottom

    def get_sector_rankings(self, n: int = 5) -> Optional[Tuple[List[Dict], List[Dict]]]:
        """获取行业板块涨跌榜（返回中文板块名）"""
        return self._rank_ths_index("industry", n)

    # ------------------------------------------------------------------
    # 概念排行
    # ------------------------------------------------------------------

    def get_concept_rankings(self, n: int = 5) -> Optional[Tuple[List[Dict], List[Dict]]]:
        """获取概念/题材涨跌榜（返回中文概念名）"""
        return self._rank_ths_index("cn_concept", n)

    # ------------------------------------------------------------------
    # 筹码分布（本地估算）
    # ------------------------------------------------------------------

    def get_chip_distribution(self, stock_code: str):
        """用 fuyao 历史K线本地估算筹码分布（三角分布法，近似值）。

        - ETF/指数/基金无筹码概念，返回 None
        - A 股个股：取近 120 个交易日 OHLCV + 成交额，按时间衰减三角分布
          估算成本分布、获利比例与集中度。
        - 说明：这是本地估算，非交易所/东财精确筹码，用于避免"数据缺失"。
        """
        import math
        import numpy as np
        from .realtime_types import ChipDistribution

        code = normalize_stock_code(stock_code)
        if not code.isdigit() or len(code) != 6:
            return None
        # ETF/LOF/基金：无筹码分布
        if code.startswith(("15", "16", "50", "51", "56", "58")):
            logger.debug("[Fuyao] %s 是 ETF/基金，无筹码分布，跳过", stock_code)
            return None

        try:
            df = self.get_daily_data(stock_code, days=120)
        except Exception as e:
            logger.debug("[Fuyao] chip daily data failed for %s: %s", stock_code, e)
            return None
        if df is None or df.empty or len(df) < 20:
            return None

        df = df.dropna(subset=["low", "high", "close"]).reset_index(drop=True)
        n = len(df)
        if n < 20:
            return None

        pmin = float(df["low"].min())
        pmax = float(df["high"].max())
        if not (pmin > 0 and pmax > pmin):
            return None

        n_bins = 240
        width = (pmax - pmin) / n_bins
        density = np.zeros(n_bins, dtype=np.float64)
        half_life_days = 90.0
        decay_per_day = math.exp(math.log(0.5) / half_life_days)

        for i in range(n):
            row = df.iloc[i]
            w = decay_per_day ** (n - 1 - i)
            lo = float(row["low"])
            hi = float(row["high"])
            close = float(row["close"])
            vol = float(row.get("volume") or 0)
            amt = float(row.get("amount") or 0)
            avg = (amt / vol) if (vol > 0 and amt > 0) else (lo + hi + close) / 3.0

            bl = max(0, min(n_bins - 1, int((lo - pmin) / width)))
            bh = max(0, min(n_bins - 1, int((hi - pmin) / width)))
            if bh <= bl:
                density[bl] += w
                continue
            ba = max(bl, min(bh, int((avg - pmin) / width)))
            left = np.arange(1, ba - bl + 2, dtype=np.float64)
            right = np.arange(bh - ba, 0, -1, dtype=np.float64)
            tri = np.concatenate([left, right])
            s = tri.sum()
            if s <= 0:
                density[bl:bh + 1] += w / (bh - bl + 1)
            else:
                density[bl:bh + 1] += w * tri / s

        total = density.sum()
        if total <= 0:
            return None
        density /= total

        prices = pmin + (np.arange(n_bins) + 0.5) * width
        cum = np.cumsum(density)

        def _q(q: float) -> float:
            idx = int(np.searchsorted(cum, q))
            idx = max(0, min(n_bins - 1, idx))
            return float(prices[idx])

        c5, c15, c85, c95 = _q(0.05), _q(0.15), _q(0.85), _q(0.95)
        avg_cost = float((density * prices).sum())
        current_price = float(df["close"].iloc[-1])
        profit_ratio = float(density[prices <= current_price].sum())
        concentration_90 = (c95 - c5) / (c95 + c5) if (c95 + c5) > 0 else 0.0
        concentration_70 = (c85 - c15) / (c85 + c15) if (c85 + c15) > 0 else 0.0

        logger.info(
            "[Fuyao] chip estimate %s: avg=%.2f profit=%.1f%% conc90=%.1f%%",
            stock_code, avg_cost, profit_ratio * 100, concentration_90 * 100,
        )
        return ChipDistribution(
            code=stock_code,
            date=str(df["date"].iloc[-1]) if "date" in df.columns else "",
            source="fuyao_estimate",
            profit_ratio=profit_ratio,
            avg_cost=avg_cost,
            cost_90_low=c5,
            cost_90_high=c95,
            concentration_90=concentration_90,
            cost_70_low=c15,
            cost_70_high=c85,
            concentration_70=concentration_70,
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    fetcher = FuyaoFetcher()
    # 测试日K线
    df = fetcher.get_daily_data("600519", days=10)
    print(f"\n日K线: {len(df)} 行")
    if not df.empty:
        print(df.tail(3).to_string())
    # 测试指数
    indices = fetcher.get_main_indices("cn")
    print(f"\n指数: {len(indices)} 个")
    for idx in indices:
        print(f"  {idx['name']}: {idx['current']} ({idx['change_pct']:+.2f}%)")
