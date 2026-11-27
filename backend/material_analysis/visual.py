"""Perceptual candidate retrieval plus geometric verification, never authenticity claims."""
import hashlib
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from backend.material_analysis.index import regions_dir

cv2.setNumThreads(1)


def verify_region(sha: str, root: Path | None = None) -> bool:
    """Verify on-disk region file integrity once (used on publish, never inside N^2 loops)."""
    base = root or regions_dir()
    p = base / sha
    if p.is_symlink() or not p.is_file():
        return False
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest() == sha
    except OSError:
        return False


def _phash64(gray: np.ndarray) -> np.ndarray:
    small = cv2.resize(gray, (32, 32)).astype(np.float32)
    values = cv2.dct(small)[:8, :8].flatten()
    return values > np.median(values[1:])


def _is_plain_text_scan(rgb: np.ndarray, gray: np.ndarray) -> bool:
    """Conservative heuristic: skip only large B&W text-only scan pages (keep stamps, photos, diagrams)."""
    h, w = gray.shape
    # Keep small/medium crops (stamps, signatures, icons, logos, photos) unconditionally.
    if min(h, w) < 480:
        return False
    # Any noticeable color (red/blue stamp, colored logo, photo) -> NOT plain B&W text.
    if rgb.ndim == 3 and rgb.shape[2] >= 3:
        chroma = np.max(rgb, axis=2).astype(np.int16) - np.min(rgb, axis=2).astype(np.int16)
        if float(np.mean(chroma > 35)) > 0.005:
            return False
    white_ratio = float(np.mean(gray > 220))
    dark_ratio = float(np.mean(gray < 140))
    # Pure B&W text pages are mostly white background (>75%) with sparse dark ink (<18%).
    if white_ratio > 0.75 and 0.01 < dark_ratio < 0.18:
        # Check horizontal projection variance: text lines create alternating ink/blank rows.
        row_ink = np.mean(gray < 160, axis=1)
        blank_rows = float(np.mean(row_ink < 0.01))
        if blank_rows > 0.30:
            return True
    return False


def light_features(sha: str, *, verify_hash: bool = False) -> dict:
    """Lightweight O(1)-disk-read visual signature (4-angle pHash, histogram, std, plain-text flag)."""
    p = regions_dir() / sha
    if p.is_symlink() or not p.is_file():
        raise ValueError('invalid_evidence_reference')
    if verify_hash and hashlib.sha256(p.read_bytes()).hexdigest() != sha:
        raise ValueError('invalid_evidence_reference')
    with Image.open(p) as im:
        rgb = np.asarray(im.convert('RGB'))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    hashes = np.stack([
        _phash64(gray),
        _phash64(np.rot90(gray, 1)),
        _phash64(np.rot90(gray, 2)),
        _phash64(np.rot90(gray, 3)),
    ], axis=0)
    hist = cv2.calcHist([gray], [0], None, [32], [0, 256])
    cv2.normalize(hist, hist)
    hflat = hist.flatten().astype(np.float32)
    hzero = hflat - float(hflat.mean())
    hnorm = float(np.linalg.norm(hzero))
    hist_z = (hzero / hnorm) if hnorm > 1e-8 else np.zeros_like(hzero)
    return {
        'hash': hashes[0],
        'hashes': hashes,
        'pm1': np.where(hashes, 1.0, -1.0).astype(np.float32),
        'hist': hist,
        'hist_z': hist_z,
        'shape': gray.shape,
        'std': float(gray.std()),
        'is_plain_text': _is_plain_text_scan(rgb, gray),
    }


@lru_cache(maxsize=256)
def _sift_features(root: str, sha: str) -> dict:
    p = Path(root) / sha
    if p.is_symlink() or not p.is_file():
        raise ValueError('invalid_evidence_reference')
    with Image.open(p) as im:
        image = np.asarray(im.convert('L'))
    points, descriptors = cv2.SIFT_create(nfeatures=1000).detectAndCompute(image, None)
    return {
        'points': np.float32([pt.pt for pt in points]) if points else np.zeros((0, 2), dtype=np.float32),
        'descriptors': descriptors,
        'normalized': cv2.GaussianBlur(cv2.resize(image, (256, 256)).astype(np.float32), (0, 0), 1.2),
    }


def clear_cache() -> None:
    _sift_features.cache_clear()


def features(sha: str) -> dict:
    """Backwards-compatible full feature loader with integrity verification."""
    if not verify_region(sha):
        raise ValueError('invalid_evidence_reference')
    lf = light_features(sha, verify_hash=False)
    sf = _sift_features(str(regions_dir().resolve()), sha)
    return {**lf, **sf}


def compare_pair(a: str, b: str, aa: dict, bb: dict, *, force: bool = False) -> dict:
    """Compare two regions using precomputed light_features; load SIFT lazily only for candidates."""
    if aa['std'] < 8 or bb['std'] < 8:
        return {'matched': False, 'reason': '区域纹理不足，不能据此判断复用'}
    if a == b:
        sf = _sift_features(str(regions_dir().resolve()), a)
        return {'matched': True, 'exact': True, 'inliers': len(sf['points']), 'coverage': 1.0, 'record': '双方区域图像内容哈希完全一致；仅表示图像复用事实。'}
    # Minimum pHash Hamming distance across 4 orthogonal rotations.
    distance = int(min(np.count_nonzero(aa['hash'] != bb['hashes'][r]) for r in range(4)))
    hist = float(cv2.compareHist(aa['hist'], bb['hist'], cv2.HISTCMP_CORREL))
    if not force and distance > 26 and hist < 0.85:
        return {'matched': False, 'reason': '未形成视觉候选'}
    root = str(regions_dir().resolve())
    sa = _sift_features(root, a)
    sb = _sift_features(root, b)
    aspect_a = aa['shape'][1] / max(1, aa['shape'][0])
    aspect_b = bb['shape'][1] / max(1, bb['shape'][0])
    if abs(aspect_a / max(1e-6, aspect_b) - 1) < 0.03 and distance <= 8:
        correlation = float(cv2.matchTemplate(sa['normalized'], sb['normalized'], cv2.TM_CCOEFF_NORMED)[0, 0])
        if correlation >= 0.97:
            return {'matched': True, 'exact': False, 'scaled_pixels': True, 'correlation': round(correlation, 4), 'record': '双方区域经尺寸归一和像素对齐复算，图像内容高度对应；仅支持图像复用候选，需核查共同来源。'}
    da, db = sa['descriptors'], sb['descriptors']
    if da is None or db is None or len(da) < 10 or len(db) < 10:
        return {'matched': False, 'reason': '有效特征不足，不能据此判断复用'}
    pairs = cv2.BFMatcher().knnMatch(da, db, k=2)
    good = [x for row in pairs if len(row) == 2 for x, y in [row] if x.distance < 0.7 * y.distance]
    if len(good) < 10:
        return {'matched': False, 'reason': '对应特征不足'}
    left = np.float32([sa['points'][p.queryIdx] for p in good])
    right = np.float32([sb['points'][p.trainIdx] for p in good])
    matrix, mask = cv2.findHomography(left, right, cv2.RANSAC, 4)
    if mask is None or matrix is None:
        return {'matched': False, 'reason': '几何校验未通过'}
    inliers = int(mask.sum())
    if inliers < 10:
        return {'matched': False, 'reason': '几何校验有效内点不足'}
    coverage = inliers / max(1, len(good))
    h, w = aa['shape']
    inlier_pts = left[mask.ravel().astype(bool)]
    hull = cv2.convexHull(inlier_pts) if len(inlier_pts) >= 3 else None
    area = (float(cv2.contourArea(hull)) / max(1, h * w)) if hull is not None and len(hull) >= 3 else 0.0
    matched = inliers >= 10 and coverage >= 0.65 and area >= 0.02
    return {
        'matched': matched,
        'exact': False,
        'inliers': inliers,
        'coverage': round(coverage, 3),
        'area': round(area, 3),
        'record': f'双方图像区域通过局部特征与几何对应检验，有效对应点{inliers}个。只支持局部图像对应事实，不证明共同编制、印章真伪或签字身份。',
    }


def compare(a: str, b: str, force: bool = False) -> dict:
    """Backwards-compatible single-pair compare API."""
    if not verify_region(a) or not verify_region(b):
        raise ValueError('invalid_evidence_reference')
    aa = light_features(a, verify_hash=False)
    bb = light_features(b, verify_hash=False)
    return compare_pair(a, b, aa, bb, force=force)
