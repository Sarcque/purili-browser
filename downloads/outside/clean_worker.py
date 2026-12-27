"""Runs mat2 inside the sandbox that hidden_details.py builds. Never run it directly."""
import json
import os
import re
import resource
import sys

sys.path.insert(0, "/purili/vendor")
GB = 1024 ** 3
resource.setrlimit(resource.RLIMIT_AS, (4 * GB, 4 * GB))
resource.setrlimit(resource.RLIMIT_CPU, (150, 150))
resource.setrlimit(resource.RLIMIT_FSIZE, (4 * GB, 4 * GB))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

from libmat2 import parser_factory  # noqa: E402


KINDS = (
    ("location", r"gps|geotag|location|latitude|longitude|^(sub-?)?city|^country|^state$"),
    ("software", r"software|creatortool|producer|application$|generator|encoder|^tsse$|^tenc$"),
    ("people", r"author|creator|artist|owner|lastmodifiedby|by-?line|copyright|company|"
               r"manager|comment|username|^tpe\d$|^tcom$|^text$"),
    ("device", r"^(camera)?make$|model|serial|lens|camera"),
    ("dates", r"date|created|creat(e|ion)time|modified|modify|timestamp|^tdrc$"),
)
# Colour descriptions that come with software, not with the person.
COLOUR_PROFILE = re.compile(r"^(Profile|Device(Manufacturer|Model|Attributes)|Color|ConnectionSpace|Uniq)")


def flatten(meta):
    for key, value in meta.items():
        if isinstance(value, dict):
            yield from flatten(value)
        elif value not in (None, "", 0, -1) and not str(value).startswith("0000:00:00"):
            yield str(key), value


def kinds(meta):
    found, other = set(), 0
    for key, _ in flatten(meta):
        if COLOUR_PROFILE.match(key):
            other += 1
            continue
        for kind, words in KINDS:
            if re.search(words, key.lower()):
                found.add(kind)
                break
        else:
            other += 1
    return sorted(found), other


def look(path):
    parser, mime = parser_factory.get_parser(path)
    if parser is None:
        return None, {"state": "unsupported", "type": mime}
    found, other = kinds(parser.get_meta())
    return parser, {"state": "read", "type": mime, "kinds": found, "other": other}


def main():
    job, name = sys.argv[1], sys.argv[2]
    source = os.path.join("/in", name)
    try:
        parser, result = look(source)
        if parser is not None and job == "clean":
            parser.output_filename = os.path.join("/out", name)
            # mat2 refuses to re-encode iPhone photos, but can strip their details.
            parser.lightweight_cleaning = result["type"] == "image/heic"
            if not parser.remove_all() or not os.path.getsize(parser.output_filename):
                result = {"state": "failed"}
            else:
                _, after = look(parser.output_filename)
                result = {"state": "cleaned", "left": after.get("kinds", ["unknown"]),
                          "left_other": after.get("other", 0)}
    except Exception as problem:  # any parser failure means "not cleaned"
        print(repr(problem), file=sys.stderr)
        result = {"state": "failed"}
    print("\nPURILI " + json.dumps(result))


main()
