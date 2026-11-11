"""Mask identity numbers in reports and model-facing excerpts; originals remain untouched."""
import re

def redact_identifiers(value):
 text=str(value)
 text=re.sub(r'(?<![0-9A-Za-z])([0-9]{6})[0-9]{8}([0-9]{3}[0-9Xx])(?![0-9A-Za-z])',r'\1********\2',text)
 text=re.sub(r'((?:身份证|证件|身份证件|执业证|注册证|证书)(?:号|号码|编号)?\s*[:：]\s*)([0-9A-Za-z][0-9A-Za-z\-]{5,})',lambda m:m.group(1)+'[已脱敏]',text)
 return text
