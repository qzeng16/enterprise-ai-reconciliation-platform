from scripts.prepare_reconciliation_migration import prepare

if __name__ == "__main__":
    prepare(
        "e4c50ea813bd_processing_jobs.py",
        "e4c50ea813bd",
        "bed42acd8a10",
        "from app.models import job as job",
    )
