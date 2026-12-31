import pytest

from services.production.market import inspect
from services.production.types import Review
from services.runner.device import capture_mobile


def test_mobile_capture_and_denial():
    assert not capture_mobile()["screens"]
    assert not capture_mobile(authorized=True, available=False)["screens"]
    a = capture_mobile(authorized=True)
    b = capture_mobile(authorized=True)
    assert len(set(a["digests"])) == 4 and a["digests"] == b["digests"]
    declared = {"package": a["package"], "version": "V1.0", "permissions": "无", "sdks": "无"}
    assert inspect(declared, a)["verified"]
    with pytest.raises(Review):
        inspect({**declared, "permissions": "LOCATION 地图"}, a)
