"""纯策略逻辑：不联网、不下单、不持有任何密钥。

输入是配置与组合状态，输出是 OrderIntent 列表；真正下单由 adapter 层负责，
本骨架只配 mock 适配器。所有订单带确定性幂等 client_order_id：
同一意图重复生成得到同一 ID，重试不会重复下单。
"""

import hashlib
import re
from dataclasses import dataclass, field

from config import DEFAULT_PARAMS, StrategyParams

# 稳妥起见禁用的品种：ETF / 杠杆与反向产品示例（非穷举，白名单才是主防线）。
BLOCKED_SYMBOLS = frozenset({
    "SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "TQQQ", "SQQQ",
    "UPRO", "SPXU", "UVXY", "TLT", "GLD", "ARKK",
})
_TICKER_RE = re.compile(r"^[A-Z]{1,5}$")  # 普通股票代码；期权/合约代码会被拒


class StrategyError(ValueError):
    pass


@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: str                 # "buy" | "sell"
    phase: str                # "day1_entry" | "day2_trim" | "stop_loss" | "drawdown_reduce"
    reason: str
    notional_usd: float = None    # 买入金额（二选一）
    quantity: float = None        # 卖出股数
    sell_fraction: float = None   # 或按持仓比例卖出，如 0.5
    seq: int = 0

    @property
    def client_order_id(self) -> str:
        canonical = "|".join([
            self.phase, self.symbol, self.side, str(self.seq),
            f"{self.notional_usd or 0:.2f}",
            f"{self.quantity or 0:.6f}",
            f"{self.sell_fraction or 0:.4f}",
        ])
        digest = hashlib.sha256(canonical.encode()).hexdigest()[:12]
        return f"mf-{self.phase}-{self.symbol}-{self.side}-{digest}"


@dataclass
class Position:
    symbol: str
    quantity: float
    avg_cost: float

    def market_value(self, price: float) -> float:
        return self.quantity * price

    def unrealized_pct(self, price: float) -> float:
        if self.avg_cost <= 0:
            raise StrategyError(f"{self.symbol} 成本价无效")
        return price / self.avg_cost - 1.0


@dataclass
class PortfolioState:
    equity_usd: float
    peak_equity_usd: float
    positions: dict = field(default_factory=dict)  # symbol -> Position
    fills_done: int = 0

    @property
    def drawdown_pct(self) -> float:
        if self.peak_equity_usd <= 0:
            raise StrategyError("峰值净值无效")
        return self.equity_usd / self.peak_equity_usd - 1.0

    def exposure(self, prices: dict) -> float:
        if self.equity_usd <= 0:
            raise StrategyError("净值无效")
        held = sum(p.market_value(prices[p.symbol]) for p in self.positions.values())
        return held / self.equity_usd


# ---------- 白名单与配置校验 ----------

def validate_picks(params: StrategyParams = DEFAULT_PARAMS) -> None:
    picks = params.picks
    if len(picks) != 5:
        raise StrategyError(f"必须正好 5 只股票，当前 {len(picks)} 只")
    if not params.min_exposure <= params.total_exposure <= params.max_exposure:
        raise StrategyError("总仓位必须在 40%-50% 之间")
    seen_symbols, sector_weight = set(), {}
    each = params.total_exposure / len(picks)
    for pick in picks:
        if pick.asset_class != "stock":
            raise StrategyError(f"{pick.symbol} 不是股票品种（{pick.asset_class}），拒绝")
        if not _TICKER_RE.match(pick.symbol):
            raise StrategyError(f"{pick.symbol} 不是普通股票代码，拒绝")
        if pick.symbol in BLOCKED_SYMBOLS:
            raise StrategyError(f"{pick.symbol} 是 ETF/杠杆产品，拒绝")
        if pick.symbol in seen_symbols:
            raise StrategyError(f"{pick.symbol} 重复")
        seen_symbols.add(pick.symbol)
        sector_weight[pick.sector] = sector_weight.get(pick.sector, 0.0) + each
        if sector_weight[pick.sector] > params.max_sector_exposure + 1e-9:
            raise StrategyError(f"行业 {pick.sector} 仓位超过 20%")


def assert_whitelisted(symbol: str, params: StrategyParams = DEFAULT_PARAMS) -> None:
    """下单前最后一道校验：只允许白名单内的股票。"""
    allowed = {p.symbol for p in params.picks}
    if symbol in BLOCKED_SYMBOLS or not _TICKER_RE.match(symbol or ""):
        raise StrategyError(f"{symbol} 不是允许的股票品种")
    if symbol not in allowed:
        raise StrategyError(f"{symbol} 不在白名单内")


# ---------- 建仓与减仓计划 ----------

def build_entry_plan(params: StrategyParams = DEFAULT_PARAMS) -> list:
    """第一天：5 只等权建仓，总仓位 40%-50%。"""
    validate_picks(params)
    each_usd = params.paper_equity_usd * params.total_exposure / len(params.picks)
    return [
        OrderIntent(symbol=p.symbol, side="buy", phase="day1_entry",
                    reason="等权建仓", notional_usd=round(each_usd, 2), seq=i)
        for i, p in enumerate(params.picks)
    ]


def build_day2_trim_plan(params: StrategyParams = DEFAULT_PARAMS) -> list:
    """第二天：5 只各减半，只减不加。"""
    validate_picks(params)
    return [
        OrderIntent(symbol=p.symbol, side="sell", phase="day2_trim",
                    reason="第二天各减半", sell_fraction=0.5, seq=i)
        for i, p in enumerate(params.picks)
    ]


def build_full_plan(params: StrategyParams = DEFAULT_PARAMS) -> list:
    return build_entry_plan(params) + build_day2_trim_plan(params)


def validate_plan(plan: list, params: StrategyParams = DEFAULT_PARAMS) -> None:
    """计划校验：成交笔数、品种、第二天不开新仓、幂等 ID 不重复。"""
    if len(plan) < params.min_fills:
        raise StrategyError(f"计划只有 {len(plan)} 笔，少于至少 {params.min_fills} 笔成交")
    if len(plan) > params.max_fills:
        raise StrategyError(f"计划 {len(plan)} 笔，超过上限 {params.max_fills} 笔")
    ids = [o.client_order_id for o in plan]
    if len(set(ids)) != len(ids):
        raise StrategyError("client_order_id 重复，幂等性被破坏")
    for order in plan:
        assert_whitelisted(order.symbol, params)
        if order.phase == "day2_trim" and order.side != "sell":
            raise StrategyError("第二天只减不加，不允许买入")
        if order.side == "buy" and not (order.notional_usd and order.notional_usd > 0):
            raise StrategyError(f"{order.symbol} 买入金额无效")
        if order.side == "sell" and not (
                (order.quantity and order.quantity > 0)
                or (order.sell_fraction and 0 < order.sell_fraction <= 1)):
            raise StrategyError(f"{order.symbol} 卖出数量/比例无效")


# ---------- 风险规则 ----------

def stop_loss_action(position: Position, price: float,
                     params: StrategyParams = DEFAULT_PARAMS) -> str:
    """单只浮亏 -5% 清仓，-3% 减半，否则持有。不摊平补仓。"""
    pnl = position.unrealized_pct(price)
    if pnl <= params.stop_liquidate_pct:
        return "liquidate"
    if pnl <= params.stop_halve_pct:
        return "halve"
    return "hold"


def stop_loss_orders(state: PortfolioState, prices: dict,
                     params: StrategyParams = DEFAULT_PARAMS) -> list:
    orders = []
    for i, symbol in enumerate(sorted(state.positions)):
        pos = state.positions[symbol]
        action = stop_loss_action(pos, prices[symbol], params)
        if action == "hold" or pos.quantity <= 0:
            continue
        fraction = 1.0 if action == "liquidate" else 0.5
        orders.append(OrderIntent(
            symbol=symbol, side="sell", phase="stop_loss",
            reason=f"单只浮亏触发{'清仓' if action == 'liquidate' else '减半'}",
            sell_fraction=fraction, seq=i))
    return orders


@dataclass
class DrawdownGuard:
    halt_new_buys: bool
    reduce_orders: list


def drawdown_guard(state: PortfolioState, prices: dict,
                   params: StrategyParams = DEFAULT_PARAMS) -> DrawdownGuard:
    """组合回撤 -2% 停加仓；-3.5% 按比例降仓至 <=25%。"""
    dd = state.drawdown_pct
    halt = dd <= params.drawdown_halt_pct
    orders = []
    if dd <= params.drawdown_reduce_pct:
        exposure = state.exposure(prices)
        if exposure > params.reduced_exposure_cap:
            # 每只卖出同一比例，使总仓位降到上限
            sell_frac = 1.0 - params.reduced_exposure_cap / exposure
            for i, symbol in enumerate(sorted(state.positions)):
                if state.positions[symbol].quantity > 0:
                    orders.append(OrderIntent(
                        symbol=symbol, side="sell", phase="drawdown_reduce",
                        reason="组合回撤降仓至25%",
                        sell_fraction=round(sell_frac, 6), seq=i))
    return DrawdownGuard(halt_new_buys=halt, reduce_orders=orders)


def remaining_fills_needed(state: PortfolioState,
                           params: StrategyParams = DEFAULT_PARAMS) -> int:
    return max(0, params.min_fills - state.fills_done)
