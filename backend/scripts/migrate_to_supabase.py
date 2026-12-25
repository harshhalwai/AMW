"""
Safe data migration and verification utility for moving AMW data
from MySQL (or local SQLite) to Supabase PostgreSQL.

Usage examples (from backend/):
  1. Export & normalize from current source DB (e.g. DB_TYPE=mysql or sqlite):
       python scripts/migrate_to_supabase.py export --output backups/source_export.json

  2. After switching backend/.env to DB_TYPE=postgres + DATABASE_URL and running
     `python manage.py migrate`:
       python scripts/migrate_to_supabase.py import --input backups/source_export.json

  3. Verify row counts and PostgreSQL connectivity:
       python scripts/migrate_to_supabase.py verify
"""

import argparse
import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from io import StringIO  # noqa: E402


CORE_MODELS = [
    ("authentication", "User"),
    ("authentication", "OtpRecord"),
    ("customers", "CustomerProfile"),
    ("customers", "Message"),
    ("employees", "EmployeeProfile"),
    ("jobs", "ShopProfile"),
    ("jobs", "Job"),
    ("repairs", "RepairTimeline"),
    ("invoices", "Invoice"),
    ("notifications", "Notification"),
]


def normalize_export(records: list[dict]) -> list[dict]:
    """Normalize MySQL/SQLite values that conflict with PostgreSQL constraints."""
    for obj in records:
        if obj.get("model") == "authentication.user":
            fields = obj.get("fields", {})
            if fields.get("email") == "":
                fields["email"] = None
            if fields.get("mobile") == "":
                fields["mobile"] = None
    return records


def cmd_export(output_path: Path) -> None:
    """Export core Django data without colliding contenttypes/permissions."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    buf = StringIO()
    call_command(
        "dumpdata",
        natural_foreign=True,
        natural_primary=True,
        exclude=["contenttypes", "auth.permission", "admin.logentry", "sessions.session"],
        indent=2,
        stdout=buf,
    )
    records = normalize_export(json.loads(buf.getvalue()))
    output_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Exported {len(records)} records from '{connection.vendor}' to {output_path}")
    cmd_verify()


def reset_postgres_sequences() -> None:
    """Advance PostgreSQL serial/identity sequences after loaddata."""
    if connection.vendor != "postgresql":
        return
    app_labels = sorted({app_label for app_label, _ in CORE_MODELS})
    buf = StringIO()
    call_command("sqlsequencereset", *app_labels, stdout=buf, no_color=True)
    sql = buf.getvalue().strip()
    if not sql:
        return
    with connection.cursor() as cursor:
        for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
            cursor.execute(stmt)
    print("Reset PostgreSQL primary key sequences.")


def cmd_import(input_path: Path) -> None:
    """Load normalized JSON export into target PostgreSQL database safely."""
    if connection.vendor != "postgresql":
        raise SystemExit(
            f"Refusing to import: active database vendor is '{connection.vendor}', expected 'postgresql'."
        )
    if not input_path.exists():
        raise SystemExit(f"Input file not found: {input_path}")

    with transaction.atomic():
        call_command("loaddata", str(input_path))
        reset_postgres_sequences()

    print(f"Imported records from {input_path} into PostgreSQL.")
    cmd_verify()


def cmd_verify() -> None:
    """Verify database connection and print row counts for all core models."""
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute("SELECT version();")
            print(f"PostgreSQL connected: {cursor.fetchone()[0]}")
        else:
            print(f"Connected database vendor: {connection.vendor}")

    print("\nTable Row Counts:")
    for app_label, model_name in CORE_MODELS:
        model = apps.get_model(app_label, model_name)
        print(f"  {app_label}.{model_name}: {model.objects.count()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AMW Supabase PostgreSQL migration utility")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="Export data from current source DB (MySQL/SQLite)")
    p_exp.add_argument("--output", default="backups/source_export.json")

    p_imp = sub.add_parser("import", help="Import exported JSON into Supabase PostgreSQL")
    p_imp.add_argument("--input", default="backups/source_export.json")

    sub.add_parser("verify", help="Verify DB connection and print model row counts")

    args = parser.parse_args()
    if args.command == "export":
        cmd_export(BASE_DIR / args.output)
    elif args.command == "import":
        cmd_import(BASE_DIR / args.input)
    elif args.command == "verify":
        cmd_verify()


if __name__ == "__main__":
    main()
