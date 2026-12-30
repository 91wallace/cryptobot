import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from research.quant_lab.defi.amm_observation_collector import (
    FAILURE_CLASSES, HORIZON_TTLS_SECONDS, NOTIONALS_USD, classify_failure,
    discover_pages, execution_manifest, page_retry_allowed, phase_at,
    quote_is_expired, quote_response_within_ttl, admit_one_newest,
    pace_quote_jobs, chain_sell_amount,
)


def pool(address, created):
    return {"attributes": {"address": address, "pool_created_at": created}}


class AmmCollectorGuardrailTests(unittest.TestCase):
    def test_deduplicates_pool_addresses_across_pages(self):
        result = discover_pages([[pool("A", "2026-12-26T12:00:02Z")],
                                 [pool("a", "2026-12-26T12:00:01Z")]], None, 2)
        self.assertEqual(len(result["pools"]), 1)
        self.assertEqual(result["discovery_mode"], "snapshot")

    def test_watermark_and_page_cap_flag_truncation(self):
        watermark = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
        result = discover_pages([[pool("new", "2026-12-26T12:00:02Z")],
                                 [pool("old", "2026-12-26T11:59:59Z")],
                                 [pool("ignored", "2026-12-26T12:00:03Z")]], watermark, 2)
        self.assertTrue(result["reached_watermark"])
        self.assertFalse(result["discovery_truncated"])
        capped = discover_pages([[pool("new", "2026-12-26T12:00:02Z")]], watermark, 1)
        self.assertTrue(capped["discovery_truncated"])

    def test_retry_must_finish_inside_cycle_and_obey_cap(self):
        self.assertTrue(page_retry_allowed(0, 10.0, 7.0, 3.0, 1))
        self.assertFalse(page_retry_allowed(0, 10.0, 7.1, 3.0, 1))
        self.assertFalse(page_retry_allowed(1, 20.0, 7.0, 3.0, 1))

    def test_quote_ttl_expires_without_queueing(self):
        self.assertFalse(quote_is_expired(100.0, 105.0, 5.0))
        self.assertTrue(quote_is_expired(100.0, 105.01, 5.0))

    def test_failure_taxonomy_has_six_distinct_classes(self):
        self.assertEqual(len(FAILURE_CLASSES), 6)
        for kind in FAILURE_CLASSES:
            self.assertEqual(classify_failure(kind), kind)
        with self.assertRaises(ValueError):
            classify_failure("other")

    def test_manifest_records_hashes_config_and_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / "base.json"; addendum = Path(directory) / "addendum.md"
            base.write_text("{}", encoding="utf-8"); addendum.write_text("# frozen\n", encoding="utf-8")
            result = execution_manifest(base, addendum, {"timeout_seconds": 3}, repository=Path(directory))
            self.assertEqual(len(result["base_preregistration_sha256"]), 64)
            self.assertEqual(len(result["addendum_sha256"]), 64)
            self.assertEqual(result["effective_config"]["timeout_seconds"], 3)
            self.assertIn("git_commit", result)

    def test_deterministic_admission_selects_newest_once(self):
        rows=[pool("older", "2026-12-26T12:00:01Z"), pool("newer", "2026-12-26T12:00:02Z")]
        self.assertEqual(admit_one_newest(rows, set())["attributes"]["address"], "newer")
        self.assertIsNone(admit_one_newest(rows, {"older", "newer"}))

    def test_phase_transitions(self):
        self.assertEqual(phase_at(0), "ADMISSION")
        self.assertEqual(phase_at(24*60*60), "DRAIN")
        self.assertEqual(phase_at(48*60*60), "COMPLETED")

    def test_collision_priority_keeps_t0_inside_ttl(self):
        jobs=[(0.0,h,"pool-{}".format(h),n,d) for h in (0,15,60,240,1440)
              for n in NOTIONALS_USD for d in ("buy","sell")]
        result=pace_quote_jobs(jobs,3.0)
        self.assertEqual(result["completed"][0]["horizon_min"],0)
        t0=[x for x in result["completed"] if x["horizon_min"]==0]
        self.assertEqual(len(t0),6)
        self.assertLessEqual(max(x["sent_at_monotonic"] for x in t0),HORIZON_TTLS_SECONDS[0])
        self.assertEqual(result["expired"],[])

    def test_solana_base58_preserves_case_while_bsc_lowercases(self):
        sol_a = "6zQygNNLdTbzLAxsVFj6mRZHwCQVyEJDxanuvQBxpump"
        sol_b = "6zqygNNLdTbzLAxsVFj6mRZHwCQVyEJDxanuvQBxpump"
        res_sol = discover_pages([[pool(sol_a, "2026-12-26T12:00:02Z"), pool(sol_b, "2026-12-26T12:00:01Z")]], None, 1, network="solana")
        self.assertEqual(len(res_sol["pools"]), 2)
        self.assertEqual(res_sol["pools"][0]["attributes"]["address"], sol_a)

        res_bsc = discover_pages([[pool("0xAbCd", "2026-12-26T12:00:02Z"), pool("0xabcd", "2026-12-26T12:00:01Z")]], None, 1, network="bsc")
        self.assertEqual(len(res_bsc["pools"]), 1)

    def test_chain_sell_amount_and_receipt_ttl(self):
        self.assertEqual(chain_sell_amount({"outAmount": "123456"}), 123456)
        self.assertIsNone(chain_sell_amount({"outAmount": "0"}))
        self.assertTrue(quote_response_within_ttl(100.0, 130.0, 30.0))
        self.assertFalse(quote_response_within_ttl(100.0, 130.1, 30.0))


if __name__ == "__main__":
    unittest.main()
