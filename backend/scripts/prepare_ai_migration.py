from scripts.prepare_reconciliation_migration import prepare

if __name__ == "__main__":
    prepare(
        "bed42acd8a10_ai_artifacts.py",
        "bed42acd8a10",
        "9e78d51c403a",
        "from app.models import ai as ai",
    )
