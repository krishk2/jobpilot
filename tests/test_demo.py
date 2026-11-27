from jobpilot import demo


def test_demo_write_allowlist():
    ok = demo.write_allowed
    assert ok("PATCH", "/api/jobs/0123456789abcdef")
    assert ok("POST", "/api/jobs/0123456789abcdef/cover-letter")
    assert ok("POST", "/api/refresh")
    # anything that stores text, touches secrets or fetches a visitor-supplied URL stays blocked
    for method, path in [("POST", "/api/jobs/manual"), ("POST", "/api/links"), ("PUT", "/api/settings"), ("PUT", "/api/profile"),
                         ("POST", "/api/email/poll"), ("POST", "/api/ai/screen"), ("POST", "/api/contacts"),
                         ("DELETE", "/api/jobs/0123456789abcdef"), ("POST", "/api/jobs/0123456789abcdef/tailor"),
                         ("POST", "/api/profile/resume")]:
        assert not ok(method, path), (method, path)
