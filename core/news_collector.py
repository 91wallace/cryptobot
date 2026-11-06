"""Módulo de Coleta e Triagem Neural de Notícias Cripto (CryptoPanic + Laya System 1).

Recursos:
  - Coleta contínua e histórica da CryptoPanic (via API REST ou RSS público sem custo)
  - Triagem reflexiva de impacto em <15ms através do Laya Neural Engine (porta 8000)
  - Mapeamento automático para Majors (BTC, ETH) e até 6 Altcoins de alta volatilidade
  - Cálculo de probabilidade calibrada de reversão e flag de Circuit Breaker emergencial
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger("news_collector")

LAYA_DEFAULT_URL = os.getenv("LAYA_ENDPOINT", "http://127.0.0.1:8000")

# Mapeamento oficial dos pares suportados: 2 Majors + até 6 Altcoins de Alta Volatilidade
TARGET_SYMBOLS_MAP: Dict[str, str] = {
    "BTC": "BTC/USDT",
    "ETH": "ETH/USDT",
    "SOL": "SOL/USDT",
    "DOGE": "DOGE/USDT",
    "PEPE": "PEPE/USDT",
    "WIF": "WIF/USDT",
    "SUI": "SUI/USDT",
    "NEAR": "NEAR/USDT",
}

# Perguntas tipadas no formato do TypeSafe Jev / Laya System 1
LAYA_CRYPTO_QUESTIONS = {
    "impact_direction": {
        "type": "choice",
        "instructions": "Qual é o impacto direcional imediato desta notícia para os ativos mencionados?",
        "criteria": {
            "BULLISH_CATALYST": "aprovação regulatória, ETF, adoção institucional expressiva, queima massiva, upgrade técnico de sucesso",
            "BEARISH_SHOCK": "exploit, hack, processo legal da SEC/DOJ, liquidação em cascata, quebra de paridade, falha crítica",
            "NEUTRAL_NOISE": "opiniões especulativas, análises gráficas vagas, anúncios irrelevantes ou ruído de mercado"
        }
    },
    "reversal_risk": {
        "type": "score",
        "instructions": "Nível de risco de reversão violenta de preço ou exaustão de movimento.",
        "criteria": [
            "baixo risco de reversão (movimento limpo)",
            "médio risco (possível realização de lucros)",
            "alto risco de reversão abrupta (armadilha/topo local/notícia 'buy the rumor sell the news')"
        ]
    },
    "emergency_halt": {
        "type": "noul",
        "instructions": "Esta notícia relata hack catastrófico, insolvência de exchange ou risco sistêmico que exija fechar posições e pausar negociações imediatamente?"
    }
}


@dataclass
class NewsSignal:
    """Estrutura normalizada do sinal gerado por notícia cripto e Laya."""
    headline: str
    source: str
    published_at: str
    timestamp_epoch: float
    affected_symbols: List[str]
    impact: str  # "BULLISH_CATALYST" | "BEARISH_SHOCK" | "NEUTRAL_NOISE"
    confidence: float
    reversal_risk_score: float  # 0.0 a 2.0
    emergency_halt: bool
    laya_latency_ms: float = 0.0
    raw_response: Dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_actionable(self) -> bool:
        return self.impact in ("BULLISH_CATALYST", "BEARISH_SHOCK") and self.confidence >= 0.75


class CryptoNewsCollector:
    """Coletor e classificador neural de notícias cripto."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        laya_url: str = LAYA_DEFAULT_URL,
        cache_file: Optional[Path] = None,
    ):
        self.api_key = api_key or os.getenv("CRYPTOPANIC_API_KEY", "")
        self.laya_url = laya_url.rstrip("/")
        self.cache_file = cache_file or Path(__file__).resolve().parent.parent / "data" / "crypto_news_cache.json"
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.seen_titles: set[str] = set()
        self._load_cache()

    def _load_cache(self) -> None:
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data:
                        if "headline" in item:
                            self.seen_titles.add(item["headline"])
            except Exception as e:
                log.warning(f"Falha ao carregar cache de notícias: {e}")

    def fetch_latest_news(self, limit: int = 15) -> List[Dict[str, Any]]:
        """Busca notícias recentes via API CryptoPanic ou fallback para RSS público."""
        if self.api_key:
            return self._fetch_via_api(limit)
        return self._fetch_via_rss(limit)

    def _fetch_via_api(self, limit: int) -> List[Dict[str, Any]]:
        currencies_str = ",".join(TARGET_SYMBOLS_MAP.keys())
        url = f"https://cryptopanic.com/api/v1/posts/?auth_token={self.api_key}&currencies={currencies_str}&filter=important"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CryptoBot/1.0"})
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                results = []
                for p in data.get("results", [])[:limit]:
                    curr_codes = [c.get("code", "") for c in p.get("currencies", [])]
                    results.append({
                        "headline": p.get("title", ""),
                        "source": p.get("source", {}).get("domain", "cryptopanic.com"),
                        "published_at": p.get("published_at", datetime.now(timezone.utc).isoformat()),
                        "currencies": [c for c in curr_codes if c in TARGET_SYMBOLS_MAP] or ["BTC"],
                    })
                return results
        except Exception as e:
            log.warning(f"Erro na API CryptoPanic ({e}), alternando para RSS público...")
            return self._fetch_via_rss(limit)

    def _fetch_via_rss(self, limit: int) -> List[Dict[str, Any]]:
        """Fallback sem custo usando feed RSS da CryptoPanic."""
        rss_url = "https://cryptopanic.com/news/rss/"
        try:
            req = urllib.request.Request(rss_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            results = []
            for item in root.findall("./channel/item")[:limit]:
                title = item.findtext("title", "")
                pub_date = item.findtext("pubDate", datetime.now(timezone.utc).isoformat())
                
                # Identifica moedas mencionadas no texto
                found_currencies = []
                title_upper = title.upper()
                for code in TARGET_SYMBOLS_MAP.keys():
                    if f" {code} " in f" {title_upper} " or f"${code}" in title_upper:
                        found_currencies.append(code)
                if not found_currencies:
                    found_currencies = ["BTC"]  # Afeta o mercado macro em geral

                results.append({
                    "headline": title,
                    "source": "cryptopanic-rss",
                    "published_at": pub_date,
                    "currencies": found_currencies,
                })
            return results
        except Exception as e:
            log.error(f"Erro ao buscar RSS CryptoPanic: {e}")
            return []

    def classify_news_with_laya(self, headline: str, currencies: List[str]) -> Optional[NewsSignal]:
        """Envia manchete para inferência rápida no Laya via túnel SSH."""
        payload = {
            "model": "typed-decisions",
            "state": {"body": headline},
            "questions": LAYA_CRYPTO_QUESTIONS,
        }

        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(
                f"{self.laya_url}/v1/systemone",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            log.error(f"Falha ao chamar Laya em {self.laya_url}: {e}")
            return None

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        ans = data.get("answers", {})

        impact = ans.get("impact_direction", {}).get("choice", "NEUTRAL_NOISE")
        confidence = float(ans.get("impact_direction", {}).get("confidence", 0.0))
        rev_score = float(ans.get("reversal_risk", {}).get("score", 0.0))
        halt = bool(ans.get("emergency_halt", {}).get("noul", 0.0) >= 0.70)

        # Mapeia moedas para símbolos reais (ex: BTC -> BTC/USDT)
        mapped_symbols = [TARGET_SYMBOLS_MAP[c] for c in currencies if c in TARGET_SYMBOLS_MAP]

        return NewsSignal(
            headline=headline,
            source="CryptoPanic",
            published_at=datetime.now(timezone.utc).isoformat(),
            timestamp_epoch=time.time(),
            affected_symbols=mapped_symbols,
            impact=impact,
            confidence=confidence,
            reversal_risk_score=rev_score,
            emergency_halt=halt,
            laya_latency_ms=round(elapsed_ms, 2),
            raw_response=data,
        )

    def poll_new_signals(self) -> List[NewsSignal]:
        """Verifica notícias inéditas e gera sinais neurais."""
        raw_items = self.fetch_latest_news(limit=10)
        signals: List[NewsSignal] = []

        for item in raw_items:
            title = item["headline"]
            if title in self.seen_titles:
                continue

            self.seen_titles.add(title)
            sig = self.classify_news_with_laya(title, item.get("currencies", ["BTC"]))
            if sig:
                signals.append(sig)
                log.info(
                    f"📰 [NOVA NOTÍCIA]: '{title[:60]}...' -> {sig.impact} "
                    f"({sig.confidence*100:.1f}%) | Risco Rev: {sig.reversal_risk_score:.2f} | "
                    f"Símbolos: {sig.affected_symbols} | Laya: {sig.laya_latency_ms}ms"
                )

        return signals
