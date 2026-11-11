"""Bounded, deterministic loading of domain skill instructions."""
import hashlib
from pathlib import Path
from backend.config import ROOT

SKILLS={'document-origin','pricing-pattern','entity-links','counterevidence-review','participation-review'}
def load_skill(name):
 if name not in SKILLS:raise ValueError('未知技能')
 path=ROOT/'skills'/name/'SKILL.md'
 text=path.read_text(encoding='utf-8')
 if len(text)>10000:raise ValueError('技能内容超过限制')
 return {'name':name,'version':hashlib.sha256(text.encode()).hexdigest()[:12],'content':text}
