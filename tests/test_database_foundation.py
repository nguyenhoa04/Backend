from decimal import Decimal

from app.models.cabinet_shelf import CabinetShelf
from app.models.cabinet_slot import CabinetSlot
from app.models.product import Product


def test_cabinet_layout_can_map_a_future_sensor_slot_to_a_product(
    cabinet_factory,
    db_session,
):
    cabinet = cabinet_factory(cabinet_code="CAB-LAYOUT-001")
    banana = Product(
        sku="banana-layout-test",
        name="Chuối",
        ai_class="banana-layout-test",
        unit="box",
        unit_price=Decimal("15000.00"),
        unit_weight_grams=180.0,
    )
    shelf = CabinetShelf(
        cabinet_id=cabinet.id,
        shelf_code="SHELF-01",
        name="Kệ trái cây 1",
        sort_order=1,
    )
    db_session.add_all([banana, shelf])
    db_session.flush()

    slot = CabinetSlot(
        shelf_id=shelf.id,
        product_id=banana.id,
        slot_code="SLOT-01",
        sensor_channel="HX711-01",
        capacity=10,
        camera_roi_json={"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
    )
    db_session.add(slot)
    db_session.commit()
    db_session.refresh(slot)

    assert slot.shelf.cabinet_id == cabinet.id
    assert slot.product.sku == "banana-layout-test"
    assert slot.sensor_channel == "HX711-01"
    assert slot.camera_roi_json["width"] == 0.3
