"""Start the installed app with settings from its data folder."""

import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import NamedTemporaryFile


def read_settings(path):
    if not path.exists():
        defaults = {
            "DOCAGENT_DOCUMENTS_TOKEN": secrets.token_urlsafe(24),
            "DOCAGENT_SOURCES_ADMIN_TOKEN": secrets.token_urlsafe(24),
            "DOCAGENT_EXPORT_TOKEN": secrets.token_urlsafe(24),
            "DOCAGENT_SOURCE_ROOTS": [],
            "DOCAGENT_DATE_ORDER": "MDY",
            "DOCAGENT_AI_URL": "",
            "DOCAGENT_AI_MODEL": "",
            "DOCAGENT_SOFFICE": "",
        }
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(defaults, output, indent=2)
            output.write("\n")
        try:
            temporary.rename(path)
        except FileExistsError:
            pass  # Another launch initialized the file first.
        finally:
            temporary.unlink(missing_ok=True)

    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict):
        raise ValueError("settings.json must contain a JSON object.")
    for name, value in settings.items():
        if name == "DOCAGENT_SOURCE_ROOTS" and isinstance(value, list):
            value = json.dumps(value)
        if not name.startswith("DOCAGENT_") or not isinstance(value, str):
            raise ValueError(f"Invalid setting {name}. Use a string or an array for DOCAGENT_SOURCE_ROOTS.")
        if value:
            os.environ.setdefault(name, value)


def main():
    sys.dont_write_bytecode = True
    sys.stdout.reconfigure(encoding="utf-8")
    app_dir = Path(__file__).resolve().parent
    install_location = app_dir.parent / "data-location.txt"
    data_dir = Path(os.environ.get("DOCAGENT_ROOT") or install_location.read_text("utf-8-sig").strip()).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["DOCAGENT_ROOT"] = str(data_dir)
    read_settings(data_dir / "settings.json")

    # Keep edited rules alongside the rest of the user data across upgrades.
    rules = data_dir / "reference-rules.json"
    if "DOCAGENT_REFERENCE_RULES" not in os.environ:
        os.environ["DOCAGENT_REFERENCE_RULES"] = str(rules)
        if not rules.exists():
            default_rules = (app_dir / "reference-rules.json").read_bytes()
            try:
                with rules.open("xb") as output:
                    output.write(default_rules)
            except FileExistsError:
                pass

    from docagent.web import main as serve

    print(f"Data folder: {data_dir}")
    serve()


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError) as error:
        print(f"Could not start doc-agent. {error}", file=sys.stderr)
        if sys.stdin.isatty():
            input("Press Enter to close.")
        sys.exit(1)
