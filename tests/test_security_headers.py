"""Every response tells the browser to run only the app's own scripts and never to guess a file's type."""


def test_pages_and_api_answers_carry_the_safety_headers(client):
    for response in (client.get("/api/health"), client.get("/api/runs"), client.get("/")):
        policy = response.headers["content-security-policy"]
        assert "script-src 'self'" in policy and "frame-ancestors 'none'" in policy
        assert response.headers["x-content-type-options"] == "nosniff"


def test_the_built_in_api_pages_are_not_served(client):
    assert not client.get("/openapi.json").headers["content-type"].startswith("application/json")
    for path in ("/docs", "/redoc"):
        assert "swagger" not in client.get(path).text.lower() and "redoc" not in client.get(path).text.lower()
