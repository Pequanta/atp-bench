"""The atp terminal application."""
import argparse
import json
import os
import re
import sqlite3
import sys
import time

from .intake import TIME_LIMIT, managed_request, statement_text
from .archives import link_archive
from .events import ProofEvents
from .omega_channel import resolve_profile, saved_profile
from .proof_views import PARTS, proof_view
from .protocol import notify
from .render import PHASES, display_text, evidence, profile_text, readable_evidence, summary
from .runtime import ensure_service, stop_service, workspace
from .service import serve
from .sessions import Sessions, aborted_report

HELP = ("Paste a theorem or type draft. Finish on a separate line with :preview or :cancel. Use status, wait [NUMBER], abort [NUMBER], evidence, list, open NUMBER, or exit.\n"
        "Use show submitted statement, show run evidence, show lean, show replay, show certificate, or show trace.")
SHOW_COMMANDS = {f"show {part}": part for part in PARTS}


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
    terminal = {"expired", "needs-attention", "unavailable", "aborted"}
    events = ProofEvents(store.home, row)
    if row["phase"] == "stopping" or (row["report"] is None and row["phase"] not in terminal):
        ensure_service(store.home)
    end = time.monotonic() + timeout
    print(f"Proof events for theorem #{row['number']}", flush=True)
    while True:
        for event in events.read(row):
            print(event, flush=True)
        if (row["report"] is not None and row["phase"] != "stopping") or row["phase"] in terminal:
            print(summary(row, store.home))
            return 0 if row["report"] is not None else 1
        if time.monotonic() >= end:
            print(summary(row, store.home))
            print("Observation timeout reached. Detached from wait.")
            return 2
        time.sleep(0.1)
        row = store.get(row["number"])


def abort(store, number):
    row = store.request_abort(number)
    report = json.loads(row["report"]) if row["report"] else {}
    if row["phase"] == "aborted" or aborted_report(report):
        message = "Aborted." if report else "Aborted before dispatch."
    elif row["phase"] == "stopping" or (row["abort_requested"] and not report):
        ensure_service(store.home)
        notify(store.home)
        message = f"Abort requested. Use wait {row['number']} to follow settlement."
    elif report:
        if row["phase"] == "cycle-finished" or report.get("execution_settled"):
            message = "Already finished."
        else:
            print(f"Theorem #{row['number']} · Final report received. The receiver has no active cycle to cancel. "
                  "Execution settlement unknown.", file=sys.stderr)
            return 1
    else:
        message = PHASES[row["phase"]]
    print(f"Theorem #{row['number']} · {message}", flush=True)
    return 0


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
            elif match := re.fullmatch(r"(abort|wait)(?:\s+(\d+))?", command):
                target = int(match[2]) if match[2] else number
                if match[1] == "abort":
                    abort(store, target)
                else:
                    selected = store.get(target)
                    if selected is None:
                        raise ValueError("No saved theorems.")
                    try:
                        wait(store, selected, TIME_LIMIT + 30)
                    except KeyboardInterrupt:
                        print("\nDetached from wait.")
            elif command in SHOW_COMMANDS or command in {"status", "what happened?", "evidence", "show evidence", "show run evidence", "show submitted statement"}:
                selected = store.get(number)
                if selected is None:
                    print("No saved theorems.")
                elif command in SHOW_COMMANDS:
                    print(display_text(proof_view(home, selected, SHOW_COMMANDS[command])).rstrip("\n"))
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
    show = sub.add_parser("show", help="inspect the saved Lean source, replay receipt, certificate, or tactic trace")
    show.add_argument("part", choices=PARTS)
    show.add_argument("number", type=int, nargs="?", help="defaults to the latest theorem")
    for name, help_text in (("status", "show current status"), ("evidence", "print the final report"),
                            ("wait", "follow proof events through the final report"), ("abort", "stop a proof search")):
        command = sub.add_parser(name, help=help_text)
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
            elif args.command == "abort":
                return abort(store, args.number)
            elif args.command == "show":
                row = store.get(args.number)
                if row is None:
                    raise ValueError("No saved theorems.")
                text = proof_view(home, row, args.part)
                sys.stdout.write(display_text(text) if sys.stdout.isatty() else text)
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
