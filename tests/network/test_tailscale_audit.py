from network import tailscale_audit as ta


def device(name, **kw):
    return {"name": f"{name}.tail1234.ts.net", "os": "linux", "tags": [], **kw}


def test_kenny_chen_is_a_person_on_purpose():
    d = device("kenny-chen")
    assert ta.classify(d) == "personal"
    (finding,) = ta.audit([d])
    assert finding["issue"] is None


def test_other_untagged_linux_device_is_still_unknown():
    d = device("mystery-box")
    assert ta.classify(d) == "unknown"
    (finding,) = ta.audit([d])
    assert finding["issue"]
