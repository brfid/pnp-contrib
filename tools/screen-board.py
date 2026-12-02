#!/usr/bin/env python3
"""Take a read-only shortlist snapshot of the desk and upstream proof repository."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from pnp_public import OUTSIDE, UNIT, changed_paths, desk_url, get_desk, graphql, main_tree, related

LOCAL = Path(__file__).resolve().parents[1] / ".local"
DEFAULT_PROOFS = LOCAL / "pequalnp-proofs"
DEFAULT_CACHE = LOCAL / "board-witness-index.json"
INDEX_VERSION = 1
INDEX_SCOPE = ("Literal AND/OR/NOT Circuit definitions in tracked Outside Lean sources at local HEAD, "
               "simulated on 5×5 and 6×6 one-hot tables. Computed circuits and other Lean forms may be missed. "
               "Witnesses are upper bounds. Exact statements and lower bounds require separate checking.")
UNIT_TOKEN = re.compile(r"(?<!\w)L-[a-z]+-[0-9]+(?![\w-])", re.I)
LEAN_UNIT = re.compile(r"(?:L_([a-z]+_[0-9]+)|V_([a-z]+_[0-9]+)__k[0-9]+)\.lean")
TABLE = re.compile(r"^On one active row and one active column, "
                   r"table (\d+) needs exactly VALUE AND/OR/NOT gates of fan-in at most two$", re.I)
SIX_MONO = re.compile(r"^Six-by-six table (\d+) on one active row and one active column "
                      r"needs exactly VALUE AND/OR gates of fan-in at most two, each reading earlier wires\. No NOT\.$", re.I)
SIX_ONE = re.compile(r"^Six-by-six table (\d+) needs exactly VALUE AND/OR/NOT gates with at most one NOT "
                     r"and at most two earlier wires per gate on one active row and column$", re.I)
CIRCUIT = re.compile(r"(?m)^[ \t]*(?:private[ \t]+)?(?:def|abbrev)\s+(\w+)\s*:\s*"
                     r"(?:PEqualNP\.CircuitLowerBounds\.|CircuitLowerBounds\.)?Circuit\s*:=\s*"
                     r"(?:⟨\s*\[(.*?)\]\s*,\s*(\d+)\s*⟩|"
                     r"\{\s*gates\s*:=\s*\[(.*?)\]\s*,?\s*output\s*:=\s*(\d+)\s*\})", re.S)
GATE = re.compile(r"\s*⟨\s*(?:(?:[\w.]+)?GateOp)?\.(and|or|not)\s*,\s*"
                  r"\[\s*((?:\d+(?:\s*,\s*\d+)*)?)\s*\]\s*⟩\s*(,|$)")
LIMITATION = ("Snapshot for selecting candidates. The open PR crawl uses titles, heads and desk references; "
              "filename lookups are scoped to those leads. Run tools/candidate-preflight.py on finalists to "
              "read exact desk statements and check merged and closed PR history and checker verdicts.")


def filename_unit(name):
    match = LEAN_UNIT.fullmatch(name)
    if match:
        return "L-" + (match[1] or match[2]).replace("_", "-")
    return None


def board_rows(board):
    rows = {}
    for row in board["gaps"]:
        unit = row["id"]
        if not UNIT.fullmatch(unit) or unit in rows or not isinstance(row.get("title"), str):
            raise ValueError("Invalid or duplicate desk row")
        if type(row.get("offerable")) is not bool:
            raise ValueError(f"Desk row {unit} is missing offerability")
        rows[unit] = row
    return rows


def open_pull_requests():
    """Scan open titles and heads directly from the repository in bulk."""
    prs, errors, notes, cursors = {}, [], [], set()
    cursor = None
    while True:
        after = ",after:" + json.dumps(cursor) if cursor else ""
        query = ('{repository(owner:"open-goat",name:"pequalnp-proofs"){'
                 'pullRequests(first:100,states:[OPEN],orderBy:{field:CREATED_AT,direction:ASC}' +
                 after + '){totalCount pageInfo{hasNextPage endCursor} nodes{number title url headRefName headRefOid}}}}')
        try:
            page = graphql(query)["repository"]["pullRequests"]
            for pr in page["nodes"]:
                number = pr["number"]
                if number in prs and not notes:
                    notes.append("Open PR membership changed during pagination")
                prs[number] = pr
            if not page["pageInfo"]["hasNextPage"]:
                if len(prs) != page["totalCount"]:
                    notes.append(f"Open PR total moved during pagination ({len(prs)} seen, {page['totalCount']} at last page)")
                break
            cursor = page["pageInfo"]["endCursor"]
            if not cursor or cursor in cursors:
                raise ValueError("Invalid open PR pagination cursor")
            cursors.add(cursor)
        except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(str(exc))
            break
    return prs, errors, notes


def attach_matching_paths(prs, rows, family):
    """Confirm filenames only for shortlist and explicit paired-unit PR leads."""
    ids = {unit for unit, row in rows.items()
           if row["offerable"] and (not family or unit.split("-")[1] == family)}
    selected = set(ids)
    for unit, row in rows.items():
        linked = related(row)
        if unit in ids:
            selected.update(linked)
        if linked & ids:
            selected.add(unit)
    preliminary = index_prs(prs, rows)
    numbers = {pr["number"] for unit in selected for pr in preliminary[unit]}
    if not numbers:
        return []
    heads = {number: prs[number]["headRefOid"] for number in numbers}
    paths, errors = changed_paths(sorted(numbers), expected_heads=heads)
    for number, files in paths.items():
        prs[number]["paths"] = files
    return [f"PR #{number} paths: {error}" for number, error in sorted(errors.items())]


def index_prs(prs, rows):
    hits = defaultdict(list)
    for number, pr in sorted(prs.items()):
        matches = defaultdict(set)
        head = pr["headRefName"]
        for field, value in (("title", pr["title"]), ("head", head)):
            for unit in UNIT_TOKEN.findall(value):
                matches["L-" + unit[2:].lower()].add(field)
        if (unit := filename_unit(head + ".lean")):
            matches[unit].add("head")
        for path, change in pr.get("paths", {}).items():
            prefix, _, name = path.rpartition("/")
            if prefix == OUTSIDE and change not in ("REMOVED", "DELETED") and (unit := filename_unit(name)):
                matches[unit].add("path")
        for unit in matches:
            hits[unit].append({"number": number, "url": pr["url"], "evidence": sorted(matches[unit])})
    for unit, row in rows.items():
        matched = {pr["number"] for pr in hits[unit]}
        for number in row.get("pr_numbers") or []:
            if number in prs and number not in matched:
                hits[unit].append({"number": number, "url": prs[number]["url"], "evidence": ["desk"]})
    return hits


def circuit_target(row):
    """Recognize posted one-hot value families, with numbering and gate conventions."""
    if row.get("kind") != "value":
        return None
    title = row["title"]
    for pattern, side, model in ((SIX_MONO, 6, "monotone"), (SIX_ONE, 6, "one-not"), (TABLE, 5, "and-or-not")):
        match = pattern.search(title)
        if match and int(match[1]) < 1 << (side * side):
            return {"side": side, "table": int(match[1]), "model": model}
    return None


def decode_gates(body):
    gates = []
    while body:
        match = GATE.match(body)
        if not match:
            return None
        gates.append((match[1], [int(wire) for wire in match[2].split(",")] if match[2] else []))
        body = body[match.end():].lstrip()
    return gates


def gate_table(gates, output, side):
    """Evaluate a circuit on all one-hot row/column inputs in parallel."""
    full = (1 << (side * side)) - 1
    wires = [((1 << side) - 1) << (row * side) for row in range(side)]
    wires.extend(sum(1 << (side * row + col) for row in range(side)) for col in range(side))
    for op, inputs in gates:
        if len(inputs) > 2 or any(wire >= len(wires) for wire in inputs):
            return None
        if op == "not":
            result = full ^ (wires[inputs[0]] if inputs else 0)
        else:
            result = full if op == "and" else 0
            for wire in inputs:
                result = result & wires[wire] if op == "and" else result | wires[wire]
        wires.append(result)
    return wires[output] if output < len(wires) else None


def witness_index(checkout, targets, cache=None):
    """Find common literal Circuit definitions in tracked HEAD and simulate their gates."""
    if not checkout.is_dir():
        raise ValueError(f"Proofs checkout unavailable at {checkout}; set --proofs or PNP_PROOFS_DIR")
    wanted = {(target["side"], target["table"]) for target in targets if target}
    if not wanted:
        return {}, None
    git = ["git", "-C", str(checkout)]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}

    def git_run(args, **kwargs):
        result = subprocess.run([*git, *args], capture_output=True, timeout=90, env=env, **kwargs)
        allowed = (0, 1) if args[0] == "grep" else (0,)
        if result.returncode not in allowed:
            raise ValueError(result.stderr.decode(errors="replace").strip()[:400] or f"git {args[0]} failed")
        return result.stdout

    ref = git_run(["rev-parse", "--verify", "HEAD^{commit}"]).decode().strip()
    tree = git_run(["rev-parse", "--verify", f"{ref}:{OUTSIDE}"]).decode().strip()
    if cache:
        try:
            saved = json.loads(cache.read_text())
            if saved["version"] == INDEX_VERSION and saved["tree"] == tree:
                return {key: saved["tables"].get(f"{key[0]}:{key[1]}", []) for key in wanted}, ref
        except (KeyError, OSError, TypeError, ValueError):
            pass  # Missing or invalid cache can be rebuilt from Git.
    search = (r"^[[:blank:]]*(private[[:blank:]]+)?(def|abbrev)[[:blank:]]+"
              r"[[:alnum:]_]+[[:blank:]]*:[[:blank:]]*([[:alnum:]_]+\.)*Circuit[[:blank:]]*:=")
    names = git_run(["grep", "-l", "-z", "-I", "-E", search, ref, "--", f"{OUTSIDE}/*.lean"])
    objects = names.rstrip(b"\0").split(b"\0") if names else []
    index = defaultdict(list)
    # Bound memory use for repositories containing large generated proof certificates.
    for first in range(0, len(objects), 64):
        batch = objects[first:first + 64]
        contents = git_run(["cat-file", "--batch"], input=b"\n".join(batch) + b"\n")
        offset = 0
        for obj in batch:
            end = contents.index(b"\n", offset)
            header = contents[offset:end].split()
            if len(header) != 3 or header[1] != b"blob":
                raise ValueError("Missing witness source blob")
            size = int(header[2])
            offset = end + size + 2
            source = contents[end + 1:offset - 1].decode()
            name = obj.split(b":", 1)[1].decode()
            for literal in CIRCUIT.finditer(source):
                gates = decode_gates((literal[2] if literal[2] is not None else literal[4]).strip())
                if gates is None:
                    continue
                output = int(literal[3] or literal[5])
                for side in (5, 6):
                    table = gate_table(gates, output, side)
                    if table is not None:
                        index[f"{side}:{table}"].append({"path": name, "definition": literal[1],
                                                         "gates": len(gates),
                                                         "not_gates": sum(op == "not" for op, _ in gates)})
    if cache:
        write_cache(cache, {"version": INDEX_VERSION, "tree": tree, "tables": index})
    return {key: index.get(f"{key[0]}:{key[1]}", []) for key in wanted}, ref


def write_cache(path, data):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".witness-index-",
                                         delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, separators=(",", ":"))
        temporary.replace(path)
    except OSError:
        pass  # A read-only cache location does not prevent using the in-memory index.
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def holder_count(row):
    held, holders = row.get("held"), row.get("holders")
    if (type(held) is not int or held < 0 or not isinstance(holders, list)
            or any(not isinstance(holder, dict) for holder in holders)):
        return None
    return max(held, len(holders))


def viable_witness(row):
    cap = row["value_max"]
    return bool(row["witnesses"] and (type(cap) is not int or row["witnesses"][0]["gates"] <= cap))


def assemble(rows, prs, main_names, index, errors, family):
    main_files = defaultdict(list)
    for name in sorted(main_names):
        if unit := filename_unit(name):
            main_files[unit].append(f"{OUTSIDE}/{name}")
    hits = index_prs(prs, rows)
    pairs = defaultdict(set)
    for unit, row in rows.items():
        for pair in related(row) - {unit}:
            pairs[unit].add(pair)
            pairs[pair].add(unit)
    candidates = []
    for unit, row in rows.items():
        if not row["offerable"] or family and unit.split("-")[1] != family:
            continue
        target = circuit_target(row)
        witnesses = []
        if target:
            not_limit = {"monotone": 0, "one-not": 1}.get(target["model"])
            for witness in index.get((target["side"], target["table"]), []):
                if not_limit is None or witness["not_gates"] <= not_limit:
                    witnesses.append(witness)
            witnesses.sort(key=lambda source: (source["gates"], source["not_gates"],
                                               source["path"], source["definition"]))
        linked = []
        occupied = bool(holder_count(row) or row.get("reserved"))
        matches = bool(main_files[unit] or hits[unit])
        uncertain = holder_count(row) is None or any(name in errors for name in ("board", "open_prs", "main"))
        for other in sorted(pairs[unit]):
            mate = rows.get(other)
            held = holder_count(mate) if mate else None
            linked.append({"unit": other, "offerable": mate["offerable"] if mate else None,
                           "reason": mate.get("reason") if mate else None, "held": held,
                           "holders": mate.get("holders") if mate else None,
                           "main_files": main_files[other], "open_prs": hits[other]})
            occupied |= bool(held)
            matches |= bool(main_files[other] or hits[other])
            uncertain |= held is None
        status = ("filing observed" if matches else "holder or desk restriction observed" if occupied
                  else "inconclusive" if uncertain else "candidate")
        candidates.append({"unit": unit, "title": row["title"], "kind": row.get("kind"),
                           "value_max": row.get("value_max"), "reason": row.get("reason"),
                           "status": status, "held": holder_count(row), "holders": row.get("holders"),
                           "pairs": linked, "main_files": main_files[unit], "open_prs": hits[unit],
                           "target": target, "witnesses": witnesses})
    order = {"candidate": 0, "inconclusive": 1, "holder or desk restriction observed": 2, "filing observed": 3}

    def rank(row):
        witnesses = row["witnesses"]
        upper = witnesses[0]["gates"] if witnesses else float("inf")
        return order[row["status"]], not viable_witness(row), upper, row["unit"]

    return sorted(candidates, key=rank)


def screen(checkout, family=None, limit=20, cache=None):
    errors = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        board_job = pool.submit(get_desk, "board")
        prs_job = pool.submit(open_pull_requests)
        main_job = pool.submit(main_tree, None, local_checkout=checkout)

        def result(future, source, fallback):
            try:
                return future.result()
            except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
                errors[source] = [str(exc)]
                return fallback

        board = result(board_job, "board", {})
        try:
            rows = board_rows(board) if board else {}
        except (KeyError, TypeError, ValueError) as exc:
            rows = {}
            errors["board"] = [str(exc)]
        targets = [circuit_target(row) for unit, row in rows.items()
                   if row["offerable"] and (not family or unit.split("-")[1] == family)]
        witness_job = pool.submit(witness_index, checkout, targets, cache) if checkout else None
        prs, pr_errors, notes = result(prs_job, "open_prs", ({}, [], []))
        if pr_errors:
            errors["open_prs"] = pr_errors
        path_job = pool.submit(attach_matching_paths, prs, rows, family)
        path_errors = result(path_job, "matching_pr_paths", [])
        if path_errors:
            errors["matching_pr_paths"] = path_errors
        main, names = result(main_job, "main", (None, []))
        witnesses, proof_ref = result(witness_job, "witness_index", ({}, None)) if witness_job else ({}, None)
    ranked = assemble(rows, prs, names, witnesses, errors, family)
    return {"observed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "board": desk_url("board"), "board_updated_at": board.get("updated_at"),
            "main_commit": main, "open_prs_scanned": len(prs), "witness_source_commit": proof_ref,
            "witness_index_scope": INDEX_SCOPE if checkout else None, "offerable": len(ranked),
            "status_counts": dict(Counter(row["status"] for row in ranked)),
            "witness_table_matches": sum(bool(row["witnesses"]) for row in ranked),
            "candidates_with_viable_witness": sum(row["status"] == "candidate" and viable_witness(row) for row in ranked),
            "candidates": ranked[:limit] if limit else ranked, "errors": errors,
            "notes": notes, "limit": LIMITATION}


def print_screen(report):
    print(f"{report['observed_utc']} | {report['offerable']} offerable | "
          f"{report['open_prs_scanned']} open PRs scanned | main {report['main_commit'] or 'unknown'}")
    if report["witness_source_commit"]:
        print(f"Local witness index {report['witness_source_commit']} | "
              f"{report['candidates_with_viable_witness']} candidates with a compatible witness within the value cap")
    for note in report["notes"]:
        print(note)
    for source, errors in report["errors"].items():
        for error in errors:
            print(f"{source}: {error}")
    for row in report["candidates"]:
        flags = [row["status"]]
        if row["held"]:
            flags.append(f"held by {', '.join(holder.get('handle', '?') for holder in row['holders']) or row['held']}")
        if row["main_files"]:
            flags.append("on main")
        if row["open_prs"]:
            flags.append("PR " + ", ".join(f"#{pr['number']}" for pr in row["open_prs"]))
        for pair in row["pairs"]:
            states = {True: "offerable", False: "inactive", None: "status unknown"}
            state = pair["reason"] or states[pair["offerable"]]
            details = [state]
            if pair["held"]:
                handles = ", ".join(holder.get("handle", "?") for holder in pair["holders"])
                details.append(f"held by {handles or pair['held']}")
            if pair["main_files"]:
                details.append("on main")
            details.extend(f"PR #{pr['number']}" for pr in pair["open_prs"])
            flags.append(f"pair {pair['unit']} ({', '.join(details)})")
        if row["target"]:
            flags.append(row["target"]["model"])
        if row["value_max"] is not None:
            flags.append(f"value cap {row['value_max']}")
        if row["witnesses"]:
            source = row["witnesses"][0]
            flags.append(f"upper witness {source['gates']} gates in {source['path']} ({source['definition']})")
        print(f"{row['unit']} [{'; '.join(flags)}] {row['title']}")
    if report["witness_index_scope"]:
        print(report["witness_index_scope"])
    print(report["limit"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=LIMITATION)
    parser.add_argument("--proofs", type=Path, metavar="PATH",
                        default=Path(os.environ["PNP_PROOFS_DIR"]) if os.environ.get("PNP_PROOFS_DIR") else DEFAULT_PROOFS,
                        help="Proofs checkout for the tracked HEAD literal witness index. Defaults to PNP_PROOFS_DIR or .local/pequalnp-proofs.")
    parser.add_argument("--no-witness-index", action="store_true", help="Skip local circuit indexing.")
    parser.add_argument("--witness-cache", type=Path, default=DEFAULT_CACHE, metavar="PATH",
                        help="Reuse an index for the same Outside tree, stored by default under .local/.")
    parser.add_argument("--family", help="Restrict candidate display and witness lookup to one desk unit family.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum displayed candidates (default 20, 0 for all).")
    parser.add_argument("--json", action="store_true", help="Include structured source, candidate and match details.")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be nonnegative")
    report = screen(None if args.no_witness_index else args.proofs, args.family, args.limit, args.witness_cache)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_screen(report)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
