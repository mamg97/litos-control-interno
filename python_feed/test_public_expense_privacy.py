"""Regression tests for the public M7 export."""
import hashlib
import json
import unittest

from unittest.mock import patch

from export import assert_public_payload_safe, sanitize_public_payload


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
