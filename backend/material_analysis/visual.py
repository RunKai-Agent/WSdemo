"""Perceptual candidate retrieval plus geometric verification, never authenticity claims."""
import hashlib,io
import cv2,numpy as np
from PIL import Image
from functools import lru_cache
from backend.material_analysis.index import regions_dir
cv2.setNumThreads(1)

@lru_cache(maxsize=64)
def _features(root,sha):
 from pathlib import Path
 p=Path(root)/sha
 if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:raise ValueError('invalid_evidence_reference')
 image=np.asarray(Image.open(p).convert('L'));small=cv2.resize(image,(32,32)).astype(np.float32);values=cv2.dct(small)[:8,:8].flatten();hash_=values>np.median(values[1:]);hist=cv2.calcHist([image],[0],None,[32],[0,256]);cv2.normalize(hist,hist)
 points,descriptors=cv2.SIFT_create(nfeatures=1000).detectAndCompute(image,None)
 return {'hash':hash_,'hist':hist,'points':np.float32([p.pt for p in points]),'descriptors':descriptors,'shape':image.shape,'std':float(image.std()),'normalized':cv2.GaussianBlur(cv2.resize(image,(256,256)).astype(np.float32),(0,0),1.2)}

def features(sha):
 p=regions_dir()/sha
 if p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:raise ValueError('invalid_evidence_reference')
 return _features(str(regions_dir().resolve()),sha)

def compare(a,b,force=False):
 aa=features(a);bb=features(b)
 if aa['std']<8 or bb['std']<8:return {'matched':False,'reason':'区域纹理不足，不能据此判断复用'}
 if a==b:return {'matched':True,'exact':True,'inliers':len(aa['points']),'coverage':1.0,'record':'双方区域图像内容哈希完全一致；仅表示图像复用事实。'}
 distance=int(np.count_nonzero(aa['hash']!=bb['hash']));hist=float(cv2.compareHist(aa['hist'],bb['hist'],cv2.HISTCMP_CORREL))
 # A scale-only raster can lose repeated corner descriptors after resampling.
 # Verify dense aligned pixels as a separate test; perceptual hash alone never proves reuse.
 aspect_a=aa['shape'][1]/aa['shape'][0];aspect_b=bb['shape'][1]/bb['shape'][0]
 correlation=float(cv2.matchTemplate(aa['normalized'],bb['normalized'],cv2.TM_CCOEFF_NORMED)[0,0])
 if abs(aspect_a/aspect_b-1)<.03 and distance<=8 and correlation>=.97:
  return {'matched':True,'exact':False,'scaled_pixels':True,'correlation':round(correlation,4),'record':'双方区域经尺寸归一和像素对齐复算，图像内容高度对应；仅支持图像复用候选，需核查共同来源。'}
 if not force and distance>26 and hist<.85:return {'matched':False,'reason':'未形成视觉候选'}
 da,db=aa['descriptors'],bb['descriptors']
 if da is None or db is None or len(da)<10 or len(db)<10:return {'matched':False,'reason':'有效特征不足，不能据此判断复用'}
 pairs=cv2.BFMatcher().knnMatch(da,db,k=2);good=[x for row in pairs if len(row)==2 for x,y in [row] if x.distance<.7*y.distance]
 if len(good)<10:return {'matched':False,'reason':'对应特征不足'}
 left=np.float32([aa['points'][p.queryIdx] for p in good]);right=np.float32([bb['points'][p.trainIdx] for p in good]);matrix,mask=cv2.findHomography(left,right,cv2.RANSAC,4)
 if mask is None or matrix is None:return {'matched':False,'reason':'几何校验未通过'}
 inliers=int(mask.sum());coverage=inliers/max(1,len(good));h,w=aa['shape'];area=float(cv2.contourArea(cv2.convexHull(left[mask.ravel().astype(bool)])))/(h*w)
 matched=inliers>=10 and coverage>=.65 and area>=.02
 return {'matched':matched,'exact':False,'inliers':inliers,'coverage':round(coverage,3),'area':round(area,3),'record':f'双方图像区域通过局部特征与几何对应检验，有效对应点{inliers}个。只支持局部图像对应事实，不证明共同编制、印章真伪或签字身份。'}
