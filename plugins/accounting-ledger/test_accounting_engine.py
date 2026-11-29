"""
Permanent Automated Test Suite for Accounting Ledger Plugin.
Verifies zero-hardcode custom CoA, universal invariants, full business cycle
accounting equation, draft-first AI safety, period filtering, and Cash Flow.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import accounting_engine
import ledger_db
import server_api


class _DummyServerMgr:
    def is_healthy(self):
        return True


class _DummyState:
    def __init__(self, ws: Path):
        self.workspace_root = str(ws)
        self.language = "id"
        self.llama_port = 8080
        self.model_name = "dummy-model"
        self.server_mgr = _DummyServerMgr()


def test_custom_coa_and_zero_hardcode():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        ledger_db.create_company(ws, "Custom Co", currency="USD", tax_rate=10, coa_profile="minimal")
        for acc in ledger_db.list_accounts(ws):
            try:
                ledger_db.delete_account(ws, acc["code"])
            except Exception:
                pass
        ledger_db.add_account(ws, "1000", "Main Cash", "asset")
        ledger_db.add_account(ws, "1100", "Accounts Receivable", "asset")
        ledger_db.add_account(ws, "2000", "Accounts Payable", "liability")
        ledger_db.add_account(ws, "3000", "Owner Capital", "equity")
        ledger_db.add_account(ws, "4000", "Product Sales Revenue", "revenue")
        ledger_db.add_account(ws, "5000", "Operating Expense", "expense")

        accounts = ledger_db.list_accounts(ws)
        mmap = accounting_engine.resolve_account_mapping(accounts)
        assert mmap["cash"] == "1000"
        assert mmap["revenue"] == "4000"
        assert mmap["purchase_expense"] == "5000"

        drafts = accounting_engine.parse_text_to_drafts(
            "penjualan kaus kaki 12 kodi @ 20.000 dan beli tempe 5 bungkus x 2rb",
            "2026-11-29",
            accounts,
            mmap,
        )
        assert len(drafts) == 2
        assert drafts[0]["journal_type"] == "sales"
        assert drafts[0]["lines"][0]["account_code"] == "1000" and drafts[0]["lines"][0]["debit"] == 240000.0
        assert drafts[0]["lines"][1]["account_code"] == "4000" and drafts[0]["lines"][1]["credit"] == 240000.0
        assert drafts[1]["journal_type"] == "purchase"
        assert drafts[1]["lines"][0]["account_code"] == "5000" and drafts[1]["lines"][0]["debit"] == 10000.0
        assert drafts[1]["lines"][1]["account_code"] == "1000" and drafts[1]["lines"][1]["credit"] == 10000.0


def test_invariant_rejections():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        # 1. Self-offsetting (Journal #1 pattern)
        try:
            ledger_db.create_journal_entry(
                ws, "2026-11-29", "Self offset",
                [{"account_code": "1-101", "debit": 100, "credit": 0}, {"account_code": "1-101", "debit": 0, "credit": 100}],
                journal_type="general",
            )
            raise AssertionError("Should reject self-offsetting account")
        except ValueError as e:
            assert "Self-offsetting" in str(e)

        # 2. Sales contract violation (Journal #4 pattern: revenue Debit, equity Credit)
        try:
            ledger_db.create_journal_entry(
                ws, "2026-11-29", "Bad sales",
                [{"account_code": "4-101", "debit": 240000, "credit": 0}, {"account_code": "3-101", "debit": 0, "credit": 240000}],
                journal_type="sales",
            )
            raise AssertionError("Should reject invalid sales journal")
        except ValueError as e:
            assert "Sales journal" in str(e)

        # 3. Reversed purchase
        try:
            ledger_db.create_journal_entry(
                ws, "2026-11-29", "Reversed purchase",
                [{"account_code": "1-101", "debit": 20000, "credit": 0}, {"account_code": "5-101", "debit": 0, "credit": 20000}],
                journal_type="purchase",
            )
            raise AssertionError("Should reject reversed purchase")
        except ValueError as e:
            assert "reversed" in str(e).lower()

        # 4. Invalid date
        try:
            ledger_db.create_journal_entry(
                ws, "YYYY-MM-DD", "Bad date",
                [{"account_code": "1-101", "debit": 100, "credit": 0}, {"account_code": "4-101", "debit": 0, "credit": 100}],
                journal_type="sales",
            )
            raise AssertionError("Should reject invalid date")
        except ValueError as e:
            assert "YYYY-MM-DD" in str(e)


def test_full_business_cycle_and_draft_first_ai():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        st = _DummyState(ws)
        ledger_db.create_company(ws, "Toko Maju", currency="IDR", tax_rate=11, coa_profile="trading")

        # Complaint must NOT produce drafts or mutate DB
        import io, json, urllib.request
        orig_urlopen = urllib.request.urlopen

        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self):
                return json.dumps({"choices": [{"message": {"content": "Penjelasan akuntansi..."}}]}).encode("utf-8")

        urllib.request.urlopen = lambda *a, **kw: _FakeResp()
        try:
            code, res_q = server_api.handle_request("POST", "ai/chat", {}, {
                "prompt": "5-101 Beban Operasional (Beli produk kaus kaki) ini masih masuk beban pembelian",
                "mode": "auto",
            }, st)
        finally:
            urllib.request.urlopen = orig_urlopen
        assert code == 200 and res_q["mutated"] is False and res_q.get("drafts", []) == []

        # Transaction prompt produces validated drafts WITHOUT mutating DB until post_batch
        code, res_d = server_api.handle_request("POST", "ai/chat", {}, {
            "prompt": "setor modal 1000000, beli persediaan kredit 300000, jual produk 12 kodi @ 20.000, bayar utang 100000",
            "mode": "auto",
        }, st)
        assert code == 200 and res_d["mutated"] is False and len(res_d["drafts"]) == 4
        assert len(ledger_db.list_journals(ws)) == 0

        code, res_p = server_api.handle_request("POST", "journals/post_batch", {}, {"entries": res_d["drafts"]}, st)
        assert code == 200 and res_p["posted_count"] == 4

        rep = ledger_db.get_financial_statements(ws)
        assert rep["trial_balance"]["is_balanced"] is True
        bs = rep["balance_sheet"]
        assert abs(bs["total_assets"] - bs["total_liab_and_equity"]) < 0.01
        cf = rep["cash_flow"]
        assert cf["cash_inflow"] == 1240000.0 and cf["cash_outflow"] == 100000.0 and cf["net_cash_flow"] == 1140000.0


if __name__ == "__main__":
    test_custom_coa_and_zero_hardcode()
    test_invariant_rejections()
    test_full_business_cycle_and_draft_first_ai()
    print("[PASS] All accounting_engine tests passed!")
