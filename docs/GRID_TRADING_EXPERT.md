# Base de Conhecimento Especialista — Grid Trading Quantitativo em Futuros Cripto

Este guia consolida os fundamentos quantitativos, matemáticos e operacionais implementados na função especialista [`tools/grid_expert.py`](../tools/grid_expert.py) para operação segura em contratos perpétuos (KuCoin Futures).

---

## 1. Detecção de Regime (Quando Ligar vs. Pausar o Grid)

O maior risco do Grid Trading é operar uma grade passiva contra uma tendência direcional forte (*toxic inventory accumulation*). Antes de montar a grade, avaliamos quatro métricas complementares:

| Indicador | O que mede | Zona Favorável (Lateral / Mean-Reverting) | Zona Tóxica (Tendência Forte) |
|---|---|---|---|
| **ADX (14)** | Força da tendência (sem direção) | `< 20–25` | `> 30` |
| **Choppiness Index (CHOP 14)** | Fractalidade / lateralização (`0–100`) | `>= 55–61.8` | `<= 38.2` |
| **Kaufman Efficiency Ratio (KER 14)** | Eficiência direcional (`\|ΔP\| / Σ\|Δp\|`) | `<= 0.25–0.30` | `>= 0.45` |
| **Expoente de Hurst ($H$)** | Memória da série (análise $R/S$) | `$H < 0.5$` (anti-persistente) | `$H > 0.55$` (persistente) |

- **Regra de decisão:** Quando o score composto é baixo (`DESFAVORAVEL`), o grid deve permanecer pausado ou operar com faixa ampliada e menor alavancagem.

---

## 2. Matemática da Grade: Aritmética vs. Geométrica

Entre um limite inferior $P_{\text{min}}$ e superior $P_{\text{max}}$ divididos em $N$ intervalos:

1. **Grade Aritmética (passo fixo em USDT):**
   $$P_i = P_{\text{min}} + i \cdot \Delta p, \quad \Delta p = \frac{P_{\text{max}} - P_{\text{min}}}{N}$$
   - Indicada para faixas estreitas (`spread total < 20%`) e mercados laterais curtos.
   - O retorno percentual por ciclo diminui conforme o preço sobe.

2. **Grade Geométrica (passo fixo em %):**
   $$P_i = P_{\text{min}} \cdot (1 + r)^i, \quad 1 + r = \left(\frac{P_{\text{max}}}{P_{\text{min}}}\right)^{1/N}$$
   - Indicada para faixas amplas (`>= 20%`) e ativos de alta volatilidade (altcoins).
   - Mantém retorno percentual constante em cada ciclo fechado.

---

## 3. Calibração por Volatilidade (ATR) & Break-Even de Taxas

Definir o número de grades arbitrariamente destrói a expectativa matemática:
- **Espaçamento mínimo por volatilidade:** calibrar o passo entre `0.5x` e `1.0x` do $\text{ATR}_{14}$ do timeframe operacional para capturar oscilações reais sem ruído excessivo.
- **Condição obrigatória de Break-Even (KuCoin Futures):**
  $$\text{Step (\%)} > 2 \times f_{\text{maker}} + \text{buffer}_{\text{slippage}}$$
  - Na KuCoin Futures (nível padrão): `maker = 0.02%` (`0.0002`), `taker = 0.06%` (`0.0006`).
  - Um ciclo completo com ordens limite *maker* custa `0.04%` (`2 × 0.02%`). Com buffer de `0.01%–0.02%`, o passo mínimo saudável por grade é de pelo menos `0.06%–0.10%` (idealmente `>= 0.25%` líquido após taxas).

---

## 4. Gestão de Inventário: Avellaneda-Stoikov & GLFT

Para evitar acúmulo unilateral de posição em mercados rápidos, modelos institucionais (*Avellaneda-Stoikov* e a solução estacionária **GLFT — Guéant-Lehalle-Fernandez-Tapia** para mercados perpétuos sem vencimento) ajustam o preço de referência conforme o inventário líquido normalizado $q \in [-1, 1]$:

$$r = s \cdot \left(1 - q \cdot \gamma \cdot \sigma^2\right)$$

- Quando $q > 0$ (muito comprado/long): $r < s$, deslocando as ordens de venda para mais perto do preço atual (desovar inventário) e afastando novas compras.
- Quando $q < 0$ (muito vendido/short): $r > s$, tornando as recompras mais agressivas.

---

## 5. Gestão de Risco em Futuros & Execução

1. **Alavancagem & Liquidação:** Em grid, a exposição aumenta progressivamente conforme níveis são preenchidos. Usar alavancagem conservadora (`2x–5x`) e garantir que o **hard stop** fora da faixa (`hard_stop_low`) seja acionado **antes** do preço de liquidação estimado ($\approx P_{\text{médio}} \cdot (1 - 1/\text{leverage})$).
2. **Hard Stop Externo:** Evitar stops apertados dentro da própria grade; posicionar o stop estrutural abaixo de $P_{\text{min}}$ (e acima de $P_{\text{max}}$ se bidirecional), combinado com alerta de mudança de regime ($ADX > 30$ / $H > 0.55$).
3. **Execução em Lote na KuCoin Futures:** Utilizar `POST /api/v1/orders/multi` e `DELETE /api/v1/orders/multi-cancel` (`docs/KUCOIN_FUTURES_API.md`) com ordens `LIMIT` (`postOnly` / maker) para reduzir custo de taxa e consumo de rate limit.

---

## 6. Comandos Prontos no CryptoBot

```powershell
# 1. Avaliar se o regime atual do ativo favorece Grid Trading
.\ferramentas.ps1 grid-regime SOL/USDT:USDT --tf 15m --limit 200

# 2. Gerar plano quantitativo completo de Grid (faixa, niveis, step, lucro liquido, hard stop)
.\ferramentas.ps1 grid-plan SOL/USDT:USDT --tf 15m --capital 100 --leverage 3

# 3. Simular backtest deterministico do Grid nos candles recentes
.\ferramentas.ps1 grid-backtest SOL/USDT:USDT --tf 15m --limit 300 --capital 100 --leverage 3
```
