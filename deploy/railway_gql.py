"""Railway GraphQL helper: run ad-hoc queries with the account token.

Usage:
    set RAILWAY_API_TOKEN=...
    python railway_gql.py '<graphql query>'
"""

import json
import os
import sys
import urllib.request

ENDPOINT = "https://backboard.railway.com/graphql/v2"


def gql(query, variables=None):
    token = os.environ["RAILWAY_API_TOKEN"]
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "railway-cli/5.77.1",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        return {"http_error": exc.code, "body": detail}


if __name__ == "__main__":
    query = sys.argv[1]
    variables = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    out = gql(query, variables)
    print(json.dumps(out, indent=2, ensure_ascii=False)[:6000])
