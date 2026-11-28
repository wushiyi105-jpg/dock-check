from fastapi.testclient import TestClient

from dock_check.domain.reconcile import SAMPLE_DELIVERY, SAMPLE_ORDER
from dock_check.iface.web import app


def test_home_and_demo_result_render():
    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert "到货差异单" in home.text
    assert "真实样例的结果" in home.text


def test_run_detail_and_export():
    client = TestClient(app)
    response = client.post("/app/run", data={
        "order": SAMPLE_ORDER, "delivery": SAMPLE_DELIVERY, "damage": "A-200,2",
    }, follow_redirects=False)
    assert response.status_code == 303
    url = response.headers["location"]
    detail = client.get(url)
    assert detail.status_code == 200
    assert "A-200" in detail.text
    csv_response = client.get(url + ".csv")
    assert csv_response.status_code == 200
    assert "A-500" in csv_response.text


def test_bad_input_shows_correctable_error():
    client = TestClient(app)
    response = client.post("/app/run", data={"order": "", "delivery": "", "damage": ""})
    assert response.status_code == 400
    assert "采购单为空" in response.text
