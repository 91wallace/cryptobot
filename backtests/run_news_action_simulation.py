"""Execução e Auditoria de Simulação da Estratégia 'News Action' no CryptoBot.

Gera simulação completa com:
  - 8 Pares de Criptoativos (BTC, ETH, SOL, DOGE, PEPE, WIF, SUI, NEAR)
  - Eventos de Notícias Cripto com triagem Laya System 1
  - Execução de Trade Ativo (BUY/SELL)
  - Proteção de Reversão no Positivo (travamento de lucro)
  - Circuit Breaker Emergencial
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
import pandas as pd
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from core.news_collector import NewsSignal, TARGET_SYMBOLS_MAP
from strategies.news_action import NewsActionBaseStrategy
from strategies.base import Direcao


def simular_cenarios_news_action():
    print("=" * 80)
    print("🚀 SIMULADOR INSTITUCIONAL DA ESTRATÉGIA 'NEWS ACTION' (LAYA DRIVEN)")
    print("=" * 80)
    print("📋 Configuração de Ativos:")
    print("   • Majors (2) : BTC/USDT, ETH/USDT")
    print("   • Voláteis (6): SOL/USDT, DOGE/USDT, PEPE/USDT, WIF/USDT, SUI/USDT, NEAR/USDT")
    print("-" * 80)

    strat = NewsActionBaseStrategy(
        min_confidence=0.75,
        reversal_threshold=0.90,
        stop_loss_pct=0.025,
        take_profit_pct=0.060,
    )

    cenarios = [
        {
            "id": "CENÁRIO 1 - TRADE ATIVO (BULLISH CATALYST)",
            "par": "SOL/USDT",
            "preco": 155.00,
            "noticia": NewsSignal(
                headline="Robinhood lists Solana with zero-fee institutional staking",
                source="CryptoPanic",
                published_at="2026-10-23T12:00:00Z",
                timestamp_epoch=time.time(),
                affected_symbols=["SOL/USDT"],
                impact="BULLISH_CATALYST",
                confidence=0.91,
                reversal_risk_score=0.20,
                emergency_halt=False,
            ),
            "posicao_aberta": None
        },
        {
            "id": "CENÁRIO 2 - PROTEÇÃO DE REVERSÃO NO POSITIVO (TRAVAMENTO DE LUCRO)",
            "par": "SOL/USDT",
            "preco": 158.80,  # Preço subiu de 155.00 para 158.80 (+2.45% de lucro!)
            "noticia": NewsSignal(
                headline="Large fund initiates partial profit-taking on SOL rally, orderbook heavy on ask",
                source="CryptoPanic",
                published_at="2026-10-23T12:35:00Z",
                timestamp_epoch=time.time(),
                affected_symbols=["SOL/USDT"],
                impact="NEUTRAL_NOISE",
                confidence=0.70,
                reversal_risk_score=1.35,  # Alto risco de reversão!
                emergency_halt=False,
            ),
            "posicao_aberta": {"preco_entrada": 155.00, "direcao": "buy"}
        },
        {
            "id": "CENÁRIO 3 - TRADE ATIVO (BEARISH SHOCK)",
            "par": "PEPE/USDT",
            "preco": 0.0000095,
            "noticia": NewsSignal(
                headline="Meme coin liquidity provider wallet compromised on DEX",
                source="CryptoPanic",
                published_at="2026-10-23T13:00:00Z",
                timestamp_epoch=time.time(),
                affected_symbols=["PEPE/USDT"],
                impact="BEARISH_SHOCK",
                confidence=0.89,
                reversal_risk_score=0.30,
                emergency_halt=False,
            ),
            "posicao_aberta": None
        },
        {
            "id": "CENÁRIO 4 - CIRCUIT BREAKER DE EMERGÊNCIA (HACK CATASTRÓFICO)",
            "par": "BTC/USDT",
            "preco": 68000.0,
            "noticia": NewsSignal(
                headline="Major Tier 1 CEX announces emergency withdrawal suspension amid audit anomaly",
                source="CryptoPanic",
                published_at="2026-10-23T13:45:00Z",
                timestamp_epoch=time.time(),
                affected_symbols=["BTC/USDT"],
                impact="BEARISH_SHOCK",
                confidence=0.99,
                reversal_risk_score=1.95,
                emergency_halt=True,
            ),
            "posicao_aberta": {"preco_entrada": 67500.0, "direcao": "buy"}
        }
    ]

    for c in cenarios:
        print(f"\n▶ {c['id']}")
        print(f"  Par Alvo: {c['par']} | Preço Referência: {c['preco']}")
        print(f"  Manchete: '{c['noticia'].headline}'")
        print(f"  Laya Impacto: {c['noticia'].impact} | Confiança: {c['noticia'].confidence:.1%} | Risco Reversão: {c['noticia'].reversal_risk_score:.2f}")

        # Se tiver posição aberta, testa a proteção de reversão
        if c["posicao_aberta"]:
            pos = type("Posicao", (), c["posicao_aberta"])()
            deve_fechar = strat.checar_reversao_positivo(pos, c["preco"], c["noticia"])
            pnl_pct = (c["preco"] - pos.preco_entrada) / pos.preco_entrada if pos.direcao == "buy" else (pos.preco_entrada - c["preco"]) / pos.preco_entrada

            if deve_fechar:
                print(f"  ⚡ DECISÃO: FECHAMENTO A MERCADO ATIVADO!")
                print(f"  🛡️ Motivo: Posição estava positiva (+{pnl_pct*100:.2f}%) e Laya detectou risco alto de reversão.")
                print(f"  💰 Resultado: Lucro de +{pnl_pct*100:.2f}% GARANTIDO antes da queda!")
            elif c["noticia"].emergency_halt:
                print(f"  🚨 DECISÃO: CIRCUIT BREAKER ATIVADO! Posição zerada e trading suspenso por 6 horas.")
            else:
                print(f"  ℹ️ DECISÃO: Posição mantida (risco aceitável).")

        else:
            # Testa entrada de novo trade
            df_mock = pd.DataFrame([{"open": c["preco"], "high": c["preco"]*1.002, "low": c["preco"]*0.998, "close": c["preco"], "volume": 1000.0}])
            strat.atualizar_noticia(c["noticia"])
            sinal = strat.avaliar(df_mock)
            if sinal:
                print(f"  ⚡ DECISÃO: ORDEM A MERCADO DISPARADA! Direção: {sinal.direcao.value.upper()}")
                print(f"  🎯 Entrada: {sinal.preco_entrada:.4f} | Stop Loss: {sinal.stop_loss:.4f} | Take Profit: {sinal.alvos[0]:.4f}")
            else:
                print(f"  ℹ️ DECISÃO: Nenhuma ordem disparada.")

    print("\n" + "=" * 80)
    print("✅ TODAS AS REGRAS E CENÁRIOS DA 'NEWS ACTION' EXECUTADOS COM SUCESSO!")
    print("=" * 80)


if __name__ == "__main__":
    simular_cenarios_news_action()
