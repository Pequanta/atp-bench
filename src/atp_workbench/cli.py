"""The atp terminal application."""
import argparse
import sqlite3
import sys
import time

from .intake import TIME_LIMIT, statement_text
from .protocol import notify
from .render import PHASES, display_text, evidence, summary
from .runtime import ensure_service, stop_service, workspace
from .service import serve
from .sessions import Sessions

HELP = ("Paste a theorem or type draft. Finish on a separate line with :preview or :cancel. Use status, evidence, list, open NUMBER, or exit.\n"
        "Each submission allows one reference cycle and four minutes. Exit leaves it running.")


def submit(store, home, statement):
    row = store.submit(statement)
    notify(home)
    print(f"Saved as theorem #{row['number']}. One reference cycle, four-minute deadline.", flush=True)
    return row["number"]


def history(store):
    rows = list(store.history())
    if not rows:
        print("No saved theorems.")
    for row in rows:
        title = display_text(row["statement"]).splitlines()[0]
        print(f"#{row['number']}  {title}  [{PHASES.get(row['phase'], 'Processing.')}]")


def draft(first_line=None):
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
                valid = True
            except ValueError as exc:
                print(display_text(exc))
                valid = False
            while True:
                choice = input("Submit, Edit or Cancel? " if valid else "Edit or Cancel? ").strip().casefold()
                if choice == "submit" and valid:
                    return statement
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


def interact(store, home):
    selected = store.get()
    number = selected["number"] if selected else None
    print("ATP Workbench · scripted reference engine")
    if selected:
        print(summary(selected))
    print(HELP)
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
            continue
        try:
            if command == "list" or command == "show my earlier theorems":
                history(store)
            elif command.startswith("open "):
                selected = store.get(int(command[5:].strip()))
                number = selected["number"]
                print(summary(selected))
            elif command in {"status", "what happened?", "evidence", "show evidence"}:
                selected = store.get(number)
                if selected is None:
                    print("No saved theorems.")
                else:
                    print(evidence(selected) if "evidence" in command else summary(selected))
            elif command == "help":
                print(HELP)
            else:
                statement = draft(None if command == "draft" else text)
                if statement is not None:
                    number = submit(store, home, statement)
        except ValueError as exc:
            print(display_text(exc))
    print("Detached. Saved work is available next time.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="atp", description="Persistent ATP terminal workbench")
    parser.add_argument("--home", help="workspace directory (default: ATP_WORKBENCH_HOME or per-user data)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("submit", help="save a theorem and dispatch in the background").add_argument("statement")
    for name in ("status", "evidence", "wait"):
        command = sub.add_parser(name)
        command.add_argument("number", type=int, nargs="?", help="defaults to the latest theorem")
        if name == "wait":
            command.add_argument("--timeout", type=int, default=TIME_LIMIT + 30,
                                 help="seconds to observe before detaching")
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
            ensure_service(home)
            if args.command is None:
                interact(store, home)
            elif args.command == "submit":
                submit(store, home, args.statement)
            elif args.command == "list":
                history(store)
            else:
                row = store.get(args.number)
                if row is None:
                    print("No saved theorems.")
                    return 1
                if args.command == "wait":
                    end = time.monotonic() + args.timeout
                    while row["report"] is None and row["phase"] not in {"expired", "needs-attention"}:
                        if time.monotonic() >= end:
                            print(summary(row))
                            return 2
                        time.sleep(0.1)
                        row = store.get(row["number"])
                print(evidence(row) if args.command == "evidence" else summary(row))
                if args.command == "wait" and row["report"] is None:
                    return 1
        finally:
            store.close()
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(display_text(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Detached.", file=sys.stderr)
        return 130
    return 0
