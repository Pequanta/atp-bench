"""The atp terminal application."""
import argparse
import json
import os
import sqlite3
import sys
import time

from .intake import TIME_LIMIT, managed_request, statement_text
from .archives import link_archive
from .omega_channel import resolve_profile, saved_profile
from .protocol import notify
from .render import PHASES, display_text, evidence, profile_text, readable_evidence, summary
from .runtime import ensure_service, stop_service, workspace
from .service import serve
from .sessions import Sessions

HELP = ("Paste a theorem or type draft. Finish on a separate line with :preview or :cancel. Use status, wait, evidence, list, open NUMBER, or exit.\n"
        "Use show submitted statement or show run evidence to inspect a saved task.")


def submit(store, home, statement, profile=None):
    row = store.submit(statement, profile=profile)
    ensure_service(home)
    notify(home)
    print(f"Saved as theorem #{row['number']}. " + profile_text(saved_profile(row), json.loads(row["request"])), flush=True)
    return row["number"]


def history(store):
    rows = list(store.history())
    if not rows:
        print("No saved theorems.")
    for row in rows:
        title = display_text(row["statement"]).splitlines()[0]
        print(f"#{row['number']}  {title}  [{PHASES.get(row['phase'], 'Processing.')}]")


def draft(first_line=None, *, mode="reference"):
    lines = [] if first_line is None else [first_line]
    print("Enter theorem lines. Use :preview to finish, :cancel to discard. "
          "Double a leading colon to enter a literal command.")
    try:
        while True:
            line = input("… ")
            if line == ":cancel":
                break
            if line != ":preview":
                lines.append(line[1:] if line.startswith("::") else line)
                continue
            statement = "\n".join(lines)
            print("Draft preview")
            print(display_text(statement))
            try:
                statement_text(statement)
                profile = resolve_profile(mode)
                print(profile_text(profile, managed_request(statement, None, workspace=profile["mode"])))
                valid = True
            except ValueError as exc:
                print(display_text(exc))
                valid = False
            while True:
                choice = input("Submit, Edit or Cancel? " if valid else "Edit or Cancel? ").strip().casefold()
                if choice == "submit" and valid:
                    return statement, profile
                if choice == "edit":
                    lines.clear()
                    print("Enter the revised theorem in full, then :preview.")
                    break
                if choice == "cancel":
                    print("Draft discarded.")
                    return None
    except (EOFError, KeyboardInterrupt):
        print()
    print("Draft discarded.")
    return None


def wait(store, row, timeout):
    terminal = {"expired", "needs-attention", "unavailable"}
    if row["report"] is None and row["phase"] not in terminal:
        ensure_service(store.home)
    end = time.monotonic() + timeout
    while row["report"] is None and row["phase"] not in terminal:
        if time.monotonic() >= end:
            print(summary(row, store.home))
            return 2
        time.sleep(0.1)
        row = store.get(row["number"])
    print(summary(row, store.home))
    return 0 if row["report"] is not None else 1


def interact(store, home, mode="reference"):
    selected = store.get()
    number = selected["number"] if selected else None
    print(f"ATP Workbench · {mode} mode")
    if selected:
        print(summary(selected, home))
    print(HELP)
    leading_blanks = []
    while True:
        try:
            text = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        command = text.strip().casefold()
        if command in {"exit", "quit"}:
            break
        if not command:
            leading_blanks.append(text)
            continue
        first_line = "\n".join([*leading_blanks, text])
        leading_blanks.clear()
        try:
            if command == "list" or command == "show my earlier theorems":
                history(store)
            elif command.startswith("open ") and command[5:].strip().isdecimal():
                selected = store.get(int(command[5:].strip()))
                number = selected["number"]
                print(summary(selected, home))
            elif command in {"status", "what happened?", "wait", "evidence", "show evidence", "show run evidence", "show submitted statement"}:
                selected = store.get(number)
                if selected is None:
                    print("No saved theorems.")
                elif command == "wait":
                    wait(store, selected, TIME_LIMIT + 30)
                elif "evidence" in command:
                    print(readable_evidence(store, selected))
                elif command == "show submitted statement":
                    print(display_text(selected["statement"]))
                else:
                    print(summary(selected, home))
            elif command == "help":
                print(HELP)
            else:
                statement = draft(None if command == "draft" else first_line, mode=mode)
                if statement is not None:
                    number = submit(store, home, *statement)
        except ValueError as exc:
            print(display_text(exc))
    print("Detached. Saved work is available next time.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="atp", description="Persistent ATP terminal workbench")
    parser.add_argument("--home", help="workspace directory (default: ATP_WORKBENCH_HOME or per-user data)")
    parser.add_argument("--mode", choices=("reference", "live"), default=os.environ.get("ATP_WORKBENCH_MODE", "reference"),
                        help="engine for new submissions (default: ATP_WORKBENCH_MODE or reference)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("submit", help="save a theorem and dispatch in the background").add_argument("statement")
    for name in ("status", "evidence", "wait"):
        command = sub.add_parser(name)
        command.add_argument("number", type=int, nargs="?", help="defaults to the latest theorem")
        if name == "wait":
            command.add_argument("--timeout", type=int, default=TIME_LIMIT + 30,
                                 help="seconds to observe before detaching")
    link = sub.add_parser("link-evidence", help="attach a retained managed-run archive for read-only inspection")
    link.add_argument("number", type=int)
    link.add_argument("directory")
    link.add_argument("--manifest", help="JSON manifest with artifact roles and SHA-256 hashes")
    sub.add_parser("list")
    sub.add_parser("shutdown", help="stop the local service after its current step and retain all work")
    sub.add_parser("serve", help="run the workspace service in the foreground")
    args = parser.parse_args(argv)
    if args.command == "wait" and args.timeout < 0:
        parser.error("wait timeout must be nonnegative")
    try:
        home = workspace(args.home)
        if args.command == "shutdown":
            stop_service(home)
            print("The service is stopped. Saved tasks retain their original deadlines.")
            return 0
        if args.command == "serve":
            serve(home)
            return 0
        store = Sessions(home)
        try:
            if args.command is None:
                interact(store, home, args.mode)
            elif args.command == "submit":
                submit(store, home, statement_text(args.statement), resolve_profile(args.mode))
            elif args.command == "link-evidence":
                link_archive(store, args.number, args.directory, args.manifest)
                print(readable_evidence(store, store.get(args.number)))
            elif args.command == "list":
                history(store)
            else:
                row = store.get(args.number)
                if row is None:
                    print("No saved theorems.")
                    return 1
                if args.command == "wait":
                    return wait(store, row, args.timeout)
                print(evidence(row) if args.command == "evidence" else summary(row, home))
        finally:
            store.close()
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(display_text(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Detached.", file=sys.stderr)
        return 130
    return 0
