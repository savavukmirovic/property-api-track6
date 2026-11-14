"""Print the OpenAPI document as JSON. Does not open a database connection."""

import json
import sys

from pydantic import SecretStr

from app.main import create_app
from app.settings import Settings


def main() -> None:
    # Building the schema never connects. Settings still requires a password.
    settings = Settings(postgres_password=SecretStr("not-used"))
    json.dump(create_app(settings).openapi(), sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
