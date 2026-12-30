"""Regression tests for the public M7 export."""
import hashlib
import json
import unittest

from unittest.mock import patch

from export import assert_public_payload_safe, sanitize_public_payload
from billing import SALES_HEADERS, aggregate_billing
from feed import payload_hash


class BillingTests(unittest.TestCase):
    def setUp(self):
        self.sale = [2026, 301, 46030, 30, 6.30, 1.56, 37.86, "Registrada"]

    def test_quarterly_sales_do_not_become_orders_or_movements(self):
        periods = aggregate_billing([
            SALES_HEADERS, self.sale,
            [2026, 302, 46140, 100, 21, 0, 121, "Registrada"],
            [2026, 303, "", "", "", "", "", "Pendiente"],
        ])
        self.assertEqual([(p["quarter"], p["count"]) for p in periods], [(0, 2), (1, 1), (2, 1)])
        self.assertEqual(periods[0]["totalCents"], 15886)
        self.assertEqual(periods[0]["surchargeCents"], 156)
        safe = sanitize_public_payload({"billing": periods})
        self.assertFalse(safe["records"] or safe["movements"] or safe["expenses"])
        self.assertNotEqual(payload_hash(safe), payload_hash(dict(safe, billing=[])))

    def test_preserve_book_precision_until_period_close(self):
        rows = [[2026, i, 46030, 20.02, 4.2042, 0, 24.2242, "Registrada"] for i in (1, 2)]
        annual, quarter = aggregate_billing([SALES_HEADERS, *rows])
        self.assertEqual(annual["totalCents"], 4845)
        self.assertEqual(quarter["vatCents"], 841)

    def test_invalid_or_duplicate_source_is_rejected(self):
        for field, value in [(0, 2025), (1, "private"), (2, 31), (3, ""), (4, True),
                             (5, float("nan")), (6, 999), (7, "Pendiente")]:
            row = self.sale.copy()
            row[field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                aggregate_billing([SALES_HEADERS, row])
        with self.assertRaises(RuntimeError):
            aggregate_billing([SALES_HEADERS, self.sale, self.sale])

    def test_no_detail_or_unbalanced_amounts_in_public_billing(self):
        annual, quarter = aggregate_billing([SALES_HEADERS, self.sale])
        for change in ({"note": "PRIVATE"}, {"customer": 1}, {"count": "1"}, {"count": 2},
                       {"totalCents": 2000}, {"quarter": 5}, {"baseCents": False}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                sanitize_public_payload({"billing": [annual, {**quarter, **change}]})
        with self.assertRaises(RuntimeError):
            assert_public_payload_safe({"billing": [annual, quarter, quarter]})

    def test_notice_credit_stays_negative_without_exposing_mail(self):
        raw = {"amount": -50.04, "month": "2026-03", "category": "Electricidad",
               "nature": "Abono real · pendiente de completar factura", "emailEvidence": "PRIVATE"}
        out = sanitize_public_payload({"expenses": [raw]})["expenses"][0]
        self.assertEqual(out["amount"], raw["amount"])
        self.assertEqual(out["nature"], raw["nature"])
        self.assertNotIn("PRIVATE", json.dumps(out))


class PublicExpensePrivacyTests(unittest.TestCase):
    def test_expense_free_text_is_pseudonymized_without_losing_amounts(self):
        marker = "Persona Ejemplo Apellido"
        raw = {
            "generatedAt": "2026-10-28T00:00:00Z",
            "records": [{"id": "TEST", "model": "Pieza"}],
            "expenses": [{
                "month": "2026-10",
                "category": "Material",
                "amount": 125.5,
                "nature": "Factura real",
                "source": marker,
                "invoiceDate": "2026-10-27",
                "reference": "TEST-001",
                "emailEvidence": f"Documento {marker}.pdf",
                "folderUrl": "",
                "documentUrl": "",
            }],
            "movements": [{
                "year": 2026, "date": "2026-10-27", "type": "GASTO",
                "concept": "COMPRA MATERIAL", "debit": 125.5,
                "credit": None, "balance": 10,
            }],
        }
        result = sanitize_public_payload(raw)
        expense = result["expenses"][0]
        self.assertEqual(expense["amount"], 125.5)
        self.assertEqual(expense["invoiceDate"], "2026-10-27")
        self.assertEqual(expense["reference"], "TEST-001")
        self.assertEqual(result["movements"][0]["debit"], 125.5)
        self.assertEqual(result["records"][0]["id"], "TEST")
        self.assertEqual(expense["source"], "Proveedor/servicio (identidad reservada)")
        self.assertEqual(expense["emailEvidence"], "Evidencia documental privada")
        self.assertNotIn(marker, json.dumps(result, ensure_ascii=False))

    def test_empty_private_evidence_stays_empty(self):
        result = sanitize_public_payload({
            "records": [], "movements": [],
            "expenses": [{"source": "", "emailEvidence": None, "amount": 3}],
        })
        self.assertEqual(result["expenses"][0]["source"], "")
        self.assertIsNone(result["expenses"][0]["emailEvidence"])
        self.assertEqual(result["expenses"][0]["amount"], 3)


class PublicLabelTests(unittest.TestCase):
    def test_free_text_cannot_escape_through_the_running_account(self):
        for example in ("REFORMA (PRIVATE)", "Reforma – PRIVATE", "REFORMA private"):
            with self.subTest(example=example):
                raw = {
                    "type": "TRABAJO ENTREGADO", "concept": example,
                    "ref": "PRIVATE", "line": 7, "date": "2026-03-07",
                    "sourceDate": "7/3/2026", "debit": 12.5, "balance": -6.25,
                }
                safe = sanitize_public_payload({"movements": [raw]})["movements"][0]
                self.assertEqual(raw["concept"], example)
                self.assertEqual(safe["concept"], "REFORMA")
                self.assertEqual(safe["ref"], "—")
                for key in ("date", "sourceDate", "debit", "balance", "line", "type"):
                    self.assertEqual(safe[key], raw[key])

    def test_technical_labels_survive_without_exposing_other_fields(self):
        raw = {
            "records": [{
                "id": "1234", "material": "Mármol blanco", "model": "Tapa nicho doble",
                "status": "Entregado · conciliado con estadillo",
                "deliveryReviewStatus": "Revisión manual · PRIVATE",
                "stepMeasures": "PRIVATE", "materialNormalized": "PRIVATE",
                "finalPrice": 15, "amount": 11.89,
            }],
            "expenses": [{
                "category": "Agua y residuos", "amount": 18,
                "reference": "PRIVATE", "nature": "Factura de PRIVATE",
            }],
            "movements": [
                {"concept": "REFORMA (1234 BIS)", "ref": "1234", "balance": 0},
                {"concept": "TRABAJO SIN NÚMERO · FECHA DE CORTE", "ref": "—"},
                {"concept": "COLUMBARIO", "ref": "1235"},
                {"concept": "PRIVATE", "type": "PRIVATE", "sourceDate": "PRIVATE"},
            ],
        }
        safe = sanitize_public_payload(raw)
        self.assertNotIn("PRIVATE", json.dumps(safe))
        self.assertEqual(safe, sanitize_public_payload(safe))
        for key in ("id", "model", "material", "status", "amount", "finalPrice"):
            self.assertEqual(raw["records"][0][key], safe["records"][0][key])
        self.assertEqual(safe["expenses"][0]["category"], "Agua y residuos")
        for idx in range(3):
            self.assertEqual(safe["movements"][idx]["concept"], raw["movements"][idx]["concept"])

    def test_reject_unsanitized_staged_data_without_logging_it(self):
        cases = [
            {"movements": [{"concept": "REFORMA (PRIVATE)"}]},
            {"records": [{"model": "PRIVATE"}]},
            {"expenses": [{"source": "PRIVATE"}]},
        ]
        for case in cases:
            with self.assertRaises(RuntimeError) as caught:
                assert_public_payload_safe(case)
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_keep_only_document_destinations(self):
        for target in (
            "https://drive.google.com/file/d/TEST/view",
            "https://drive.google.com/drive/folders/TEST",
            "https://docs.google.com/spreadsheets/d/TEST/edit",
        ):
            raw = target + "?usp=drivesdk&ouid=123&authuser=PRIVATE#PRIVATE"
            out = sanitize_public_payload({
                "records": [{"noteFile": raw}], "expenses": [{"documentUrl": raw}],
            })
            self.assertEqual(out["records"][0]["noteFile"], target)
            self.assertEqual(out["expenses"][0]["documentUrl"], target)
        for link in ("https://drive.google.com/other/PRIVATE", "https://example.org/file/d/F/view"):
            with self.assertRaises(RuntimeError):
                sanitize_public_payload({"records": [{"invoiceFile": link}]})

    def test_replacing_a_retired_link_recovers_only_the_new_target(self):
        old = "https://drive.google.com/file/d/OLD/view"
        new = "https://drive.google.com/file/d/NEW/view"
        with patch("public_labels._RETIRED_TARGETS", {hashlib.sha256(b"OLD").hexdigest()}):
            result = sanitize_public_payload({"records": [{"corelFile": old, "noteFile": new}]})
            self.assertEqual(result["records"][0]["corelFile"], "")
            self.assertEqual(result["records"][0]["noteFile"], new)


if __name__ == "__main__":
    unittest.main()
