"""What looks like a key or a token. Everybody can read the log of a run."""
import re

MASK = re.compile(r"eyJ[\w.-]+|(sa_app_\w+?_|slt_|whsec_|stk_|sst-)[\w-]{16,}|://[^:/ ]+:[^@ ]+@")


def mask(text):
    return MASK.sub("***", text)
