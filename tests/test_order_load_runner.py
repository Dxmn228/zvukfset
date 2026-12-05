"""Offline checks of checkout report validation; no hosting requests."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('order_load', Path(__file__).resolve().parents[1] / 'scripts/run_order_load.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class OrderValidationTests(unittest.TestCase):
    def setUp(self):
        self.cart = dict(subtotal='20.10', discount='2.02', total='18.08', items=[
            dict(name='Ticket', price='10.05', discount_percent=10, quantity=2)])
        self.order = dict(id=42, subtotal='20.10', discount='2.02', total='18.08', items=[
            dict(name='Ticket', unit_price='9.04', quantity=2)])

    def test_round_half_up_requires_correct_unit_price(self):
        # 10.05 * .9 = 9.045 -> 9.05, not 9.04 (bankers rounding).
        with self.assertRaises(ValueError):
            runner.validate_order(self.order, self.cart)
        for obj in (self.order, self.cart):
            obj.update(discount='2.00', total='18.10')
        self.order['items'][0]['unit_price'] = '9.05'
        runner.validate_order(self.order, self.cart)

    def test_other_buyer_items_rejected_even_with_matching_total(self):
        self.cart['items'][0].update(price='10.00', discount_percent=0)
        self.order['items'][0].update(name='Other ticket', unit_price='10.00')
        for obj in (self.order, self.cart):
            obj.update(subtotal='20', discount='0', total='20')
        with self.assertRaisesRegex(ValueError, 'items differ'):
            runner.validate_order(self.order, self.cart)


if __name__ == '__main__':
    unittest.main()
