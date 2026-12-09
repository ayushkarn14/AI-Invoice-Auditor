import sqlite3
from pathlib import Path


DATABASE_PATH = Path(__file__).resolve().parent / "database.db"


def view_database(database_path: Path = DATABASE_PATH) -> None:
    if not database_path.exists():
        print(f"Database not found: {database_path}")
        return

    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row

        tables = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()

        print(f"Database: {database_path}")

        if not tables:
            print("No tables found.")
            return

        for table_row in tables:
            table_name = table_row["name"]
            escaped_table_name = table_name.replace('"', '""')

            rows = connection.execute(
                f'SELECT * FROM "{escaped_table_name}"'
            ).fetchall()

            print(f"\n=== {table_name} ({len(rows)} rows) ===")

            if not rows:
                print("(empty)")
                continue

            columns = list(rows[0].keys())
            print(" | ".join(columns))
            print("-+-".join("-" * len(column) for column in columns))

            for row in rows:
                print(" | ".join("NULL" if row[column] is None else str(row[column]) for column in columns))


if __name__ == "__main__":
    view_database()
