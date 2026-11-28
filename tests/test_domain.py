from decimal import Decimal

import pytest

from dock_check.domain.reconcile import SAMPLE_DELIVERY, SAMPLE_ORDER, DomainError, run, to_base


def test_sample_reconciles_with_box_conversion_and_damage():
    result = run({"order": SAMPLE_ORDER, "delivery": SAMPLE_DELIVERY, "damage": "A-200,2"})
    rows = {row["sku"]: row for row in result["raw"]["rows"]}
    assert result["status"] == "partial"
    assert rows["A-100"]["received"] == 24
    assert rows["A-100"]["status"] == "一致"
    assert rows["A-200"]["usable"] == 8
    assert rows["A-200"]["status"] == "破损"
    assert rows["A-400"]["status"] == "未到货"
    assert rows["A-500"]["status"] == "未订购"


def test_to_base_only_converts_known_units():
    assert to_base(Decimal(2), "箱", Decimal(24)) == 48
    assert to_base(Decimal(2), "包", Decimal(24)) == 2


def test_duplicate_sku_is_rejected():
    with pytest.raises(DomainError, match="重复"):
        run({"order": "sku,品名,数量,单位\nA,纸巾,1,包\nA,纸巾,2,包",
             "delivery": "sku,品名,数量,单位\nA,纸巾,1,包"})


def test_empty_delivery_is_rejected():
    with pytest.raises(DomainError, match="送货单"):
        run({"order": SAMPLE_ORDER, "delivery": ""})
