"""Stands in for the identity provider: python -m credit_requests.devtoken ana analyst"""

import argparse
import os

from credit_requests.auth import issue_token
from credit_requests.workflow import Actor, Role

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print a token signed with JWT_SECRET.")
    parser.add_argument("name")
    parser.add_argument("role", choices=list(Role))
    args = parser.parse_args()
    print(issue_token(Actor(args.name, Role(args.role)), os.environ["JWT_SECRET"]))
