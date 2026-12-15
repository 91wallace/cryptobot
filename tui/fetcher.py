import os
import sys
import json
import time
import sqlite3
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"

load_dotenv(BASE_DIR / ".env")


@dataclass
class BotSnapshot:
    bot_running: bool = False
    pid: Optional[int] = None
    uptime_str: str = "N/A"
    memory_str: str = "N/A"
    symbol: str = "SOL/USDT:USDT"
    timeframe: str = "5m"
    strategy_name: str = "lite-3.8"
    strategy_id: str = "apex_dinamics"
    available_strategies: List[Dict[str, Any]] = field(default_factory=list)
    market_type: str = "KuCoin Futures (Cross 5x)"
    price: Optional[float] = None
    balance: Optional[float] = None
    balance_total: Optional[float] = None
    balance_used: Optional[float] = None
    open_position: Optional[Dict[str, Any]] = None
    pnl_today: float = 0.0
    day_str: str = ""
    circuit_breaker_active: bool = False
    circuit_breaker_until: Optional[str] = None
    recent_orders: List[Dict[str, Any]] = field(default_factory=list)
    last_trade: Optional[Dict[str, Any]] = None
    recent_logs: List[str] = field(default_factory=list)
    daily_pnl_history: List[Dict[str, Any]] = field(default_factory=list)
    pnl_30d_usdt: float = 0.0
    pnl_30d_pct: float = 0.0
    pnl_today_pct: float = 0.0
    days_active_str: str = "Últimos 30 dias"
    days_count: int = 1
    wins_count: int = 0
    losses_count: int = 0
    total_trades_count: int = 0
    win_rate_pct: float = 0.0
    unrealized_pnl_usdt: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None
    error_msg: Optional[str] = None
    last_updated: str = ""


# Estratégias aposentadas nunca aparecem no TUI nem no dashboard.
ARCHIVED_STRATEGIES: frozenset[str] = frozenset({"apex_dinamics_grid"})


def available_strategies(symbol: str, timeframe: str) -> List[Dict[str, Any]]:
    """Estratégias que o operador pode selecionar, já sem as arquivadas."""
    candidates = [
        {"id": "apex_dinamics", "name": "Apex Dinamics (Lite-3.8)", "symbol": symbol, "timeframe": timeframe},
        {"id": "news_action", "name": "News Action (Laya S1)", "symbol": "BTC/USDT:USDT", "timeframe": "1m"},
    ]
    return [s for s in candidates if s["id"].strip().lower() not in ARCHIVED_STRATEGIES]


class BotDataFetcher:
    def __init__(self, base_dir: Path = BASE_DIR):
        self.base_dir = base_dir
        self.data_dir = base_dir / "data"
        self.log_dir = base_dir / "logs"
        self._exchange = None
        self._exchange_inited = False
        self._cached_price: Optional[float] = None
        self._cached_balance: Optional[float] = None
        self._cached_balance_total: Optional[float] = None
        self._cached_balance_used: Optional[float] = None

    def _get_exchange(self):
        if not self._exchange_inited:
            try:
                # Add core and strategies to path if not present
                core_path = str(self.base_dir / "core")
                strat_path = str(self.base_dir / "strategies")
                if core_path not in sys.path:
                    sys.path.insert(0, core_path)
                if strat_path not in sys.path:
                    sys.path.insert(0, strat_path)
                from core.exchange import Exchange
                self._exchange = Exchange.from_env()
                self._exchange_inited = True
            except Exception as e:
                self._exchange_inited = False
                self._exchange = None
        return self._exchange

    def get_process_info(self) -> tuple[bool, Optional[int], str, str]:
        pid_file = self.data_dir / "bot.pid"
        if not pid_file.exists():
            return False, None, "Parado", "0 MB"
        
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, 0)
        except (ValueError, OSError, ProcessLookupError):
            return False, None, "Parado", "0 MB"

        # Calculate uptime from /proc
        uptime_str = "Ativo"
        try:
            with open(f"/proc/{pid}/stat", "r") as f:
                stat = f.read().split()
                starttime = int(stat[21])
            with open("/proc/uptime", "r") as f:
                sys_uptime = float(f.read().split()[0])
            clk_tck = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
            proc_uptime = sys_uptime - (starttime / clk_tck)
            days = int(proc_uptime // 86400)
            hours = int((proc_uptime % 86400) // 3600)
            minutes = int((proc_uptime % 3600) // 60)
            if days > 0:
                uptime_str = f"{days}d {hours:02d}h {minutes:02d}m"
            else:
                uptime_str = f"{hours:02d}h {minutes:02d}m"
        except Exception:
            uptime_str = "Ativo"

        # Memory from /proc/status
        mem_str = "N/A"
        try:
            with open(f"/proc/{pid}/status", "r") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        parts = line.split()
                        kb = int(parts[1])
                        mem_str = f"{kb / 1024:.1f} MB"
                        break
        except Exception:
            pass

        return True, pid, uptime_str, mem_str

    def get_market_data(self, symbol: str = "SOL/USDT:USDT") -> tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
        ex = self._get_exchange()
        if not ex:
            return self._cached_price, self._cached_balance, self._cached_balance_total, self._cached_balance_used

        price = self._cached_price
        balance = self._cached_balance
        balance_total = self._cached_balance_total
        balance_used = self._cached_balance_used

        try:
            price = ex.preco_atual(symbol)
            if price:
                self._cached_price = price
        except Exception:
            pass

        try:
            quote = os.getenv("QUOTE_CURRENCY", "USDT")
            livre, total = ex.obter_saldos(quote)
            if livre is not None:
                self._cached_balance = livre
                balance = livre
            if total is not None:
                self._cached_balance_total = total
                balance_total = total
                balance_used = max(0.0, total - (livre or 0.0))
                self._cached_balance_used = balance_used
        except Exception:
            pass

        return price, balance, balance_total, balance_used

    def get_candles(self, symbol: str = "SOL/USDT:USDT", timeframe: str = "5m", limit: int = 60):
        ex = self._get_exchange()
        if not ex:
            return None
        try:
            return ex.buscar_candles(symbol, timeframe, limite=limit)
        except Exception:
            return None

    def get_db_data(self) -> Dict[str, Any]:
        result = {
            "open_position": None,
            "pnl_today": 0.0,
            "day_str": "",
            "circuit_breaker_active": False,
            "circuit_breaker_until": None,
            "recent_orders": [],
            "last_trade": None,
        }
        db_file = self.data_dir / "bot.db"
        if not db_file.exists():
            return result

        try:
            conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=1.0)
            c = conn.cursor()

            # Read estado
            c.execute("SELECT chave, valor FROM estado")
            estados = dict(c.fetchall())

            # Posicao
            pos_raw = estados.get("posicao")
            if pos_raw:
                result["open_position"] = json.loads(pos_raw)

            # Dia
            dia_raw = estados.get("dia")
            if dia_raw:
                dia_data = json.loads(dia_raw)
                result["day_str"] = dia_data.get("dia", "")
                result["pnl_today"] = float(dia_data.get("pnl", 0.0))

            # Circuit breaker
            cb_raw = estados.get("cb")
            if cb_raw:
                cb_data = json.loads(cb_raw)
                suspenso_ate = float(cb_data.get("suspenso_ate", 0.0))
                now_ts = time.time()
                if suspenso_ate > now_ts:
                    result["circuit_breaker_active"] = True
                    dt_until = datetime.fromtimestamp(suspenso_ate, timezone.utc)
                    result["circuit_breaker_until"] = dt_until.strftime("%H:%M UTC")
                else:
                    result["circuit_breaker_active"] = False

            # Ordens recentes com identificação da estratégia
            c.execute("PRAGMA table_info(ordens)")
            ordens_cols = [col[1] for col in c.fetchall()]
            has_strat = "strategy" in ordens_cols

            query = (
                "SELECT id, ts, symbol, side, tipo, papel, amount, price, status, bruto, strategy FROM ordens ORDER BY id DESC LIMIT 10"
                if has_strat
                else "SELECT id, ts, symbol, side, tipo, papel, amount, price, status, bruto, 'apex_dinamics' FROM ordens ORDER BY id DESC LIMIT 10"
            )
            c.execute(query)
            rows = c.fetchall()
            orders = []
            last_trade = None
            for row in rows:
                oid, ts, sym, side, tipo, papel, amount, price, status, bruto, strat = row
                parsed_bruto = {}
                if bruto:
                    try:
                        parsed_bruto = json.loads(bruto)
                    except Exception:
                        pass
                
                # Format timestamp
                ts_clean = ts[:19].replace("T", " ") if ts else ""
                ord_dict = {
                    "id": oid,
                    "ts": ts_clean,
                    "symbol": sym,
                    "side": (side or "").upper(),
                    "tipo": tipo or "",
                    "papel": papel or "",
                    "amount": amount,
                    "price": price,
                    "status": status or "",
                    "strategy": strat or "apex_dinamics",
                    "raw": parsed_bruto
                }
                orders.append(ord_dict)

                if last_trade is None and papel in ("stop_executado", "stop_manual", "alvo"):
                    last_trade = ord_dict

            result["recent_orders"] = orders
            result["last_trade"] = last_trade
            conn.close()
        except Exception:
            pass

        return result

    def get_recent_logs(self, limit: int = 15) -> List[str]:
        log_file = self.log_dir / "bot.log"
        if not log_file.exists():
            return []
        try:
            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
                return [line.strip() for line in lines[-limit:] if line.strip()]
        except Exception:
            return []

    def get_pnl_history(self, current_day: str, pnl_today: float, current_balance: Optional[float]) -> Dict[str, Any]:
        import re
        from datetime import timedelta
        from collections import defaultdict

        daily_trade_pnl: Dict[str, float] = defaultdict(float)
        daily_last_balance: Dict[str, float] = {}
        log_files = sorted(self.log_dir.glob("bot.log*"), reverse=True)

        re_close = re.compile(
            r"^(\d{4}-\d{2}-\d{2})\s+\S+\s+\|\s+INFO\s+\|\s+(?:fimathe|apex_dinamics|bot)\s+\|\s+Posição encerrada.*?PnL bruto:\s*([-\d.]+)\s*\|\s*PnL do dia:\s*([-\d.]+)\s*\|\s*saldo:\s*([-\d.]+)"
        )

        for lf in log_files:
            if lf.name.endswith("stderr.log") or lf.name.endswith("stdout.log"):
                continue
            try:
                with open(lf, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        m = re_close.search(line)
                        if m:
                            day_s, pnl_bruto_s, pnl_dia_s, saldo_s = m.groups()
                            pnl_bruto_val = float(pnl_bruto_s)
                            saldo_val = float(saldo_s)
                            # Acumula a soma real de todos os trades do dia (ganhos e perdas)
                            daily_trade_pnl[day_s] += pnl_bruto_val
                            daily_last_balance[day_s] = saldo_val
            except Exception:
                pass

        daily_records: Dict[str, Dict[str, float]] = {}
        for day_s, pnl_tot in daily_trade_pnl.items():
            daily_records[day_s] = {
                "day": day_s,
                "pnl_usdt": round(pnl_tot, 4),
                "end_balance": daily_last_balance.get(day_s, 0.0),
            }

        # Atualiza o dia atual com a soma dos trades de hoje e saldo da exchange
        if current_day:
            today_real_pnl = daily_trade_pnl.get(current_day)
            if today_real_pnl is None:
                today_real_pnl = pnl_today
            last_known_bal = current_balance
            if (last_known_bal is None or last_known_bal <= 0) and daily_records:
                last_day = sorted(daily_records.keys())[-1]
                last_known_bal = daily_records[last_day]["end_balance"]
            daily_records[current_day] = {
                "day": current_day,
                "pnl_usdt": round(today_real_pnl, 4),
                "end_balance": last_known_bal or 0.0,
            }

        # Filtrar últimos 30 dias
        cutoff_date = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
        sorted_days = [d for d in sorted(daily_records.keys()) if d >= cutoff_date]

        history_list = []
        total_30d_usdt = 0.0
        first_initial_bal = None

        for idx, d in enumerate(sorted_days):
            rec = daily_records[d]
            pnl_u = rec["pnl_usdt"]
            end_b = rec["end_balance"]
            # Saldo inicial do dia = saldo final do dia anterior (se disponível) ou (end_balance - pnl_dia)
            if idx > 0 and daily_records[sorted_days[idx - 1]]["end_balance"] > 0:
                init_b = daily_records[sorted_days[idx - 1]]["end_balance"]
            else:
                init_b = (end_b - pnl_u) if end_b > 0 else 0.0

            if first_initial_bal is None and init_b > 0:
                first_initial_bal = init_b

            pct = (pnl_u / init_b * 100.0) if init_b > 0 else 0.0
            total_30d_usdt += pnl_u
            history_list.append({
                "day": d,
                "pnl_usdt": pnl_u,
                "pnl_pct": pct,
                "end_balance": end_b,
                "init_balance": init_b,
            })

        total_30d_pct = (total_30d_usdt / first_initial_bal * 100.0) if (first_initial_bal and first_initial_bal > 0) else 0.0
        today_pct = 0.0
        for h in history_list:
            if h["day"] == current_day:
                today_pct = h["pnl_pct"]
                break

        # Contagem de Win / Loss a partir dos logs de posições encerradas
        wins = 0
        losses = 0
        re_pnl_bruto = re.compile(r"Posição encerrada.*?PnL bruto:\s*([-\d.]+)")
        for lf in log_files:
            if lf.name.endswith("stderr.log") or lf.name.endswith("stdout.log"):
                continue
            try:
                with open(lf, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        m = re_pnl_bruto.search(line)
                        if m:
                            pnl_val = float(m.group(1))
                            if pnl_val > 0:
                                wins += 1
                            elif pnl_val < 0:
                                losses += 1
            except Exception:
                pass

        total_trades = wins + losses
        win_rate = (wins / total_trades * 100.0) if total_trades > 0 else 0.0
        days_count = len(sorted_days)
        if days_count < 30:
            days_label = f"Desde o início ({days_count} dias)" if days_count > 1 else "Desde o início (1 dia)"
        else:
            days_label = "Últimos 30 dias"

        today_val = daily_records[current_day]["pnl_usdt"] if current_day in daily_records else pnl_today
        return {
            "daily_pnl_history": history_list,
            "pnl_30d_usdt": total_30d_usdt,
            "pnl_30d_pct": total_30d_pct,
            "pnl_today_usdt": today_val,
            "pnl_today_pct": today_pct,
            "days_active_str": days_label,
            "days_count": days_count,
            "wins_count": wins,
            "losses_count": losses,
            "total_trades_count": total_trades,
            "win_rate_pct": win_rate,
        }

    def fetch_snapshot(self, fetch_network: bool = True) -> BotSnapshot:
        running, pid, uptime_str, mem_str = self.get_process_info()
        symbol = os.getenv("SYMBOL", "SOL/USDT:USDT")
        timeframe = os.getenv("TIMEFRAME", "5m")
        strategy_name = "lite-3.8"
        market_type = f"KuCoin {os.getenv('MERCADO_TIPO', 'futures').capitalize()} ({os.getenv('MARGIN_MODE', 'cross').capitalize()} {os.getenv('ALAVANCAGEM_MAX', '5')}x)"

        price, balance, balance_total, balance_used = (None, None, None, None)
        if fetch_network:
            price, balance, balance_total, balance_used = self.get_market_data(symbol)
        else:
            price, balance, balance_total, balance_used = (
                self._cached_price,
                self._cached_balance,
                self._cached_balance_total,
                self._cached_balance_used,
            )

        db_data = self.get_db_data()
        logs = self.get_recent_logs(15)
        # Usa saldo total para manter consistência contábil de patrimônio líquido (equity)
        pnl_stats = self.get_pnl_history(db_data["day_str"], db_data["pnl_today"], balance_total or balance)

        # Se balance ainda não foi preenchido pela rede, tenta recuperar do histórico recente
        if (balance is None or balance <= 0) and pnl_stats.get("daily_pnl_history"):
            last_record = pnl_stats["daily_pnl_history"][-1]
            inferred_bal = last_record.get("end_balance", 0.0)
            if inferred_bal > 0:
                balance = inferred_bal
                balance_total = inferred_bal
                balance_used = 0.0

        # Cálculo de PnL não realizado se houver posição aberta
        unrealized_usdt = None
        unrealized_pct = None
        open_pos = db_data["open_position"]
        if open_pos and price:
            try:
                side = (open_pos.get("side") or "").lower()
                entry_price = float(open_pos.get("entrada", 0.0))
                # 'quantidade' é a quantidade de moedas (ex: 1.59 SOL), enquanto 'amount' é número de contratos (15.9)
                qtd = float(open_pos.get("quantidade") or (open_pos.get("amount", 0.0) * 0.1))
                if entry_price > 0 and qtd > 0:
                    diff = (price - entry_price) if side == "buy" else (entry_price - price)
                    unrealized_usdt = diff * qtd
                    unrealized_pct = (diff / entry_price) * 100.0 * float(os.getenv("ALAVANCAGEM_MAX", "5"))
            except Exception:
                pass

        strat_list = available_strategies(symbol, timeframe)
        active_strat = os.getenv("ESTRATEGIA", "apex_dinamics").strip().lower()
        if active_strat in ARCHIVED_STRATEGIES:
            active_strat = strat_list[0]["id"] if strat_list else "apex_dinamics"

        return BotSnapshot(
            bot_running=running,
            pid=pid,
            uptime_str=uptime_str,
            memory_str=mem_str,
            symbol=symbol,
            timeframe=timeframe,
            strategy_name=strategy_name,
            strategy_id=active_strat,
            available_strategies=strat_list,
            market_type=market_type,
            price=price,
            balance=balance,
            balance_total=balance_total,
            balance_used=balance_used,
            open_position=open_pos,
            pnl_today=pnl_stats.get("pnl_today_usdt", db_data["pnl_today"]),
            day_str=db_data["day_str"],
            circuit_breaker_active=db_data["circuit_breaker_active"],
            circuit_breaker_until=db_data["circuit_breaker_until"],
            recent_orders=db_data["recent_orders"],
            last_trade=db_data["last_trade"],
            recent_logs=logs,
            daily_pnl_history=pnl_stats["daily_pnl_history"],
            pnl_30d_usdt=pnl_stats["pnl_30d_usdt"],
            pnl_30d_pct=pnl_stats["pnl_30d_pct"],
            pnl_today_pct=pnl_stats["pnl_today_pct"],
            days_active_str=pnl_stats.get("days_active_str", "Últimos 30 dias"),
            days_count=pnl_stats.get("days_count", 1),
            wins_count=pnl_stats.get("wins_count", 0),
            losses_count=pnl_stats.get("losses_count", 0),
            total_trades_count=pnl_stats.get("total_trades_count", 0),
            win_rate_pct=pnl_stats.get("win_rate_pct", 0.0),
            unrealized_pnl_usdt=unrealized_usdt,
            unrealized_pnl_pct=unrealized_pct,
            last_updated=datetime.now(timezone.utc).isoformat(),
        )

