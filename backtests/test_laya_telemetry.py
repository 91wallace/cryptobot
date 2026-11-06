"""Suíte de Testes Unitários da Telemetria e Retroalimentação Contínua do Laya System 1.

Valida:
  1. Rastreamento de MFE (Max Favorable Excursion) e MAE (Max Adverse Excursion)
  2. Gravação de Trades Vencedores no formato SFT / LoRA para ModernBERT
  3. Calibração de Falsos Catalisadores (Stop Loss) com conversão para NEUTRAL_NOISE e Veto
  4. Validação de Fechamento por Exaustão Neural (Score 0.90)
  5. Exportação e Resumo Estatístico do Dataset
  6. Integração fim a fim com a classe NewsActionStrategy
"""

import sys
import unittest
import tempfile
import json
from pathlib import Path

# Inclusão de caminhos
BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from core.laya_telemetry import (
    LayaTradeFeedbackCollector,
    ActiveTradeContext,
    TradeOutcome,
)
from strategies.news_action import (
    NewsActionStrategy,
    NewsActionConfig,
    NewsActionBaseStrategy,
    CryptoNewsEvent,
)
from strategies.base import BaseStrategy, StrategyRegistry
from strategies.strategy import EstrategiaFimathe
from strategies.trend_flow import TrendFlowStrategy
from strategies.fimathe_consolidado import EstrategiaFimatheConsolidado


class TestLayaTelemetry(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)
        self.feedback_file = self.tmp_path / "feedback_test.jsonl"
        self.training_file = self.tmp_path / "training_test.jsonl"

        self.collector = LayaTradeFeedbackCollector(
            feedback_file=self.feedback_file,
            training_file=self.training_file,
            enable_system1_memory=False, # Modo isolado para testes
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_01_rastreamento_mfe_mae_runner(self):
        """Valida cálculo de MFE e MAE para trade vencedor que pegou expansão."""
        ctx = self.collector.start_trade(
            symbol="BTC/USDT",
            direction="COMPRA",
            entry_price=80000.0,
            headline="ETF de Bitcoin registra entrada recorde de US$ 1.5 bilhão",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.94,
            reversal_risk_score=0.10,
            trade_id="t_runner_01",
        )
        self.assertEqual(ctx.trade_id, "t_runner_01")

        # Atualiza preços: Preço sobe para 84.000 (MFE +5%) com drawdown leve a 79.600 (MAE -0.5%)
        self.collector.update_trade_price("t_runner_01", high=84000.0, low=79600.0, close=83500.0)

        # Fecha no Trailing Stop a 83.200 (+4.0%)
        outcome = self.collector.close_trade(
            trade_id="t_runner_01",
            exit_price=83200.0,
            exit_reason="TRAILING_STOP",
            realized_pnl_usdt=40.0,
        )

        self.assertIsNotNone(outcome)
        self.assertEqual(outcome.realized_pnl_pct, 0.04)
        self.assertEqual(outcome.mfe_pct, 0.05)
        self.assertEqual(outcome.mae_pct, -0.005)
        self.assertTrue(outcome.success)
        self.assertEqual(outcome.laya_feedback_label, "SUPER_RUNNER_TRAILING_SUCCESS")
        self.assertGreater(outcome.reward_score, 0.03)

        # Valida gravação no arquivo de treino
        self.assertTrue(self.training_file.exists())
        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["answers"]["impact_direction"]["choice"], "BULLISH_CATALYST")
        print("\n[✓ Teste Telemetria 1]: MFE/MAE de Runner calculado e persistido com sucesso!")

    def test_02_calibracao_falso_catalisador_stop_loss(self):
        """Valida que trade de stop loss calibra o impacto para NEUTRAL_NOISE com confiança 0.50."""
        ctx = self.collector.start_trade(
            symbol="BTC/USDT",
            direction="VENDA",
            entry_price=80000.0,
            headline="Rumores sobre venda judicial de tokens",
            predicted_impact="BEARISH_SHOCK",
            confidence=0.85,
            reversal_risk_score=0.20,
            trade_id="t_stopped_02",
        )

        # Mercado sobe e bate no Stop Loss a 81.600 (-2.0%)
        self.collector.update_trade_price("t_stopped_02", high=81700.0, low=79900.0, close=81600.0)
        outcome = self.collector.close_trade(
            trade_id="t_stopped_02",
            exit_price=81600.0,
            exit_reason="STOP_LOSS",
            realized_pnl_usdt=-20.0,
        )

        self.assertIsNotNone(outcome)
        self.assertEqual(outcome.realized_pnl_pct, -0.02)
        self.assertFalse(outcome.success)
        self.assertEqual(outcome.laya_feedback_label, "FALSE_CATALYST_STOPPED_OUT")

        # No dataset de treino, deve calibrar a manchete falsa para NEUTRAL_NOISE
        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["answers"]["impact_direction"]["choice"], "NEUTRAL_NOISE")
        self.assertEqual(lines[0]["answers"]["impact_direction"]["confidence"], 0.50)
        print("[✓ Teste Telemetria 2]: Falso catalisador calibrado para NEUTRAL_NOISE no dataset!")

    def test_03_fechamento_exaustao_neural_score_090(self):
        """Valida que fechamento preventivo por risco de reversão reforça score de exaustão em 0.90."""
        ctx = self.collector.start_trade(
            symbol="BTC/USDT",
            direction="COMPRA",
            entry_price=80000.0,
            headline="Alta expressiva do BTC atinge máxima semanal",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.88,
            reversal_risk_score=0.30,
            trade_id="t_exhaustion_03",
        )

        self.collector.record_exhaustion_alert("t_exhaustion_03", stage=1, reversal_risk_score=0.68)
        self.collector.record_exhaustion_alert("t_exhaustion_03", stage=2, reversal_risk_score=0.88)

        # Fecha a mercado para salvar lucro a 82.500 (+3.12%)
        outcome = self.collector.close_trade(
            trade_id="t_exhaustion_03",
            exit_price=82500.0,
            exit_reason="REVERSAL_RISK_PROFIT_PROTECTION",
            realized_pnl_usdt=31.25,
        )

        self.assertIsNotNone(outcome)
        self.assertEqual(outcome.laya_feedback_label, "EXHAUSTION_EXIT_PROFIT_LOCKED")
        self.assertTrue(outcome.trailing_tightened)
        self.assertEqual(outcome.exhaustion_alerts_count, 2)

        # No dataset, o reversal_risk deve ser reforçado para 0.90
        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(lines[0]["answers"]["reversal_risk"]["score"], 0.90)
        print("[✓ Teste Telemetria 3]: Exaustão neural validada e reforçada com score 0.90!")

    def test_04_resumo_estatistico_dataset(self):
        """Valida agregação estatística de vitórias, derrotas e win rate."""
        # Cria 3 trades: 2 gains e 1 loss
        for i, pnl in enumerate([0.04, -0.015, 0.02]):
            t_id = f"t_stat_{i}"
            self.collector.start_trade(
                symbol="BTC/USDT",
                direction="COMPRA",
                entry_price=80000.0,
                headline=f"Notícia de teste {i}",
                predicted_impact="BULLISH_CATALYST",
                confidence=0.85,
                trade_id=t_id,
            )
            exit_p = 80000.0 * (1.0 + pnl)
            motivo = "TRAILING_STOP" if pnl > 0 else "STOP_LOSS"
            self.collector.close_trade(t_id, exit_price=exit_p, exit_reason=motivo)

        stats = self.collector.export_dataset_summary()
        self.assertEqual(stats["total_trades"], 3)
        self.assertEqual(stats["vitorias"], 2)
        self.assertEqual(stats["derrotas"], 1)
        self.assertAlmostEqual(stats["win_rate"], 66.7, places=1)
        self.assertAlmostEqual(stats["total_pnl_pct"], 4.5, places=1)
        print(f"[✓ Teste Telemetria 4]: Resumo estatístico do dataset validado: {stats}")

    def test_05_integracao_news_action_strategy(self):
        """Valida que NewsActionStrategy envia telemetria corretamente no fechamento."""
        cfg = NewsActionConfig(
            instrument_id="BTCUSDT-PERP.BINANCE",
            telemetria_collector=self.collector,
        )
        strat = NewsActionStrategy(cfg)

        # Inicia trade via telemetria
        ctx = self.collector.start_trade(
            symbol="BTCUSDT-PERP.BINANCE",
            direction="COMPRA",
            entry_price=80000.0,
            headline="Acordo histórico de adoção institucional",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.90,
            reversal_risk_score=0.20,
        )
        strat.trade_id_ativo = ctx.trade_id
        strat.posicao_ativa = "COMPRA"
        strat.preco_entrada = 80000.0
        strat.max_preco_atingido = 83500.0
        strat.stop_loss_atual = 82800.0

        # Fecha a mercado por Trailing Stop
        strat._fechar_posicao_a_mercado("TRAILING_STOP")

        self.assertIsNone(strat.posicao_ativa)
        self.assertIsNone(strat.trade_id_ativo)

        # Valida que foi registrado pelo collector
        self.assertTrue(self.feedback_file.exists())
        with open(self.feedback_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["exit_reason"], "TRAILING_STOP")
        self.assertEqual(lines[0]["exit_price"], 82800.0)
        print("[✓ Teste Telemetria 5]: NewsActionStrategy integrado à telemetria com sucesso!")

    def test_06_identificacao_estrategia_ativo_venue(self):
        """Valida identificação da estratégia (strategy_id), ativo (asset) e venue em todo o fluxo."""
        ctx = self.collector.start_trade(
            symbol="SOL/USDT:USDT",
            direction="COMPRA",
            entry_price=150.0,
            headline="Solana processa recorde de transações sem interrupção",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.92,
            strategy_id="STRAT_APEX_DINAMICS_V1",
            strategy_name="apex_dinamics",
            exchange="kucoin",
            market_type="futures",
            trade_id="t_strat_06",
        )

        self.assertEqual(ctx.strategy_id, "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(ctx.strategy_name, "apex_dinamics")
        self.assertEqual(ctx.asset, "SOL")
        self.assertEqual(ctx.exchange, "kucoin")
        self.assertEqual(ctx.market_type, "futures")
        self.assertEqual(ctx.venue, "kucoin_futures")

        # Atualiza preços e fecha
        self.collector.update_trade_price("t_strat_06", high=157.5, low=149.0, close=156.0)
        outcome = self.collector.close_trade(
            trade_id="t_strat_06",
            exit_price=156.0,
            exit_reason="TAKE_PROFIT",
            realized_pnl_usdt=60.0,
        )

        self.assertIsNotNone(outcome)
        self.assertEqual(outcome.strategy_id, "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(outcome.strategy_name, "apex_dinamics")
        self.assertEqual(outcome.asset, "SOL")
        self.assertEqual(outcome.venue, "kucoin_futures")

        # Verifica persistência no dataset de treino Laya
        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        record = lines[0]
        self.assertEqual(record["state"]["strategy_id"], "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(record["state"]["asset"], "SOL")
        self.assertEqual(record["state"]["venue"], "kucoin_futures")
        self.assertEqual(record["meta"]["strategy_id"], "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(record["meta"]["asset"], "SOL")
        self.assertEqual(record["meta"]["venue"], "kucoin_futures")
        self.assertEqual(record["meta"]["symbol"], "SOL/USDT:USDT")

        # Verifica resumo estatístico segmentado
        stats = self.collector.export_dataset_summary()
        self.assertIn("STRAT_APEX_DINAMICS_V1", stats["trades_por_estrategia"])
        self.assertEqual(stats["trades_por_estrategia"]["STRAT_APEX_DINAMICS_V1"], 1)
        self.assertEqual(stats["trades_por_ativo"]["SOL"], 1)
        self.assertEqual(stats["trades_por_venue"]["kucoin_futures"], 1)
        print("[✓ Teste Telemetria 6]: Identificação de Strategy ID, Ativo e Venue validada com sucesso!")

    def test_07_record_trade_outcome_direto(self):
        """Valida gravação direta de TradeOutcome (orquestrador main.py) com auto-resolução."""
        outcome = TradeOutcome(
            trade_id="t_direct_07",
            symbol="BTC/USDT:USDT",
            direction="COMPRA",
            entry_price=80000.0,
            exit_price=82000.0,
            entry_time=1000.0,
            exit_time=1200.0,
            duration_seconds=200.0,
            headline="Operação COMPRA em BTC/USDT:USDT encerrada via ALVO",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.85,
            initial_reversal_risk=0.20,
            highest_price=82500.0,
            lowest_price=79800.0,
            mfe_pct=0.031,
            mae_pct=-0.0025,
            realized_pnl_pct=0.025,
            realized_pnl_usdt=25.0,
            exit_reason="ALVO",
            trailing_tightened=False,
            exhaustion_alerts_count=0,
            reward_score=0.022,
            success=True,
            laya_feedback_label="CLEAN_CATALYST_TARGET_HIT",
            strategy_id="STRAT_APEX_DINAMICS_V1",
            strategy_name="apex_dinamics",
        )

        self.collector.record_trade_outcome(outcome)

        # Checa que os campos derivados foram auto-preenchidos
        self.assertEqual(outcome.asset, "BTC")
        self.assertEqual(outcome.exchange, "kucoin")
        self.assertEqual(outcome.market_type, "futures")
        self.assertEqual(outcome.venue, "kucoin_futures")

        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["meta"]["strategy_id"], "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(lines[0]["meta"]["asset"], "BTC")
        self.assertEqual(lines[0]["meta"]["venue"], "kucoin_futures")
        print("[✓ Teste Telemetria 7]: Inserção direta via record_trade_outcome validada!")

    def test_08_padrao_id_estrategias(self):
        """Valida que todas as estratégias do sistema possuem strategy_id no padrão canônico."""
        estrategias = [
            (BaseStrategy, "STRAT_BASE"),
            (EstrategiaFimathe, "STRAT_APEX_DINAMICS_V1"),
            (TrendFlowStrategy, "STRAT_TREND_FLOW_V1"),
            (NewsActionBaseStrategy, "STRAT_NEWS_ACTION_V1"),
            (EstrategiaFimatheConsolidado, "STRAT_FIMATHE_CONSOLIDADO_V1"),
        ]

        for cls, expected_id in estrategias:
            self.assertTrue(hasattr(cls, "strategy_id"), f"{cls.__name__} não possui strategy_id")
            self.assertTrue(cls.strategy_id.startswith("STRAT_"), f"{cls.strategy_id} não segue o padrão STRAT_")
            self.assertEqual(cls.strategy_id, expected_id)

        # Valida consulta dinâmica via StrategyRegistry
        self.assertEqual(StrategyRegistry.get_strategy_id("apex_dinamics"), "STRAT_APEX_DINAMICS_V1")
        self.assertEqual(StrategyRegistry.get_strategy_id("trend_flow"), "STRAT_TREND_FLOW_V1")
        self.assertEqual(StrategyRegistry.get_strategy_id("news_action"), "STRAT_NEWS_ACTION_V1")
        self.assertEqual(StrategyRegistry.get_strategy_id("fimathe_consolidado"), "STRAT_FIMATHE_CONSOLIDADO_V1")
        self.assertEqual(StrategyRegistry.get_strategy_id("estrategia_inexistente"), "STRAT_UNKNOWN")
        print("[✓ Teste Telemetria 8]: Padrão de strategy_id e StrategyRegistry validados com sucesso!")

    def test_09_novas_metricas_corretora_timing_microestrutura(self):
        """Valida que todas as métricas avançadas (corretora, timing, microestrutura, regime) são salvas."""
        ctx = self.collector.start_trade(
            symbol="SOL/USDT:USDT",
            direction="COMPRA",
            entry_price=150.0,
            headline="ETF da Solana avança na SEC com apoio de formadores de mercado",
            predicted_impact="BULLISH_CATALYST",
            confidence=0.95,
            stop_loss_initial=147.0,
            take_profit_initial=156.0,
            trade_id="t_adv_09",
            strategy_id="STRAT_NEWS_ACTION_V1",
            strategy_name="news_action",
            broker="KuCoin",
            broker_mode="live",
            timeframe="15m",
            market_regime="TENDENCIA_ALTA",
            volatility_atr_pct=0.021,
            btc_correlation_regime="BTC_BULL_EXPANSION",
            volume_surge_ratio=2.8,
            slippage_pct=0.0004,
            order_type="MARKET_TAKER",
            news_latency_seconds=12.5,
            news_source="Bloomberg",
            specific_vs_market_wide="SPECIFIC_ASSET",
            leverage=10.0,
        )

        self.assertEqual(ctx.broker, "KuCoin")
        self.assertEqual(ctx.broker_mode, "live")
        self.assertEqual(ctx.timeframe, "15m")
        self.assertEqual(ctx.market_regime, "TENDENCIA_ALTA")
        self.assertEqual(ctx.volatility_atr_pct, 0.021)
        self.assertEqual(ctx.btc_correlation_regime, "BTC_BULL_EXPANSION")
        self.assertEqual(ctx.volume_surge_ratio, 2.8)
        self.assertEqual(ctx.news_latency_seconds, 12.5)
        self.assertEqual(ctx.news_source, "Bloomberg")
        self.assertEqual(ctx.planned_rr_ratio, 2.0)

        # Atualiza cotações
        self.collector.update_trade_price("t_adv_09", high=156.5, low=149.5, close=156.0)

        # Fecha posição
        outcome = self.collector.close_trade(
            trade_id="t_adv_09",
            exit_price=156.0,
            exit_reason="TAKE_PROFIT",
            realized_pnl_usdt=60.0,
        )

        self.assertIsNotNone(outcome)
        self.assertEqual(outcome.broker, "KuCoin")
        self.assertEqual(outcome.broker_mode, "live")
        self.assertEqual(outcome.timeframe, "15m")
        self.assertEqual(outcome.market_regime, "TENDENCIA_ALTA")
        self.assertEqual(outcome.volatility_atr_pct, 0.021)
        self.assertEqual(outcome.btc_correlation_regime, "BTC_BULL_EXPANSION")
        self.assertEqual(outcome.volume_surge_ratio, 2.8)
        self.assertEqual(outcome.slippage_pct, 0.0004)
        self.assertEqual(outcome.news_latency_seconds, 12.5)
        self.assertEqual(outcome.news_source, "Bloomberg")
        self.assertEqual(outcome.specific_vs_market_wide, "SPECIFIC_ASSET")
        self.assertEqual(outcome.leverage, 10.0)
        self.assertEqual(outcome.planned_rr_ratio, 2.0)
        self.assertGreater(outcome.realized_rr_ratio, 0.0)
        self.assertGreaterEqual(outcome.time_to_mfe_seconds, 0.0)
        self.assertGreater(outcome.mfe_mae_ratio, 0.0)
        self.assertIn(outcome.session_utc, ("ASIA", "LONDON", "NEW_YORK", "WEEKEND"))
        self.assertTrue(0 <= outcome.hour_of_day <= 23)

        # Verifica integridade do dataset ModernBERT / SFT
        with open(self.training_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        rec = lines[0]
        # State
        self.assertEqual(rec["state"]["broker"], "KuCoin")
        self.assertEqual(rec["state"]["broker_mode"], "live")
        self.assertEqual(rec["state"]["timeframe"], "15m")
        self.assertEqual(rec["state"]["market_regime"], "TENDENCIA_ALTA")
        self.assertEqual(rec["state"]["volatility_atr_pct"], 0.021)
        self.assertEqual(rec["state"]["news_source"], "Bloomberg")
        # Meta
        self.assertEqual(rec["meta"]["broker"], "KuCoin")
        self.assertEqual(rec["meta"]["news_latency_seconds"], 12.5)
        self.assertEqual(rec["meta"]["volume_surge_ratio"], 2.8)
        self.assertEqual(rec["meta"]["planned_rr_ratio"], 2.0)

        # Verifica resumo do dataset
        stats = self.collector.export_dataset_summary()
        self.assertEqual(stats["trades_por_corretora"]["KuCoin"], 1)
        self.assertIn("media_time_to_mfe_seconds", stats)
        self.assertIn("media_mfe_mae_ratio", stats)
        print("[✓ Teste Telemetria 9]: Novas métricas de Corretora, Timing, Microestrutura e Regime 100% validadas!")


if __name__ == "__main__":
    print("=" * 70)
    print("🧪 EXECUTANDO SUÍTE DE TESTES DA TELEMETRIA & TREINAMENTO LAYA")
    print("=" * 70)
    unittest.main()
