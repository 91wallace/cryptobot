"""Suíte de Testes e Simulação de Auditoria da Estratégia 'News Action'.

Valida os 4 pilares solicitados:
  1. Trade Ativo: Entradas direcionais imediatas (BUY/SELL) ao detectar catalisadores de alta confiança.
  2. Proteção de Reversão no Positivo: Encerramento com lucro travado se a posição estiver positiva
     e o Laya detectar alto risco de reversão ou exaustão de movimento.
  3. Circuit Breaker de Emergência: Liquidação preventiva e suspensão em hacks/exploits.
  4. Suporte aos 8 Pares: 2 Majors (BTC, ETH) + 6 Altcoins de Alta Volatilidade (SOL, DOGE, PEPE, WIF, SUI, NEAR).
"""
import sys
import unittest
import pandas as pd
import numpy as np

# Configura caminhos do repositório
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from core.news_collector import NewsSignal, TARGET_SYMBOLS_MAP
from strategies.news_action import (
    NewsActionStrategy,
    NewsActionConfig,
    NewsActionBaseStrategy,
    CryptoNewsEvent,
)
from strategies.base import Direcao, StrategyRegistry


class TestNewsActionStrategy(unittest.TestCase):
    def setUp(self):
        self.strat = NewsActionBaseStrategy(
            min_confidence=0.75,
            reversal_threshold=0.90,
            stop_loss_pct=0.025,
            take_profit_pct=0.060,
        )

        # Cria DataFrame mock de velas de 5m
        datas = pd.date_range("2026-10-23 10:00", periods=20, freq="5min")
        self.df_market = pd.DataFrame({
            "open": np.linspace(150.0, 152.0, 20),
            "high": np.linspace(150.5, 152.8, 20),
            "low": np.linspace(149.8, 151.7, 20),
            "close": np.linspace(150.1, 152.5, 20),
            "volume": np.full(20, 1500.0),
        }, index=datas)

    def test_01_pares_suportados(self):
        """Valida que o mapeamento inclui Majors (BTC, ETH) e até 6 pares voláteis."""
        chaves = list(TARGET_SYMBOLS_MAP.keys())
        self.assertIn("BTC", chaves)
        self.assertIn("ETH", chaves)
        # Altcoins de alta volatilidade
        altcoins = [k for k in chaves if k not in ("BTC", "ETH")]
        self.assertLessEqual(len(altcoins), 6, "Máximo de 6 altcoins de alta volatilidade")
        self.assertEqual(len(chaves), 8, "Total de 8 pares monitorados")
        print("\n[✓ Passo 1]: 8 Pares monitorados validados com sucesso:", chaves)

    def test_02_trade_ativo_bullish_and_bearish(self):
        """Valida Trade Ativo: entradas de compra em Bullish Catalyst e venda em Bearish Shock."""
        # 1. Notícia de Alta
        news_bull = NewsSignal(
            headline="BlackRock announces major Solana Institutional Liquidity Fund",
            source="CryptoPanic",
            published_at="2026-10-23T11:00:00Z",
            timestamp_epoch=1700000000.0,
            affected_symbols=["SOL/USDT"],
            impact="BULLISH_CATALYST",
            confidence=0.92,
            reversal_risk_score=0.20,
            emergency_halt=False,
        )

        self.strat.atualizar_noticia(news_bull)
        sinal = self.strat.avaliar(self.df_market)
        self.assertIsNotNone(sinal)
        self.assertEqual(sinal.direcao, Direcao.COMPRA)
        self.assertGreater(sinal.alvos[0], sinal.preco_entrada)
        self.assertLess(sinal.stop_loss, sinal.preco_entrada)
        print(f"[✓ Passo 2a]: Trade Ativo BUY disparado @ {sinal.preco_entrada:.2f} | Alvo: {sinal.alvos[0]:.2f}")

        # 2. Notícia de Baixa
        news_bear = NewsSignal(
            headline="Regulatory crackdown targets meme tokens liquidity pools",
            source="CryptoPanic",
            published_at="2026-10-23T11:10:00Z",
            timestamp_epoch=1700000600.0,
            affected_symbols=["PEPE/USDT"],
            impact="BEARISH_SHOCK",
            confidence=0.88,
            reversal_risk_score=0.30,
            emergency_halt=False,
        )

        self.strat.atualizar_noticia(news_bear)
        sinal_venda = self.strat.avaliar(self.df_market)
        self.assertIsNotNone(sinal_venda)
        self.assertEqual(sinal_venda.direcao, Direcao.VENDA)
        self.assertLess(sinal_venda.alvos[0], sinal_venda.preco_entrada)
        self.assertGreater(sinal_venda.stop_loss, sinal_venda.preco_entrada)
        print(f"[✓ Passo 2b]: Trade Ativo SELL disparado @ {sinal_venda.preco_entrada:.2f} | Alvo: {sinal_venda.alvos[0]:.2f}")

    def test_03_protecao_reversao_no_positivo(self):
        """Valida que uma ordem no lucro é imediatamente fechada se o Laya acusar alto risco de reversão."""
        class MockPosicao:
            def __init__(self, preco_entrada: float, direcao: str):
                self.preco_entrada = preco_entrada
                self.direcao = direcao

        # Posição comprada em SOL @ 150.00
        posicao = MockPosicao(preco_entrada=150.0, direcao="buy")
        preco_atual_lucro = 153.50  # Lucro de +2.33% (está no positivo!)

        # Caso A: Notícia normal sem risco de reversão -> NÃO deve fechar
        news_normal = NewsSignal(
            headline="Solana daily active addresses hit new milestone",
            source="CryptoPanic",
            published_at="2026-10-23T11:20:00Z",
            timestamp_epoch=1700001200.0,
            affected_symbols=["SOL/USDT"],
            impact="BULLISH_CATALYST",
            confidence=0.85,
            reversal_risk_score=0.25,  # Risco baixo (< 0.90)
            emergency_halt=False,
        )
        deve_fechar_a = self.strat.checar_reversao_positivo(posicao, preco_atual_lucro, news_normal)
        self.assertFalse(deve_fechar_a, "Não deve fechar prematuramente com risco baixo")

        # Caso B: Notícia com alto risco de reversão (exaustão / sell the news)
        news_reversao = NewsSignal(
            headline="Whale deposits 500,000 SOL to Binance after ETF news run-up",
            source="CryptoPanic",
            published_at="2026-10-23T11:25:00Z",
            timestamp_epoch=1700001500.0,
            affected_symbols=["SOL/USDT"],
            impact="NEUTRAL_NOISE",
            confidence=0.70,
            reversal_risk_score=1.45,  # Risco Alto (>= 0.90)
            emergency_halt=False,
        )
        deve_fechar_b = self.strat.checar_reversao_positivo(posicao, preco_atual_lucro, news_reversao)
        self.assertTrue(deve_fechar_b, "DEVE FECHAR IMEDIATAMENTE para travar o lucro no positivo!")

        pnl_pct = (preco_atual_lucro - posicao.preco_entrada) / posicao.preco_entrada
        print(f"[✓ Passo 3]: Proteção de Reversão validada! Lucro travado de +{pnl_pct*100:.2f}% a mercado!")

    def test_04_circuit_breaker_emergencia(self):
        """Valida que notícias de hack/exploit ativam o Circuit Breaker de emergência."""
        news_hack = CryptoNewsEvent(
            ts_event=1700002000000000000,
            ts_init=1700002000150000000,  # +150ms latência simulada
            headline="Major cross-chain bridge exploited, $120M drained from liquidity vaults",
            affected_symbols=["SOL/USDT", "BTC/USDT"],
            impact="BEARISH_SHOCK",
            confidence=0.99,
            reversal_risk_score=1.90,
            emergency_halt=True,  # Flag de parada emergencial
        )

        cfg = NewsActionConfig(instrument_id="SOLUSDT-PERP.BINANCE")
        nautilus_strat = NewsActionStrategy(cfg)
        nautilus_strat.posicao_ativa = "COMPRA"
        nautilus_strat.preco_entrada = 150.0

        # Dispara o evento de notícia
        nautilus_strat.on_custom_data(news_hack)

        # Valida que o Circuit Breaker suspendeu novas entradas
        self.assertGreater(nautilus_strat.suspenso_ate_ts, 0.0)
        self.assertIsNone(nautilus_strat.posicao_ativa, "A posição deve ser liquidada imediatamente a mercado!")
        print("[✓ Passo 4]: Circuit Breaker de Emergência validado com sucesso!")

    def test_05_dynamic_atr_stop_loss_and_take_profit(self):
        """Valida que o Stop Loss e Take Profit são ajustados dinamicamente com base no ATR."""
        strat_atr = NewsActionBaseStrategy(
            min_confidence=0.75,
            modo_stop_take="ATR_DINAMICO",
            atr_periodo=14,
            atr_multiplicador_stop=2.5,
            atr_multiplicador_take=5.0,
            min_stop_loss_pct=0.015,
            max_stop_loss_pct=0.035,
            min_take_profit_pct=0.030,
            max_take_profit_pct=0.080,
        )

        news = NewsSignal(
            headline="Bitcoin reaches new institutional adoption milestone",
            source="CryptoPanic",
            published_at="2026-10-23T12:00:00Z",
            timestamp_epoch=1700003000.0,
            affected_symbols=["BTC/USDT"],
            impact="BULLISH_CATALYST",
            confidence=0.95,
            reversal_risk_score=0.10,
            emergency_halt=False,
        )

        strat_atr.atualizar_noticia(news)
        sinal = strat_atr.avaliar(self.df_market)
        self.assertIsNotNone(sinal)
        stop_pct = sinal.grade["stop_pct"]
        take_pct = sinal.grade["take_pct"]

        self.assertGreaterEqual(stop_pct, strat_atr.min_stop_loss_pct)
        self.assertLessEqual(stop_pct, strat_atr.max_stop_loss_pct)
        self.assertGreaterEqual(take_pct, strat_atr.min_take_profit_pct)
        self.assertLessEqual(take_pct, strat_atr.max_take_profit_pct)

        # Verifica proporção risco/retorno (take deve ser ~2x o stop)
        self.assertGreater(take_pct, stop_pct)
        print(
            f"[✓ Passo 5]: Stop Dinâmico por ATR validado com sucesso! "
            f"Stop: {stop_pct*100:.2f}% | Take: {take_pct*100:.2f}% (Risco/Retorno ~ 1:{take_pct/stop_pct:.1f})"
        )

    def test_06_gatilho_exaustao_neural_laya(self):
        """Valida os 2 estágios do Gatilho de Exaustão Neural Laya (Aperto de Trailing e Fechamento)."""
        cfg = NewsActionConfig(instrument_id="BTCUSDT-PERP.BINANCE", reversal_risk_threshold=0.85, reversal_risk_tightening_threshold=0.65)
        strat = NewsActionStrategy(cfg)
        strat.posicao_ativa = "COMPRA"
        strat.preco_entrada = 80000.0
        strat.max_preco_atingido = 83000.0  # Lucro de +3.75%
        strat.trailing_distance_pct_atual = 0.024  # Distância normal 2.4%
        strat.stop_loss_atual = 83000.0 * (1.0 - 0.024)  # 81008.0

        # Estágio 1: Exaustão Moderada (Risco 0.72) -> Aperta o Trailing Stop
        news_alerta = CryptoNewsEvent(
            headline="Whale exchange inflows surge near resistance level",
            affected_symbols="BTC/USDT",
            impact="NEUTRAL_NOISE",
            confidence=0.70,
            reversal_risk_score=0.72,
        )
        strat.on_custom_data(news_alerta)
        self.assertIsNotNone(strat.posicao_ativa, "Posição continua aberta no estágio 1")
        # Distância apertada em 40% (0.024 * 0.40 = 0.0096) -> Stop sobe para ~82203
        novo_stop_esperado = 83000.0 * (1.0 - (0.024 * 0.40))
        self.assertAlmostEqual(strat.stop_loss_atual, novo_stop_esperado, places=1)
        self.assertTrue(strat.trailing_ativo)
        print(f"[✓ Passo 6a]: Gatilho de Exaustão Neural Nível 1 validado! Trailing apertado para {strat.stop_loss_atual:.2f}")

        # Estágio 2: Exaustão Crítica (Risco 0.92) -> Encerra Imediatamente no Lucro
        news_critica = CryptoNewsEvent(
            headline="Massive sell wall executed at 84k, sharp sell-off triggered",
            affected_symbols="BTC/USDT",
            impact="BEARISH_SHOCK",
            confidence=0.89,
            reversal_risk_score=0.92,
        )
        strat.on_custom_data(news_critica)
        self.assertIsNone(strat.posicao_ativa, "Posição deve ser fechada imediatamente no estágio 2!")
        self.assertEqual(strat.exit_counts.get("REVERSAL_RISK_PROFIT_PROTECTION"), 1)
        print(f"[✓ Passo 6b]: Gatilho de Exaustão Neural Nível 2 validado! Lucro travado no topo a mercado!")


if __name__ == "__main__":
    print("=" * 70)
    print("🧪 EXECUTANDO SUÍTE DE TESTES E AUDITORIA DA ESTRATÉGIA 'NEWS ACTION'")
    print("=" * 70)
    unittest.main()
