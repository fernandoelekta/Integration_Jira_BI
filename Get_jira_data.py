import os
from dotenv import load_dotenv
from jira import JIRA
import pandas as pd
from datetime import datetime
from collections import defaultdict
import re

# 1. Load environment variables from the .env file
load_dotenv(override=True)

# 2. Retrieve credentials from the environment
JIRA_SERVER = os.getenv("JIRA_SERVER")
JIRA_EMAIL = os.getenv("JIRA_EMAIL")
JIRA_TOKEN = os.getenv("JIRA_API_TOKEN")  # Make sure this matches the key name in your .env file

# 3. Initialize the Jira connection
jira = JIRA(server=JIRA_SERVER, basic_auth=(JIRA_EMAIL, JIRA_TOKEN))

# 4. Test the connection
current_user = jira.myself()
print("Successfully connected as:", current_user["displayName"])

TARGET_ASSIGNEES = ["Fernando Alves de Paula", "Renan Bartalo", "Douglas Brock", "James Bull", "Gary Copper", "Qiang Fu", "Malcolm Gheewalla", "Thomas Grossnickle", "Tyler Hein", "Chris Perry", "David Waghorn"]  # List of display names to filter

# Helper function to format seconds into "Xh Ym" or "Ym"
def format_duration(seconds):
    if not seconds or seconds <= 0:
        return "0m"
    total_minutes = int(seconds // 60)
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours > 0 and minutes > 0:
        return f"{hours}h {minutes}m"
    elif hours > 0:
        return f"{hours}h"
    else:
        return f"{minutes}m"

# Helper to parse Jira ISO timestamps (e.g., "2026-10-05T14:30:00.000-0300")
def parse_jira_date(date_str):
    if not date_str or date_str == "<null>":
        return None
    # Normalize timezone format (-0300 -> -03:00) 
    clean_str = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', date_str.replace("Z", "+00:00"))
    return datetime.fromisoformat(clean_str)

# Helper to extract Sprint name, startDate, and endDate
def parse_sprint_info(raw_sprint):
    if hasattr(raw_sprint, "name"):
        return {
            "name": raw_sprint.name,
            "start": parse_jira_date(getattr(raw_sprint, "startDate", None)),
            "end": parse_jira_date(getattr(raw_sprint, "endDate", None)),
        }
    elif isinstance(raw_sprint, str):
        name_m = re.search(r"name=([^,\]]+)", raw_sprint)
        start_m = re.search(r"startDate=([^,\]]+)", raw_sprint)
        end_m = re.search(r"endDate=([^,\]]+)", raw_sprint)
        return {
            "name": name_m.group(1) if name_m else str(raw_sprint),
            "start": parse_jira_date(start_m.group(1)) if start_m else None,
            "end": parse_jira_date(end_m.group(1)) if end_m else None,
        }
    return {"name": str(raw_sprint), "start": None, "end": None}

# 5. Identify the custom field ID for "Sprint" dynamically
all_fields = jira.fields()
sprint_field_id = next(
    (f["id"] for f in all_fields if f["name"].lower() == "sprint"),
    "customfield_10020"
)

# 6. Build JQL query
jql_query = (
    '(project = "Non-Release Work" OR project = "MOSAIQ" OR project = "Monaco" '
    'OR project = "Hardware Infrastructure" OR project = "Helsinki OIS Services" '
    'OR project = "Autoplanning" OR project = "ICIJ" OR project = "SVJ" '
    'OR project = "OAJ" OR project = "PQJ" OR project = "E2EQA") '
    'AND "Functional Area[Select List (multiple choices)]" = "Service Engineering Software" '
    'AND worklogDate >= "2026-10-01"'
)

# 7. Fetch issues 
issues = jira.search_issues(
    jql_query,
    maxResults=False,
    fields=f"project,parent,summary,assignee,worklog,{sprint_field_id}"
)

data_rows = []
min_report_date = parse_jira_date("2026-10-01T00:00:00.000+0000")

# 8. Process the returned issues
for issue in issues:
    raw_sprints = getattr(issue.fields, sprint_field_id, None) or []
    sprints = [parse_sprint_info(s) for s in raw_sprints]
    sprints.sort(key=lambda x: x["start"] or datetime.max.replace(tzinfo=min_report_date.tzinfo))

    worklog_field = getattr(issue.fields, "worklog", None)
    if worklog_field and worklog_field.total > len(worklog_field.worklogs):
        worklogs = jira.worklogs(issue.key)
    elif worklog_field:
        worklogs = worklog_field.worklogs
    else:
        worklogs = []
    hours_by_sprint_and_user = defaultdict(int)

    for wl in worklogs:
        wl_date = parse_jira_date(wl.started)
        
        if not wl_date or wl_date < min_report_date:
            continue

        author_name = wl.author.displayName if getattr(wl, "author", None) else "Unassigned"
        if author_name not in TARGET_ASSIGNEES:
            continue

        matched_sprint = "Outside Sprint / Backlog"
        for sp in sprints:
            if sp["start"] and sp["end"]:
                if sp["start"] <= wl_date <= sp["end"]:
                    matched_sprint = sp["name"]
                    break
            elif sp["start"] and not sp["end"]:

                if sp["start"] <= wl_date:
                    matched_sprint = sp["name"]
                    break

        hours_by_sprint_and_user[(matched_sprint, author_name)] += getattr(wl, "timeSpentSeconds", 0) or 0

    space = issue.fields.project.name if getattr(issue.fields, "project", None) else ""
    parent_field = getattr(issue.fields, "parent", None)
    parent = f"{parent_field.key} - {parent_field.fields.summary}" if parent_field else "No Parent"
    story = f"{issue.key} - {issue.fields.summary}"

    # Gera uma linha no relatório para cada sprint onde houve apontamento
    for (sprint_name, user_name), total_sec in hours_by_sprint_and_user.items():
        if total_sec > 0:
            data_rows.append({
                "Space": space,
                "Sprint": sprint_name,
                "Parent": parent,
                "Story": story,
                "Assignee": user_name,
                "Hours": format_duration(total_sec)
            })

# 9. Convert collected data into a Pandas DataFrame
df = pd.DataFrame(data_rows)
df.to_excel("jira_issues.xlsx", index=False)
