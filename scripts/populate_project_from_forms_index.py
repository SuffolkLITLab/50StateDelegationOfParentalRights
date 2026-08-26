#!/usr/bin/env python3
"""Populate GitHub issues + Project V2 items from forms_index.xlsx."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests

API = "https://api.github.com"
GRAPHQL = f"{API}/graphql"


@dataclass
class Config:
    org: str
    repo: str
    project_number: int
    spreadsheet: Path
    token: str
    dry_run: bool


class GitHubClient:
    def __init__(self, token: str):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        )

    def rest(self, method: str, path: str, **kwargs) -> requests.Response:
        url = path if path.startswith("http") else f"{API}{path}"
        r = self.session.request(method, url, timeout=60, **kwargs)
        if r.status_code >= 400:
            raise RuntimeError(f"REST {method} {url} failed: {r.status_code} {r.text[:600]}")
        return r

    def graphql(self, query: str, variables: Optional[dict] = None) -> dict:
        payload = {"query": query, "variables": variables or {}}
        r = self.session.post(GRAPHQL, json=payload, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"GraphQL failed: {r.status_code} {r.text[:600]}")
        data = r.json()
        if data.get("errors"):
            raise RuntimeError(f"GraphQL errors: {json.dumps(data['errors'])}")
        return data["data"]


def read_token(explicit: Optional[str], token_file: Optional[Path]) -> str:
    if explicit:
        return explicit.strip()
    env = os.getenv("GITHUB_TOKEN")
    if env:
        return env.strip()
    if token_file and token_file.exists():
        return token_file.read_text().strip()
    raise SystemExit("No token provided. Use --token, GITHUB_TOKEN, or --token-file.")


def clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value).strip()


def yn_normalize(value: str) -> str:
    v = clean(value).upper()
    return "Y" if v == "Y" else "N"


def label_slug(prefix: str, text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", clean(text).lower()).strip("-")
    if not slug:
        return prefix
    candidate = f"{prefix}:{slug}"
    if len(candidate) <= 50:
        return candidate
    # GitHub labels max length is 50. Keep it deterministic and readable.
    import hashlib

    digest = hashlib.sha1(candidate.encode("utf-8")).hexdigest()[:6]
    budget = 50 - len(prefix) - len(digest) - 2  # ':' + '-' + hash
    trimmed = slug[: max(8, budget)].rstrip("-")
    return f"{prefix}:{trimmed}-{digest}"


def pick_color(name: str) -> str:
    # Stable colors based on name; GitHub needs 6-char hex without #.
    palette = [
        "0E8A16",
        "1D76DB",
        "5319E7",
        "D93F0B",
        "FBCA04",
        "0052CC",
        "B60205",
        "C2E0C6",
        "BFDADC",
        "F9D0C4",
    ]
    return palette[sum(ord(c) for c in name) % len(palette)]


def field_option_color(name: str) -> str:
    colors = ["BLUE", "GREEN", "YELLOW", "ORANGE", "RED", "PURPLE", "PINK", "GRAY"]
    return colors[sum(ord(c) for c in name) % len(colors)]


def build_issue_title(row: Dict[str, str]) -> str:
    return f"{row['State']}: {row['Form Name']}"


def build_issue_body(row: Dict[str, str]) -> str:
    lines = [
        f"## {row['State']} - {row['Form Name']}",
        "",
        "### Source Data",
        f"- Jurisdiction: {row['Jurisdiction'] or 'Unknown'}",
        f"- Form type: {row['Form Type'] or 'Unknown'}",
        f"- Court filing required: {yn_normalize(row['Court Filing Required (Y/N)'])}",
        f"- No state-specific form: {yn_normalize(row['No State-Specific Form (Y/N)'])}",
        f"- Source organization: {row['Source Org'] or 'Unknown'}",
        f"- Interview languages: {row['Interview Languages'] or 'Not specified'}",
        f"- PDF languages: {row['PDF Languages'] or 'Not specified'}",
        "",
        "### Links",
        f"- PDF URL: {row['PDF URL'] or 'Not available'}",
        f"- Help page URL: {row['Help Page URL'] or 'Not available'}",
        f"- Guided interview URL: {row['Guided Interview URL'] or 'Not available'}",
        f"- Portal / index URL: {row['Portal/Index URL'] or 'Not available'}",
    ]
    if row.get("Notes"):
        lines.extend(["", "### Notes", row["Notes"]])

    # Deterministic key for idempotent imports.
    key = "|".join([row.get("State", ""), row.get("Jurisdiction", ""), row.get("Form Name", "")])
    lines.extend(["", f"<!-- forms-index-key: {key} -->"])
    return "\n".join(lines)


def row_labels(row: Dict[str, str], form_type_label_map: Dict[str, str]) -> List[str]:
    labels: List[str] = []

    source_label = (
        "form-source:no-state-form-build-from-law"
        if yn_normalize(row["No State-Specific Form (Y/N)"]) == "Y"
        else "form-source:official-state-form"
    )
    labels.append(source_label)

    court_label = (
        "court-filing:required"
        if yn_normalize(row["Court Filing Required (Y/N)"]) == "Y"
        else "court-filing:not-required"
    )
    labels.append(court_label)

    juris = clean(row["Jurisdiction"]).lower() or "unknown"
    labels.append(label_slug("jurisdiction", juris))

    ft = clean(row["Form Type"])
    labels.append(form_type_label_map[ft])

    if clean(row["Guided Interview URL"]):
        labels.append("existing-automation")

    if not clean(row["PDF URL"]):
        labels.append("missing-pdf")

    return sorted(set(labels))


def get_existing_issues(gh: GitHubClient, org: str, repo: str) -> Dict[str, dict]:
    existing: Dict[str, dict] = {}
    page = 1
    while True:
        r = gh.rest(
            "GET",
            f"/repos/{org}/{repo}/issues",
            params={"state": "all", "per_page": 100, "page": page},
        )
        batch = r.json()
        if not batch:
            break
        for issue in batch:
            if "pull_request" in issue:
                continue
            existing[issue["title"]] = issue
        if len(batch) < 100:
            break
        page += 1
    return existing


def ensure_labels(gh: GitHubClient, org: str, repo: str, names: List[str], dry_run: bool) -> None:
    r = gh.rest("GET", f"/repos/{org}/{repo}/labels", params={"per_page": 100})
    existing = {x["name"] for x in r.json()}
    for name in sorted(set(names)):
        if name in existing:
            continue
        if dry_run:
            print(f"[dry-run] create label: {name}")
            continue
        gh.rest(
            "POST",
            f"/repos/{org}/{repo}/labels",
            json={"name": name, "color": pick_color(name), "description": "Generated from forms index import"},
        )
        print(f"created label: {name}")


def project_data(gh: GitHubClient, org: str, project_number: int) -> dict:
    q = """
    query($org:String!, $number:Int!) {
      organization(login:$org) {
        projectV2(number:$number) {
          id
          title
          fields(first:100) {
            nodes {
              __typename
              ... on ProjectV2FieldCommon { id name }
              ... on ProjectV2SingleSelectField {
                id
                name
                options { id name }
              }
            }
          }
        }
      }
    }
    """
    data = gh.graphql(q, {"org": org, "number": project_number})
    proj = data["organization"]["projectV2"]
    if not proj:
        raise RuntimeError(f"Project {org} #{project_number} not found")
    return proj


def ensure_single_select_field(
    gh: GitHubClient,
    project_id: str,
    fields: Dict[str, dict],
    field_name: str,
    options: List[str],
    dry_run: bool,
) -> dict:
    if field_name in fields:
        field = fields[field_name]
        if field.get("__typename") != "ProjectV2SingleSelectField":
            raise RuntimeError(f"Field {field_name} exists but is not single-select")
        return field

    mut = """
    mutation($input:CreateProjectV2FieldInput!) {
      createProjectV2Field(input:$input) {
        projectV2Field {
          __typename
          ... on ProjectV2SingleSelectField {
            id
            name
            options { id name }
          }
        }
      }
    }
    """

    single_select_options = [
        {"name": opt, "color": field_option_color(opt), "description": "Generated from forms index import"}
        for opt in options
    ]

    if dry_run:
        print(f"[dry-run] create field: {field_name} options={options}")
        return {
            "__typename": "ProjectV2SingleSelectField",
            "id": f"dry-{field_name}",
            "name": field_name,
            "options": [{"id": f"dry-{field_name}-{i}", "name": opt} for i, opt in enumerate(options)],
        }

    data = gh.graphql(
        mut,
        {
            "input": {
                "projectId": project_id,
                "name": field_name,
                "dataType": "SINGLE_SELECT",
                "singleSelectOptions": single_select_options,
            }
        },
    )
    field = data["createProjectV2Field"]["projectV2Field"]
    print(f"created project field: {field_name}")
    return field


def set_single_select(
    gh: GitHubClient,
    project_id: str,
    item_id: str,
    field_id: str,
    option_id: str,
    dry_run: bool,
) -> None:
    if dry_run:
        return
    mut = """
    mutation($input:UpdateProjectV2ItemFieldValueInput!) {
      updateProjectV2ItemFieldValue(input:$input) { projectV2Item { id } }
    }
    """
    gh.graphql(
        mut,
        {
            "input": {
                "projectId": project_id,
                "itemId": item_id,
                "fieldId": field_id,
                "value": {"singleSelectOptionId": option_id},
            }
        },
    )


def add_item_to_project(gh: GitHubClient, project_id: str, issue_node_id: str, dry_run: bool) -> str:
    if dry_run:
        return "dry-item-id"
    q = """
    mutation($input:AddProjectV2ItemByIdInput!) {
      addProjectV2ItemById(input:$input) { item { id } }
    }
    """
    data = gh.graphql(q, {"input": {"projectId": project_id, "contentId": issue_node_id}})
    return data["addProjectV2ItemById"]["item"]["id"]


def get_project_issue_item_map(gh: GitHubClient, project_id: str) -> Dict[str, str]:
    q = """
    query($projectId:ID!, $cursor:String) {
      node(id:$projectId) {
        ... on ProjectV2 {
          items(first:100, after:$cursor) {
            nodes {
              id
              content {
                __typename
                ... on Issue { id }
              }
            }
            pageInfo { hasNextPage endCursor }
          }
        }
      }
    }
    """
    mapping: Dict[str, str] = {}
    cursor = None
    while True:
        data = gh.graphql(q, {"projectId": project_id, "cursor": cursor})
        items = data["node"]["items"]
        for item in items["nodes"]:
            content = item.get("content") or {}
            if content.get("__typename") == "Issue" and content.get("id"):
                mapping[content["id"]] = item["id"]
        if not items["pageInfo"]["hasNextPage"]:
            return mapping
        cursor = items["pageInfo"]["endCursor"]


def create_issue(
    gh: GitHubClient,
    org: str,
    repo: str,
    title: str,
    body: str,
    labels: List[str],
    dry_run: bool,
) -> dict:
    if dry_run:
        return {
            "number": -1,
            "title": title,
            "state": "open",
            "node_id": "dry-issue-node",
            "html_url": "dry-run",
        }
    r = gh.rest(
        "POST",
        f"/repos/{org}/{repo}/issues",
        json={"title": title, "body": body, "labels": labels},
    )
    return r.json()


def update_issue(
    gh: GitHubClient,
    org: str,
    repo: str,
    issue_number: int,
    state: Optional[str],
    labels: Optional[List[str]],
    body: Optional[str],
    dry_run: bool,
) -> dict:
    if dry_run:
        return {}
    payload: Dict[str, Any] = {}
    if state is not None:
        payload["state"] = state
    if labels is not None:
        payload["labels"] = labels
    if body is not None:
        payload["body"] = body
    r = gh.rest("PATCH", f"/repos/{org}/{repo}/issues/{issue_number}", json=payload)
    return r.json()


def parse_rows(df: pd.DataFrame) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for _, r in df.iterrows():
        row = {c: clean(r.get(c)) for c in df.columns}
        if not row.get("State") or not row.get("Form Name"):
            continue
        rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", default="SuffolkLITLab")
    parser.add_argument("--repo", default="50StateDelegationOfParentalRights")
    parser.add_argument("--project-number", type=int, default=95)
    parser.add_argument("--spreadsheet", type=Path, default=Path("forms_index.xlsx"))
    parser.add_argument("--token", default=None)
    parser.add_argument("--token-file", type=Path, default=Path("github_token"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = read_token(args.token, args.token_file)
    cfg = Config(
        org=args.org,
        repo=args.repo,
        project_number=args.project_number,
        spreadsheet=args.spreadsheet,
        token=token,
        dry_run=args.dry_run,
    )

    if not cfg.spreadsheet.exists():
        raise SystemExit(f"Spreadsheet not found: {cfg.spreadsheet}")

    df = pd.read_excel(cfg.spreadsheet)
    rows = parse_rows(df)
    if not rows:
        raise SystemExit("No valid rows in spreadsheet")

    form_types = sorted({clean(r["Form Type"]) for r in rows if clean(r["Form Type"])})
    form_type_label_map = {ft: label_slug("form-type", ft) for ft in form_types}

    all_labels: List[str] = []
    for row in rows:
        all_labels.extend(row_labels(row, form_type_label_map))

    gh = GitHubClient(cfg.token)

    # Confirm access early.
    user = gh.rest("GET", "/user").json().get("login")
    print(f"Authenticated as: {user}")

    ensure_labels(gh, cfg.org, cfg.repo, all_labels, cfg.dry_run)

    project = project_data(gh, cfg.org, cfg.project_number)
    project_id = project["id"]

    field_map = {f["name"]: f for f in project["fields"]["nodes"] if f and f.get("name")}

    needed_fields = {
        "Jurisdiction Type": sorted({clean(r["Jurisdiction"]) or "Unknown" for r in rows}),
        "Form Source": ["Official state form", "No state-specific form (build from law)"],
        "Court Filing Required": ["Yes", "No"],
        "Form Type": form_types,
        "Existing Guided Interview": ["Yes", "No"],
    }

    created_or_existing_fields: Dict[str, dict] = {}
    for name, options in needed_fields.items():
        field = ensure_single_select_field(gh, project_id, field_map, name, options, cfg.dry_run)
        created_or_existing_fields[name] = field
        field_map[name] = field

    # Refresh field metadata if any were created.
    if not cfg.dry_run:
        project = project_data(gh, cfg.org, cfg.project_number)
        field_map = {f["name"]: f for f in project["fields"]["nodes"] if f and f.get("name")}

    status_field = field_map.get("Status")
    if not status_field or status_field.get("__typename") != "ProjectV2SingleSelectField":
        raise RuntimeError("Project Status field not found or invalid")
    status_opts = {o["name"]: o["id"] for o in status_field["options"]}

    lookup = {}
    for fname in needed_fields:
        f = field_map[fname]
        opts = {o["name"]: o["id"] for o in f["options"]}
        lookup[fname] = {"id": f["id"], "opts": opts}

    existing = get_existing_issues(gh, cfg.org, cfg.repo)
    project_issue_item = {} if cfg.dry_run else get_project_issue_item_map(gh, project_id)

    stats = {
        "rows": len(rows),
        "created_issues": 0,
        "reused_issues": 0,
        "closed_for_existing_automation": 0,
        "project_items_added": 0,
        "project_items_reused": 0,
    }

    for idx, row in enumerate(rows, start=1):
        title = build_issue_title(row)
        body = build_issue_body(row)
        labels = row_labels(row, form_type_label_map)
        has_existing = bool(clean(row["Guided Interview URL"]))

        issue = existing.get(title)
        if issue:
            stats["reused_issues"] += 1
            issue_number = issue["number"]
            issue_node_id = issue["node_id"]
            if not cfg.dry_run:
                update_issue(
                    gh,
                    cfg.org,
                    cfg.repo,
                    issue_number,
                    state=("closed" if has_existing else issue["state"]),
                    labels=labels,
                    body=body,
                    dry_run=False,
                )
                issue = gh.rest("GET", f"/repos/{cfg.org}/{cfg.repo}/issues/{issue_number}").json()
        else:
            issue = create_issue(gh, cfg.org, cfg.repo, title, body, labels, cfg.dry_run)
            stats["created_issues"] += 1
            issue_number = issue["number"]
            issue_node_id = issue["node_id"]
            if has_existing and not cfg.dry_run:
                update_issue(gh, cfg.org, cfg.repo, issue_number, state="closed", labels=None, body=None, dry_run=False)

        if has_existing:
            stats["closed_for_existing_automation"] += 1

        item_id = None
        if cfg.dry_run:
            item_id = "dry-item-id"
            stats["project_items_added"] += 1
        else:
            item_id = project_issue_item.get(issue_node_id)
            if item_id:
                stats["project_items_reused"] += 1
            else:
                item_id = add_item_to_project(gh, project_id, issue_node_id, dry_run=False)
                stats["project_items_added"] += 1
                project_issue_item[issue_node_id] = item_id

        # Set Status.
        status_name = "Existing automation" if has_existing else "Backlog"
        set_single_select(
            gh,
            project_id,
            item_id,
            status_field["id"],
            status_opts[status_name],
            cfg.dry_run,
        )

        # Set custom metadata fields.
        jurisdiction = clean(row["Jurisdiction"]) or "Unknown"
        form_source = (
            "No state-specific form (build from law)"
            if yn_normalize(row["No State-Specific Form (Y/N)"]) == "Y"
            else "Official state form"
        )
        filing = "Yes" if yn_normalize(row["Court Filing Required (Y/N)"]) == "Y" else "No"
        form_type = clean(row["Form Type"])
        existing_gi = "Yes" if has_existing else "No"

        field_values = {
            "Jurisdiction Type": jurisdiction,
            "Form Source": form_source,
            "Court Filing Required": filing,
            "Form Type": form_type,
            "Existing Guided Interview": existing_gi,
        }
        for fname, opt_name in field_values.items():
            fmeta = lookup[fname]
            opt_id = fmeta["opts"].get(opt_name)
            if not opt_id:
                raise RuntimeError(f"Missing option {opt_name!r} in field {fname!r}")
            set_single_select(gh, project_id, item_id, fmeta["id"], opt_id, cfg.dry_run)

        if idx % 10 == 0 or idx == len(rows):
            print(f"processed {idx}/{len(rows)}")

        # Gentle pacing to reduce secondary abuse detection risk.
        if not cfg.dry_run:
            time.sleep(0.12)

    print("\nSummary")
    for k, v in stats.items():
        print(f"- {k}: {v}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
