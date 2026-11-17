"""Business prose only; source identifiers remain in explicit link bindings."""
import re
from backend.tools.redaction import redact_identifiers
_REFERENCE=re.compile(r"(?<![0-9A-Za-z])(?:(?:material-task|material|screen|annotation|business|metadata|s8platform):[0-9a-zA-Z:_-]+|[a-f0-9]{24,64})(?![0-9A-Za-z])")
def prose(value):
 text=_REFERENCE.sub('',str(value or ''))
 text=re.sub(r'[（(][、，,;；\s]*[）)]','',text)
 text=re.sub(r'[、，,]\s*[、，,]', '，',text)
 return redact_identifiers(text)
