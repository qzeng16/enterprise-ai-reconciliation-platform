from scripts.prepare_reconciliation_migration import prepare

if __name__ == "__main__":
    prepare(
        "2b613fd49c80_auth_and_review.py",
        "2b613fd49c80",
        "e4c50ea813bd",
        "from app.models import auth as auth",
    )
    # Both modules are part of this same immutable migration.
    prepare(
        "2b613fd49c80_auth_and_review.py",
        "2b613fd49c80",
        "e4c50ea813bd",
        "from app.models import review as review",
    )
