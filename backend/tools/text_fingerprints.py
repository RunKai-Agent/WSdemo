"""Deterministic Winnowing: candidates only, never evidence without verification.

Threshold t=k+w-1. Positions use Unicode code points, not UTF-8 bytes.
The rolling hash uses arithmetic modulo 2**64; collisions are verified by text.
"""
from collections import deque

VERSION = 'winnowing-unicode-v1'
K = 10
WINDOW = 21
MIN_MATCH = K + WINDOW - 1


def fingerprints(text, k=K, window=WINDOW):
    if k < 1 or window < 1:
        raise ValueError('k and window must be positive')
    if len(text) < k + window - 1:
        return []
    mask = (1 << 64) - 1
    base = 1000003
    power = pow(base, k - 1, 1 << 64)
    value = 0
    queue = deque()
    result = []
    previous = -1
    for i, char in enumerate(text):
        if i >= k:
            value = (value - (ord(text[i-k]) + 1) * power) & mask
        value = (value * base + ord(char) + 1) & mask
        if i < k - 1:
            continue
        position = i - k + 1
        while queue and queue[-1][0] >= value:
            queue.pop()
        queue.append((value, position))
        while queue and queue[0][1] <= position - window:
            queue.popleft()
        if position >= window - 1 and queue[0][1] != previous:
            result.append(queue[0])
            previous = queue[0][1]
    return result


def inverted_index(documents):
    """Map fingerprints to document keys, without expanding occurrence pairs."""
    index = {}
    for key, text in documents.items():
        for value in {value for value, _ in fingerprints(text)}:
            index.setdefault(value, set()).add(key)
    return index


def candidate_keys(text, index):
    result = set()
    for value in {value for value, _ in fingerprints(text)}:
        result.update(index.get(value, ()))
    return result
