import sqlite3
import tempfile
import unittest
from pathlib import Path

from research.quant_lab.defi.onchain_data_engine import (
    append_event,
    connect_db,
    events_chronological,
    inspect_db,
    normalize_bsc_log,
    normalize_solana_notification,
    record_run_gaps,
)


class OnChainDataEngineTests(unittest.TestCase):
    def test_solana_event_times_are_not_fabricated_and_receipt_order_is_preserved(self):
        msg = {"params": {"result": {"context": {"slot": 10}, "value": {
            "signature": "sig-1", "err": None, "logs": ["Program log: test"]}}}}
        row = normalize_solana_notification(msg, "2026-11-30T12:00:00.000+00:00")
        self.assertIsNone(row["event_time_utc"])
        self.assertEqual(row["received_at_utc"], "2026-11-30T12:00:00.000+00:00")
        self.assertEqual(row["position"], 10)

    def test_bsc_log_identity_and_block_position(self):
        row = normalize_bsc_log({"transactionHash": "0xabc", "logIndex": "0x2",
                                 "blockNumber": "0x10", "address": "0xcontract", "topics": []})
        self.assertEqual(row["event_id"], "0xabc:0x2")
        self.assertEqual(row["position"], 16)
        self.assertIsNone(row["event_time_utc"])

    def test_dedup_checkpoint_and_restart_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.sqlite"
            row = normalize_solana_notification({"params": {"result": {
                "context": {"slot": 20}, "value": {"signature": "sig-2", "logs": []}}}})
            conn = connect_db(path)
            self.assertTrue(append_event(conn, row))
            conn.commit()
            self.assertFalse(append_event(conn, row))
            conn.commit()
            conn.close()
            reopened = connect_db(path)
            self.assertEqual(reopened.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
            self.assertEqual(reopened.execute("SELECT last_event_id,last_position FROM checkpoints WHERE network='solana'").fetchone(), ("sig-2", 20))
            reopened.close()

    def test_capture_gap_registration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = connect_db(Path(tmp) / "events.sqlite")
            conn.executemany("INSERT INTO capture_runs VALUES(?,?,?,?,?,?)", [
                ("r1", "solana", "2026-11-30T00:00:00Z", "2026-11-30T00:01:00Z", "COMPLETE", None),
                ("r2", "solana", "2026-11-30T00:02:00Z", "2026-11-30T00:03:00Z", "COMPLETE", None),
                ("r3", "solana", "2026-11-30T00:04:00Z", "2026-11-30T00:05:00Z", "COMPLETE", None),
            ])
            conn.commit()
            self.assertEqual(record_run_gaps(conn, "solana"), 2)
            self.assertEqual(record_run_gaps(conn, "solana"), 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM collection_gaps").fetchone()[0], 2)
            conn.close()

    def test_chronological_order_uses_event_time_and_keeps_unknown_times_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = connect_db(Path(tmp) / "events.sqlite")
            base = {"network": "bsc", "received_at_utc": "2026-11-30T12:00:03+00:00",
                    "processed_at_utc": "2026-11-30T12:00:03+00:00", "contract_or_program": "0xcontract",
                    "signature": "0x1", "event_kind": "contract_log", "raw": {}}
            for event_id, time_utc, position in [("later", "2026-11-30T12:00:02+00:00", 2),
                                                 ("earlier", "2026-11-30T12:00:01+00:00", 1),
                                                 ("unresolved", None, 3)]:
                row = dict(base, event_id=event_id, event_time_utc=time_utc, position=position)
                append_event(conn, row)
            ordered = [row[0] for row in events_chronological(conn, "bsc")]
            self.assertEqual(ordered, ["earlier", "later", "unresolved"])
            conn.close()

    def test_inspect_db_is_strictly_read_only_and_does_not_create_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.sqlite"
            res_missing = inspect_db(missing)
            self.assertFalse(res_missing["db_exists"])
            self.assertFalse(missing.exists())

            existing = Path(tmp) / "existing.sqlite"
            conn = connect_db(existing)
            conn.close()
            res_ok = inspect_db(existing)
            self.assertTrue(res_ok["db_exists"])
            self.assertEqual(res_ok["sqlite_integrity_check"], "ok")


if __name__ == "__main__":
    unittest.main()
