# -*- coding: utf-8 -*-
"""
Manage block-officer accounts (who may sign in to the officer assistant, and for which blocks).

Run inside the app container:
  python scripts/create_officer.py --list
  python scripts/create_officer.py sonari.bo --name "Sonari Block Officer" --blocks Sonari
  python scripts/create_officer.py sonari.bo --blocks "Sonari, Dhemaji Pathar"   (existing: replace blocks)
  python scripts/create_officer.py sonari.bo --reset-password
  python scripts/create_officer.py sonari.bo --deactivate      (or --activate)

A new or reset password is generated and printed once, unless --ask-password is given, in which
case it is typed in (hidden). Only a salted hash is stored. Past decisions keep the officer's name
even after deactivation.
"""

import os
import re
import sys
import getpass
import secrets
import argparse

from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as portal          # noqa: E402
import agent_api              # noqa: E402

USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,49}")
MIN_PASSWORD = 10


def fail(msg):
    print("error: " + msg)
    sys.exit(1)


def new_password(ask):
    if not ask:
        return secrets.token_urlsafe(12)
    first = getpass.getpass("New password (min %d characters): " % MIN_PASSWORD)
    if len(first) < MIN_PASSWORD:
        fail("password too short")
    if getpass.getpass("Repeat password: ") != first:
        fail("passwords do not match")
    return first


def parse_blocks(raw):
    blocks = [b.strip() for b in raw.split(",") if b.strip()]
    bad = [b for b in blocks if b not in portal.BLOCKS]
    if not blocks or bad:
        fail("blocks must be from: " + ", ".join(portal.BLOCKS))
    outside = [b for b in blocks if b not in portal.AGENT_BLOCKS]
    if outside:
        print("note: %s not in the assistant pilot (%s); this officer will not see those cases "
              "through the assistant" % (", ".join(outside), ", ".join(portal.AGENT_BLOCKS)))
    return blocks


def show_all(cur):
    cur.execute("SELECT o.username, o.display_name, o.active, "
                "COALESCE(string_agg(b.block, ', ' ORDER BY b.block), '-') "
                "FROM officers o LEFT JOIN officer_blocks b ON b.username = o.username "
                "GROUP BY o.username, o.display_name, o.active ORDER BY o.username")
    rows = cur.fetchall()
    if not rows:
        print("no officers yet (the departmental admin always exists, set by ADMIN_PASSWORD)")
    for u, name, active, blocks in rows:
        print("%-20s %-28s %-8s %s" % (u, name or "", "active" if active else "INACTIVE", blocks))


def main():
    ap = argparse.ArgumentParser(description="Manage block-officer accounts.")
    ap.add_argument("username", nargs="?")
    ap.add_argument("--name", help="display name, e.g. 'Sonari Block Officer'")
    ap.add_argument("--blocks", help="comma-separated blocks; replaces existing ones")
    ap.add_argument("--ask-password", action="store_true", help="type the password instead of generating one")
    ap.add_argument("--reset-password", action="store_true")
    ap.add_argument("--deactivate", action="store_true")
    ap.add_argument("--activate", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    agent_api.ensure_schema()
    conn = portal.get_db()
    cur = conn.cursor()
    if a.list:
        show_all(cur)
        return
    if not a.username:
        ap.error("give a username, or --list")
    user = a.username.strip().lower()
    if user == portal.ADMIN_USERNAME:
        fail("'%s' is the departmental admin; its password is set by ADMIN_PASSWORD" % user)
    if not USERNAME.fullmatch(user):
        fail("username: 3-50 characters, lowercase letters, digits, '.', '_' or '-'")

    cur.execute("SELECT active FROM officers WHERE username = %s", (user,))
    exists = cur.fetchone() is not None
    password = None

    if not exists:
        if not a.blocks:
            fail("new officer: --blocks is required")
        blocks = parse_blocks(a.blocks)
        password = new_password(a.ask_password)
        cur.execute("INSERT INTO officers (username, display_name, password_hash, active) "
                    "VALUES (%s, %s, %s, TRUE)",
                    (user, (a.name or user)[:100], generate_password_hash(password)))
        cur.executemany("INSERT INTO officer_blocks (username, block) VALUES (%s, %s)",
                        [(user, b) for b in blocks])
        print("created %s for %s" % (user, ", ".join(blocks)))
    else:
        if a.name:
            cur.execute("UPDATE officers SET display_name = %s WHERE username = %s", (a.name[:100], user))
        if a.blocks:
            blocks = parse_blocks(a.blocks)
            cur.execute("DELETE FROM officer_blocks WHERE username = %s", (user,))
            cur.executemany("INSERT INTO officer_blocks (username, block) VALUES (%s, %s)",
                            [(user, b) for b in blocks])
            print("%s now covers %s" % (user, ", ".join(blocks)))
        if a.reset_password:
            password = new_password(a.ask_password)
            cur.execute("UPDATE officers SET password_hash = %s WHERE username = %s",
                        (generate_password_hash(password), user))
            print("password reset for %s" % user)
        if a.deactivate or a.activate:
            cur.execute("UPDATE officers SET active = %s WHERE username = %s", (bool(a.activate), user))
            print("%s is now %s" % (user, "active" if a.activate else "INACTIVE (cannot sign in)"))
        if not (a.name or a.blocks or a.reset_password or a.deactivate or a.activate):
            fail("%s already exists; use --blocks, --name, --reset-password, --deactivate or --activate" % user)
    conn.commit()
    cur.close(); conn.close()

    if password and not a.ask_password:
        print("")
        print("  password for %s: %s" % (user, password))
        print("  shown once; store it safely. It is not saved anywhere in readable form.")


if __name__ == "__main__":
    main()
