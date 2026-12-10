"""Every response tells the browser to run only the app's own scripts and never to guess a file's type."""


def test_pages_and_api_answers_carry_the_safety_headers(client):
    for response in (client.get("/api/health"), client.get("/api/runs"), client.get("/")):
        policy = response.headers["content-security-policy"]
        assert "script-src 'self'" in policy and "frame-ancestors 'none'" in policy
        assert response.headers["x-content-type-options"] == "nosniff"
