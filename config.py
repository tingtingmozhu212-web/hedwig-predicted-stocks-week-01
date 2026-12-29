"""参赛配置（占位）。

股票名单只是不同行业大盘股的示例占位，开赛前必须按当日新闻复筛：
避开财报日、小盘、生物科技、meme、高波动新闻股，并经宝贝过目后替换。
本文件不含任何账号、密钥或真实持仓信息。
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class StockPick:
    symbol: str
    sector: str
    asset_class: str = "stock"  # 只允许股票，见 strategy 白名单校验


# 占位示例：科技 / 金融 / 医疗 / 必需消费 / 能源，各一只。
PLACEHOLDER_PICKS = (
    StockPick("MSFT", "technology"),
    StockPick("JPM", "financials"),
    StockPick("UNH", "healthcare"),
    StockPick("PG", "consumer_staples"),
    StockPick("XOM", "energy"),
)


@dataclass(frozen=True)
class StrategyParams:
    paper_equity_usd: float = 100_000.0
    total_exposure: float = 0.45        # 总仓位 40%-50%，默认 45%
    min_exposure: float = 0.40
    max_exposure: float = 0.50
    max_sector_exposure: float = 0.20   # 单行业 <= 20%
    stop_halve_pct: float = -0.03       # 单只浮亏 -3% 减半
    stop_liquidate_pct: float = -0.05   # 单只浮亏 -5% 清仓
    drawdown_halt_pct: float = -0.02    # 组合回撤 -2% 停止加仓
    drawdown_reduce_pct: float = -0.035  # 组合回撤 -3.5% 降仓
    reduced_exposure_cap: float = 0.25  # 降仓至 <=25%
    min_fills: int = 10                 # 至少 10 次成交
    max_fills: int = 12                 # 总成交控制在 10-12 笔
    picks: tuple = PLACEHOLDER_PICKS


DEFAULT_PARAMS = StrategyParams()
