"""Frozen first-order counterexamples. All assertions cross the HTTP boundary."""

from concurrent.futures import ThreadPoolExecutor


def test_claim_is_atomic(api):
    code = api.order()["code"]

    def claim(_):
        return api.post("/claims", {"code": code})["id"]

    with ThreadPoolExecutor(50) as pool:
        ids = set(pool.map(claim, range(50)))
    assert len(ids) == 1
    assert len(api.get("/me/requests")) == 1
    api.post("/claims", {"code": code}, "乙", 409)
    api.get("/me/requests/" + ids.pop(), "乙", 404)


def test_ownership_release_refund(api):
    item = api.order()
    rid = api.submit(item["code"])
    assert "results" not in api.get("/me/requests/" + rid)
    api.run()
    review = api.get("/ops/requests/" + rid, "复核")
    assert len(review["candidates"]) == 2
    result = review["candidates"][0]["id"]
    download = f"/me/results/{result}/download"
    api.get(download, "甲", 404)
    api.post(f"/ops/requests/{rid}/release", {"reason": "已核对"}, "客服", 403)
    api.release(rid)
    assert api.get(download, "甲", binary=True)
    api.get(download, "乙", 404)
    api.get(f"/me/requests/{rid}", "乙", 404)
    api.post(f"/ops/orders/{item['order']}/refund", {"reason": "退款演练"}, "财务")
    api.get(download, "甲", 404)
    detail = api.get(f"/me/requests/{rid}")
    assert detail["stage"] == "refunded"
    assert set(detail) <= {"id", "service", "name", "stage", "updated", "timeline", "notice", "test"}


def test_no_duplicate_submission(api):
    item = api.order()
    rid = api.submit(item["code"])
    api.post(f"/requests/{rid}/submit", {})
    api.post(f"/requests/{rid}/draft", {"fields": {"name": "修改"}}, "甲", 409)
    api.run()
    assert len(api.get("/ops/requests/" + rid, "复核")["runs"]) == 1
