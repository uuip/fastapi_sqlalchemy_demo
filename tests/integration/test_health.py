from sqlalchemy import text


async def test_health_does_not_require_the_user_table(client, db_session):
    # Hide the application tables for this transaction only.
    await db_session.execute(text("SET LOCAL search_path = pg_catalog"))
    live = await client.get("/health")
    assert live.status_code == 200
    assert live.json() == {"ok": True}
