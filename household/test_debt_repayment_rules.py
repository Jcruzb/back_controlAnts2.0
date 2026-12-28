from unittest import TestCase

from .debt_repayment_rules import is_debt_repayment


class DebtRepaymentRulesTests(TestCase):
    def test_explicit_repayments(self):
        names = {"Crédito Demo", "Banco Demo", ""}
        for description in (
            "CRÉDITO DEMO · Amortizacion extraordinaria (recibo pendiente)",
            "Amortización anticipada de Banco Demo",
            "Amortización de Crédito Demo",
            "Banco Demo - PAGO DE LA CUOTA",
            "Pago extraordinario de la deuda de Crédito Demo",
            "Cancelación total de deuda de Banco Demo",
            "Crédito Demo: liquidación de saldo",
        ):
            with self.subTest(description=description):
                self.assertTrue(is_debt_repayment(description, names))

    def test_ordinary_or_ambiguous_purchases_remain(self):
        names = {"Banco Demo", "Tienda Demo", ""}
        for description in (
            "Compra de ropa con tarjeta Banco Demo",
            "Pago Banco Demo",
            "Banco Demo pago",
            "Banco Demo compra a plazos",
            "Tienda Demo liquidación ropa",
            "Tienda Demo cancelación de pedido",
            "Tienda Demo pago anticipado de reserva",
            "AMORTIZACIÓN de Banco Demo2",
            "Amortización de otro banco",
            "Amortización extraordinaria",
            "",
        ):
            with self.subTest(description=description):
                self.assertFalse(is_debt_repayment(description, names))
