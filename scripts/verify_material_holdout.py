"""Fixed thresholds, novel synthetic variants; never an estimate of real-case accuracy."""
import json,sys,os
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[1]/'tests')]
from test_material_intelligence import IntelligenceTests
from backend.material_analysis import semantic,visual,store
from PIL import Image,ImageDraw
import numpy as np
OUT=Path('artifacts/material-intelligence');OUT.mkdir(exist_ok=True)
SEED=int(os.getenv('MATERIAL_HOLDOUT_SEED','995'));PREFIX='holdout' if SEED==995 else 'holdout-'+str(SEED)
TEXT=[
 ('改写-施工运输','场内土方运输全程覆盖，车辆驶离工地前必须冲洗车轮。','工地运土车辆应加盖遮挡，出场时清洗轮胎。',True),
 ('改写-验收顺序','焊接结束后先进行外观检查，再采用超声波检测内部缺陷。','完成焊缝作业，首先查看表面质量，随后用超声检测排查内部问题。',True),
 ('无关-养护与保险','混凝土浇筑后覆盖保湿，定时洒水养护。','保险合同约定第三方责任赔付限额，每年续费。',False),
 ('无关-测量与材料价格','使用全站仪测定控制点坐标，复核测量闭合差。','沥青采购价格采用当月信息价，税率按合同执行。',False),
]
# Freeze before running; no threshold tuning in this script.
(OUT/(PREFIX+'-inputs.json')).write_text(json.dumps({'threshold':.64,'text':TEXT,'image_seed':SEED,'note':'四条文字与新纹理图件变体；未用于调阈值，仅代表这些合成样本'},ensure_ascii=False,indent=2))
x=IntelligenceTests('test_real_semantics_paraphrase_reorder_and_unrelated_negative');x.setUp()
try:
 rows=[]
 for name,a,b,expected in TEXT:
  v=semantic.embeddings([a,b]);score=float(v[0]@v[1]);rows.append({'case':name,'expected_candidate':expected,'candidate':score>=.64,'score':round(score,4)})
 f=x.add('保留图件甲.txt','保留图件甲说明','bid','甲');g=x.add('保留图件乙.txt','保留图件乙说明','bid','乙');im=Image.new('RGB',(420,300),'white');d=ImageDraw.Draw(im)
 for a,b,c in np.random.default_rng(SEED).integers([5,5,4],[410,290,18],size=(95,3)):d.rectangle((int(a-c),int(b-c),int(a+c),int(b+c)),outline=(int(a)%150,50,int(b)%150),width=2)
 first=x.register_region(f,im);sha=store.read_source(x.cid,first)['payload']['image_hash'];images=[]
 for name,image,expected in [('旋转裁剪',im.crop((40,15,400,280)).rotate(9,expand=True,fillcolor='white'),True),('缩放',im.resize((300,210)),True),('空白',Image.new('RGB',(420,300),'white'),False)]:
  r=x.register_region(g,image);result=visual.compare(sha,store.read_source(x.cid,r)['payload']['image_hash']);images.append({'case':name,'expected_candidate':expected,'candidate':result['matched']})
 result={'text':rows,'images':images,'text_false_positive':sum(r['candidate'] and not r['expected_candidate'] for r in rows),'text_missed':sum(not r['candidate'] and r['expected_candidate'] for r in rows),'image_false_positive':sum(r['candidate'] and not r['expected_candidate'] for r in images),'image_missed':sum(not r['candidate'] and r['expected_candidate'] for r in images)}
 (OUT/(PREFIX+'-results.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
finally:x.tearDown()
