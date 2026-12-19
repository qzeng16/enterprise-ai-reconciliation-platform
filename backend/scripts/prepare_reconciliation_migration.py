"""Register the new model module and locate the revision in an existing project.

This one-time setup preserves the user's existing Alembic configuration and
model exports. It never edits an existing migration or the database.
"""

import ast
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]
REVISION = "9e78d51c403a_reconciliation_snapshots.py"
IMPORT = "from app.models import reconciliation as reconciliation"


def prepare(
    revision_filename: str = REVISION,
    revision_id: str = "9e78d51c403a",
    predecessor: str = "155a78e36ecf",
    register_import: str = IMPORT,
) -> None:
    config_path = BACKEND / "alembic.ini"
    if not config_path.is_file():
        raise RuntimeError("Run from the backend directory with alembic.ini")
    script = ScriptDirectory.from_config(Config(str(config_path)))
    target = Path(script.versions).resolve() / revision_filename
    source = BACKEND / "alembic" / "versions" / revision_filename
    if source.resolve() != target:
        if not target.parent.is_dir():
            raise RuntimeError("Configured Alembic versions directory does not exist")
        if target.exists():
            if source.exists() and source.read_bytes() != target.read_bytes():
                raise RuntimeError("Conflicting migration revision exists")
            if source.exists():
                source.unlink()
        elif source.exists():
            source.rename(target)
        else:
            raise RuntimeError("Migration revision file was not found")
    if not target.is_file():
        raise RuntimeError("Migration revision file was not found")
    # Confirm the revision is visible and its predecessor belongs to the graph.
    script.get_revision(revision_id)
    script.get_revision(predecessor)

    registry = BACKEND / "app" / "models" / "__init__.py"
    content = registry.read_text(encoding="utf-8")
    if register_import not in content.splitlines():
        tree = ast.parse(content)
        # Preserve a module docstring and future imports; add before other imports.
        index = 0
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                if index == 0 and isinstance(node.value.value, str):
                    index = node.end_lineno
                    continue
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                index = node.end_lineno
                continue
            break
        lines = content.splitlines(keepends=True)
        lines.insert(index, register_import + "\n")
        registry.write_text("".join(lines), encoding="utf-8")
    print(f"Migration {revision_id} and model registry ready.")


if __name__ == "__main__":
    prepare()
