import unittest

from django.test import override_settings


class DeploymentSettingsTests(unittest.TestCase):
    """Settings are read from the environment; run in a subprocess since they load once."""

    PROD_ENV = {
        "DJANGO_SECRET_KEY": "prod-dummy-key-0123456789-abcdefghijklmnopqrstuvwxyz-ABCDEFGHIJ",
        "DJANGO_ALLOWED_HOSTS": "example.com, www.example.com",
        "DJANGO_CSRF_TRUSTED_ORIGINS": "https://example.com",
        "DJANGO_BEHIND_PROXY": "1",
    }

    def _manage(self, *args, **env):
        import os
        import subprocess
        import sys
        from pathlib import Path

        base = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "DATABASE_PATH"))}
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=Path(__file__).resolve().parent.parent.parent,
            env={**base, **env},
            check=False,
            capture_output=True,
            text=True,
        )

    def _setting(self, expression, **env):
        code = f"from django.conf import settings; print(repr(settings.{expression}))"
        result = self._manage("shell", "-c", code, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().splitlines()[-1]

    def test_production_requires_secret_key(self):
        result = self._manage("check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", result.stderr)

    def test_production_defaults_are_safe(self):
        self.assertEqual(self._setting("DEBUG", **self.PROD_ENV), "False")
        self.assertEqual(self._setting("ALLOWED_HOSTS", **self.PROD_ENV), "['example.com', 'www.example.com']")
        self.assertEqual(self._setting("CSRF_TRUSTED_ORIGINS", **self.PROD_ENV), "['https://example.com']")
        self.assertEqual(self._setting("SESSION_COOKIE_SECURE", **self.PROD_ENV), "True")
        self.assertEqual(
            self._setting("DATABASES['default']['NAME']", **self.PROD_ENV), "'/var/opt/babylon/db.sqlite3'"
        )

    def test_database_path_from_env(self):
        env = dict(self.PROD_ENV, DATABASE_PATH="/tmp/x.sqlite3")
        self.assertEqual(self._setting("DATABASES['default']['NAME']", **env), "'/tmp/x.sqlite3'")

    def test_database_uses_wal_with_busy_timeout(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env = {"DJANGO_DEVELOPMENT": "1", "DATABASE_PATH": f"{tmp}/db.sqlite3"}
            code = (
                "from django.db import connection as c; cur = c.cursor(); "
                "print(cur.execute('PRAGMA journal_mode').fetchone()[0], "
                "cur.execute('PRAGMA busy_timeout').fetchone()[0], "
                "cur.execute('PRAGMA synchronous').fetchone()[0])"
            )
            result = self._manage("shell", "-c", code, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "wal 5000 1")
        self.assertEqual(
            self._setting("DATABASES['default']['OPTIONS']['transaction_mode']", **self.PROD_ENV), "'IMMEDIATE'"
        )

    def test_development_defaults(self):
        self.assertEqual(self._setting("DEBUG", DJANGO_DEVELOPMENT="1"), "True")
        self.assertEqual(self._setting("SESSION_COOKIE_SECURE", DJANGO_DEVELOPMENT="1"), "False")

    def test_check_deploy_is_clean_in_production(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(self.PROD_ENV, DATABASE_PATH=f"{tmp}/db.sqlite3")
            result = self._manage("check", "--deploy", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no issues", result.stdout + result.stderr)


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.src = self.tmp / "db.sqlite3"
        conn = sqlite3.connect(self.src)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.executemany("INSERT INTO t (v) VALUES (?)", [("a",), ("b",), ("c",)])
        conn.commit()
        conn.close()

    def test_backup_restore_roundtrip_passes_integrity_check(self):
        import sqlite3

        from library.services import database_backup as db

        backup = db.create_backup(self.src, self.tmp / "backups")
        self.assertEqual(db.integrity_check(backup), [])
        self.src.write_bytes(b"garbage" * 100)  # simulate a corrupted database
        self.assertNotEqual(db.integrity_check(self.src), [])
        moved = db.restore_backup(backup, self.src)
        assert moved is not None
        self.assertEqual(moved.name, "db.sqlite3.before-restore")
        self.assertEqual(db.integrity_check(self.src), [])
        conn = sqlite3.connect(self.src)
        self.assertEqual(conn.execute("SELECT count(*) FROM t").fetchone()[0], 3)
        conn.close()

    def test_prunes_old_backups(self):
        from library.services import database_backup as db

        backups = self.tmp / "b"
        backups.mkdir()
        for name in ("db-20200101-000000.sqlite3", "db-20200102-000000.sqlite3"):
            (backups / name).write_bytes(b"x")
        new = db.create_backup(self.src, backups, keep=2)
        self.assertEqual(db.list_backups(backups)[-1].name, new.name)
        self.assertEqual(len(db.list_backups(backups)), 2)

    def test_restore_rejects_corrupt_backup_and_keeps_database(self):
        from library.services import database_backup as db

        bad = self.tmp / "bad.sqlite3"
        bad.write_bytes(b"not a database" * 100)
        with self.assertRaises(db.BackupError):
            db.restore_backup(bad, self.src)
        self.assertEqual(db.integrity_check(self.src), [])

    def test_commands(self):
        from io import StringIO

        from django.core.management import CommandError, call_command

        conf = {"DATABASE_PATH": str(self.src), "BACKUP_DIR": str(self.tmp / "b"), "BACKUP_KEEP": 3}
        with override_settings(**conf):
            call_command("backup_database", stdout=StringIO())
            backup = next((self.tmp / "b").glob("db-*.sqlite3"))
            call_command("check_database", str(backup), stdout=StringIO())
            with self.assertRaises(CommandError):
                call_command("restore_database", str(backup))  # needs --yes
            call_command("restore_database", str(backup), "--yes", stdout=StringIO())
            call_command("check_database", stdout=StringIO())
