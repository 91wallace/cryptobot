# Documentação Integrada da API — KuCoin Futures

Referência técnica oficial da **KuCoin Futures API** (Classic Futures & UTA V2) integrada à arquitetura do projeto **CryptoBot** (`core/exchange.py` via `ccxt.kucoinfutures` e `tools/market.py`).

- **Portal Oficial:** [docs.kucoin.com](https://docs.kucoin.com/)

---

## 1. URLs Base (REST & WebSocket)

| Ambiente / Versão | Protocolo | URL Base |
|---|---|---|
| **Classic Futures (Atual no `ccxt.kucoinfutures`)** | REST | `https://api-futures.kucoin.com` |
| **Classic Futures** | WebSocket Push | `wss://ws-api-futures.kucoin.com` |
| **Unified Trading Account (UTA V2)** | REST | `https://api.kucoin.com` |
| **Unified Trading Account (UTA V2)** | WebSocket Push | `wss://x-push-futures.kucoin.com` |

> **Nota de Ambiente:** A KuCoin não disponibiliza sandbox de Futures via `ccxt` de forma confiável; por isso o CryptoBot usa `MODO=paper` com preços reais da KuCoin e execução local em `core/paper.py`.

---

## 2. Autenticação & Variáveis `.env`

### 2.1. Headers REST Obrigatórios (Endpoints Privados)

| Header | Descrição |
|---|---|
| `KC-API-KEY` | Chave pública da API criada na KuCoin. |
| `KC-API-SIGN` | Assinatura `Base64(HMAC-SHA256(secret, timestamp + method + endpoint + body))`. |
| `KC-API-TIMESTAMP` | Timestamp atual em milissegundos (ex: `1764160000000`). |
| `KC-API-PASSPHRASE` | Na **API Key v2**, `Base64(HMAC-SHA256(secret, passphrase))`. |
| `KC-API-KEY-VERSION` | `2` para chaves v2 (padrão atual). |

### 2.2. Autenticação WebSocket

- **Classic Futures:** Obter token temporário + endpoint via `POST /api/v1/bullet-public` (canais públicos) ou `POST /api/v1/bullet-private` (canais privados) e conectar passando `?token=<token>`.
- **UTA V2:** Suporta autenticação direta por assinatura no handshake WebSocket.

### 2.3. Mapeamento no `.env` do CryptoBot

```ini
KUCOIN_API_KEY=...
KUCOIN_API_SECRET=...
KUCOIN_API_PASSPHRASE=...
MARKET_TYPE=futures
MODO=paper          # paper | live
MARGIN_MODE=auto    # auto | cross | isolated
```

---

## 3. Símbolos, Contratos e Precisão

| Conceito | Exemplo | Observação |
|---|---|---|
| **Símbolo Nativo KuCoin** | `SOLUSDTM`, `XBTUSDTM` | Sufixo `M` indica contrato perpétuo linear liquidado em USDT. |
| **Símbolo Unificado CCXT** | `SOL/USDT:USDT`, `BTC/USDT:USDT` | Formato usado no `.env` e em `core/exchange.py`. |
| **Conversão para Contratos** | `amount = qtd_base / contractSize` | Implementado em `Exchange.quantidade_para_amount()` (`core/exchange.py`). |
| **Normalização** | `amount_to_precision` / `price_to_precision` | Executada antes de toda ordem em `Exchange._normalizar()`, validando `limits.amount.min`. |

Para consultar as especificações reais de um contrato em tempo real:
```powershell
.\ferramentas.ps1 kucoin-contract SOL/USDT:USDT
```

---

## 4. Endpoints Públicos (Market Data)

Base REST: `https://api-futures.kucoin.com`

| Método | Endpoint | Peso (Cost) | Equivalente CCXT / Uso no Projeto |
|---|---|---|---|
| `GET` | `/api/v1/contracts/active` | 6 | `load_markets()` — lista todos os contratos ativos |
| `GET` | `/api/v1/contracts/{symbol}` | 6 | `market(symbol)` / `fetch_contract_info()` |
| `GET` | `/api/v1/ticker` | 4 | `fetch_ticker()` — último preço, bid/ask e volume |
| `GET` | `/api/v1/allTickers` | 10 | `fetch_bids_asks()` — todos os tickers Futures |
| `GET` | `/api/v1/level2/snapshot` | 6 | `fetch_order_book()` completo |
| `GET` | `/api/v1/level2/depth20` | 10 | Top 20 níveis do Order Book |
| `GET` | `/api/v1/level2/depth100` | 20 | Top 100 níveis do Order Book |
| `GET` | `/api/v1/kline/query` | 6 | `fetch_ohlcv()` — **máx. 200 candles por chamada** (`Exchange.buscar_candles` pagina automaticamente) |
| `GET` | `/api/v1/mark-price/{symbol}/current` | 6 | `fetch_mark_price()` — preço de marcação atual |
| `GET` | `/api/v1/index/query` | 4 | Histórico do preço índice |
| `GET` | `/api/v1/premium/query` | 6 | Histórico de prêmio Futures vs Spot |
| `GET` | `/api/v1/funding-rate/{symbol}/current` | 4 | `fetch_funding_rate()` — taxa atual e prevista |
| `GET` | `/api/v1/contract/funding-rates` | 10 | `fetch_funding_rate_history()` — histórico público (ciclos de 4h ou 8h) |
| `GET` | `/api/v1/contracts/risk-limit/{symbol}` | 3 | Limites de risco e alavancagem por faixa |
| `GET` | `/api/v1/timestamp` | 4 | `fetch_time()` — sincronização de relógio do servidor |
| `GET` | `/api/v1/status` | 8 | `fetch_status()` — status de manutenção da exchange |
| `POST` | `/api/v1/bullet-public` | 20 | Token para WebSocket público |

---

## 5. Endpoints Privados (Conta, Ordens, Posições e Margem)

Base REST: `https://api-futures.kucoin.com`

| Domínio | Método | Endpoint | Peso | Uso / Equivalente |
|---|---|---|---|---|
| **Conta** | `GET` | `/api/v1/account-overview` | 10 | `fetch_balance()` — saldo livre, margem usada e PnL não realizado |
| **Conta** | `GET` | `/api/v1/transaction-history` | 4 | `fetch_ledger()` — extrato de movimentações |
| **Transferência** | `POST` | `/api/v1/transfer-in` / `transfer-out` | 20 | `transfer()` entre Spot/Funding (`TRADE`/`MAIN`) e Futures (`CONTRACT`) |
| **Ordens** | `POST` | `/api/v1/orders` | 4 | `create_order()` — envia ordem `market`/`limit` com `clientOid` e `marginMode` |
| **Ordens** | `POST` | `/api/v1/st-orders` | 4 | `create_order()` com `stopLossPrice`/`takeProfitPrice` |
| **Ordens** | `POST` | `/api/v1/orders/test` | 4 | Validação dry-run de payload de ordem na KuCoin |
| **Ordens** | `POST` | `/api/v1/orders/multi` | 6 | `create_orders()` — envio em lote |
| **Ordens** | `GET` | `/api/v1/orders` | 4 | Lista ordens abertas/fechadas |
| **Ordens** | `GET` | `/api/v1/stopOrders` | 12 | Lista ordens stop ativas |
| **Ordens** | `GET` | `/api/v1/orders/{orderId}` | 10 | `fetch_order()` — consulta ordem por ID |
| **Ordens** | `GET` | `/api/v1/orders/byClientOid` | 10 | Consulta ordem pelo `clientOid` (`fmt-<uuid>`) |
| **Ordens** | `DELETE` | `/api/v1/orders/{orderId}` | 2 | `cancel_order()` — cancela ordem específica |
| **Ordens** | `DELETE` | `/api/v1/orders/client-order/{clientOid}` | 2 | Cancela ordem pelo `clientOid` |
| **Ordens** | `DELETE` | `/api/v1/orders` / `stopOrders` | 20 / 30 | `cancel_all_orders()` |
| **Execuções** | `GET` | `/api/v1/fills` | 10 | `fetch_my_trades()` — histórico de execuções e taxas |
| **Execuções** | `GET` | `/api/v1/trade-fees` | 6 | `fetch_trading_fee()` — taxas maker/taker da conta |
| **Posições** | `GET` | `/api/v1/position` | 4 | `fetch_position()` — posição aberta de um símbolo |
| **Posições** | `GET` | `/api/v1/positions` | 4 | `fetch_positions()` — todas as posições abertas |
| **Posições** | `GET` | `/api/v1/history-positions` | 4 | `fetch_positions_history()` — histórico de posições encerradas |
| **Margem / Modo** | `GET` | `/api/v1/position/getMarginMode` | 4 | `fetch_margin_mode()` — usado em `Exchange.obter_margin_mode()` |
| **Margem / Modo** | `POST` | `/api/v1/position/changeMarginMode` | 4 | `set_margin_mode()` (`CROSS` ou `ISOLATED`) |
| **Margem / Modo** | `GET` / `POST` | `/api/v1/position/getPositionMode` / `switchPositionMode` | 4 | `ONE_WAY` vs `HEDGE` mode |
| **Alavancagem** | `GET` / `POST` | `/api/v1/getCrossUserLeverage` / `changeCrossUserLeverage` | 4 | Consulta e altera alavancagem em modo Cross |
| **Risco** | `GET` | `/api/v1/getMaxOpenSize` | 4 | Quantidade máxima de contratos permitida na margem atual |
| **Funding** | `GET` | `/api/v1/funding-history` | 10 | Histórico de funding pago/recebido pela conta |
| **WebSocket** | `POST` | `/api/v1/bullet-private` | 20 | Token para WebSocket privado |

---

## 6. Canais WebSocket Principais

- **Públicos:**
  - `/contractMarket/ticker:{symbol}` — Best bid/ask e último preço em tempo real
  - `/contractMarket/level2:{symbol}` — Atualizações incrementais do Order Book
  - `/contractMarket/execution:{symbol}` — Negócios executados (tape)
  - `/contract/instrument:{symbol}` — Mark price, index price e funding rate
- **Privados:**
  - `/contractMarket/tradeOrders` — Atualizações de status/execução de ordens
  - `/contract/position:{symbol}` — Mudanças de posição, margem e liquidação
  - `/contractAccount/wallet` — Atualizações de saldo da conta Futures
- **Heartbeat:** Enviar `{"id": "...", "type": "ping"}` conforme `pingInterval` retornado pelo `bullet-*` e aguardar `pong`.

---

## 7. Rate Limits & Boas Práticas Operacionais

- **Pools separados:** Limites públicos são contabilizados por **IP** e limites privados por **UID / API Key**, avaliados em janela deslizante de **1 segundo** com base no peso (`cost`) de cada endpoint.
- **HTTP 429 (`code: "429000"`):** Indica estouro de cota. Manter sempre `enableRateLimit: True` no CCXT (`core/exchange.py` e `tools/market.py`).
- **Idempotência de Ordens:** Nunca aplicar retry automático em `POST /api/v1/orders` após timeout; o `core/exchange.py` gera `clientOid = "fmt-" + uuid4().hex[:24]` para permitir reconciliação segura via `GET /api/v1/orders/byClientOid`.
- **Paginação de Candles:** A KuCoin limita `/api/v1/kline/query` a 200 registros por requisição; `Exchange.buscar_candles()` já realiza paginação automática quando `limite > 200`.

---

## 8. Códigos de Resposta e Erros Críticos

Todas as respostas REST retornam HTTP `200` com campo JSON `"code"`. O valor `"200000"` indica sucesso.

| Código | Significado / Exceção CCXT | Tratamento no CryptoBot |
|---|---|---|
| `200000` | Sucesso | Resposta processada normalmente. |
| `330005` | `InvalidOrder` — conflito de `marginMode` (`CROSS` vs `ISOLATED`) | `Exchange.criar_ordem()` invalida o cache do símbolo, consulta `fetch_margin_mode` e reenvia 1x com o modo real da conta. |
| `300000` / `300009` / `300011` / `300012` / `330012` | `InvalidOrder` — tamanho abaixo do mínimo, tick inválido ou limite de ordem | Validado previamente por `Exchange._normalizar()` (`amount_to_precision` e `limits.amount.min`). |
| `200004` / `210021` / `230003` / `300003` / `330008` | `InsufficientFunds` — margem disponível insuficiente | Reduzir tamanho/alavancagem ou verificar margem livre. |
| `400001`–`400007` | `AuthenticationError` / `InvalidNonce` — chave, assinatura, passphrase ou timestamp inválido | Verificar `.env` e sincronização NTP da VM (`chrony`/`timedatectl`). |
| `429000` | `RateLimitExceeded` — limite de requisições excedido | Ativado throttling via `enableRateLimit: True` + backoff exponencial em leituras. |
| `100001` / `130103` | `OrderNotFound` — ordem inexistente ou já encerrada | `Exchange.cancelar_ordem()` trata silenciosamente com warning. |
| `500000` | `ExchangeNotAvailable` — erro interno/manutenção KuCoin | `Exchange._retry()` aplica backoff exponencial em chamadas de leitura. |

---

## 9. Comandos Rápidos no Projeto

```powershell
# Consultar especificações do contrato perpétuo na KuCoin Futures
.\ferramentas.ps1 kucoin-contract SOL/USDT:USDT

# Consultar ticker atual na KuCoin Futures
.\ferramentas.ps1 ticker SOL/USDT:USDT --exchange kucoinfutures

# Calcular indicadores TA-Lib sobre candles da KuCoin Futures
.\ferramentas.ps1 indicators SOL/USDT:USDT --tf 5m --limit 200 --exchange kucoinfutures

# Rodar backtest vetorizado MA crossover com dados da KuCoin Futures
.\ferramentas.ps1 backtest-vbt SOL/USDT:USDT --tf 1h --limit 500 --exchange kucoinfutures
```
