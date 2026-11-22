"""Offline ONNX BGE CLS embeddings; no torch, hidden downloads or network calls."""
import hashlib,json,os,re,threading,unicodedata
from pathlib import Path
import numpy as np
from backend.db import db
MANIFEST=json.loads((Path(__file__).with_name('model-manifest.json')).read_text())
MODEL_KEY=MANIFEST['files']['onnx/model_quantized.onnx']['sha256']+':bert-cls-v1'
_lock=threading.RLock();_sessions={}
def directory():
 from backend.db import database
 return Path(os.getenv('BIAOZHENG_ANALYSIS_MODEL_DIR',str(Path(database.DATA_DIR)/'analysis-models')))
def ready():
 root=directory()
 for name,item in MANIFEST['files'].items():
  p=root/name
  if p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:return False
 return True

def _tokenize(text,vocab):
 text=''.join(ch for ch in unicodedata.normalize('NFD',text.lower()) if unicodedata.category(ch)!='Mn')
 tokens=[]
 for word in re.findall(r'[\u3400-\u9fff]|[a-z0-9]+|[^\s]',text):
  if word in vocab:tokens.append(vocab[word]);continue
  if len(word)>100:tokens.append(vocab['[UNK]']);continue
  offset=0;parts=[]
  while offset<len(word):
   end=len(word)
   while end>offset and (word[offset:end] if not offset else '##'+word[offset:end]) not in vocab:end-=1
   if end==offset:parts=[vocab['[UNK]']];break
   parts.append(vocab[word[offset:end] if not offset else '##'+word[offset:end]]);offset=end
  tokens.extend(parts)
 return [vocab['[CLS]'],*tokens[:254],vocab['[SEP]']]

def cached_embeddings(texts):
 """Read existing vectors without loading the model or inferring missing rows."""
 hashes={hashlib.sha256(t.encode()).hexdigest():t for t in texts}
 values={}
 keys=list(hashes)
 with db() as c:
  for start in range(0,len(keys),400):
   batch=keys[start:start+400]
   placeholders=','.join('?' for _ in batch)
   for key,row in c.execute(f'SELECT text_hash,vector FROM material_vectors WHERE model_key=? AND text_hash IN ({placeholders})',(MODEL_KEY,*batch)):
    values[hashes[key]]=np.frombuffer(row,dtype=np.float32)
 return values


def embeddings(texts,check=lambda:None):
 if not texts:return np.empty((0,512),dtype=np.float32)
 root=directory().resolve()
 with _lock:
  if str(root) not in _sessions:
   if not ready():raise RuntimeError('semantic_model_not_ready')
   import onnxruntime as ort
   options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
   session=ort.InferenceSession(str(root/'onnx/model_quantized.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
   vocab={v:i for i,v in enumerate((root/'vocab.txt').read_text().splitlines())};_sessions.clear();_sessions[str(root)]=(session,vocab)
  session,vocab=_sessions[str(root)];vectors={};missing=[]
  with db() as c:
   for text in dict.fromkeys(texts):
    key=hashlib.sha256(text.encode()).hexdigest();r=c.execute('SELECT vector FROM material_vectors WHERE model_key=? AND text_hash=?',(MODEL_KEY,key)).fetchone()
    if r:vectors[text]=np.frombuffer(r[0],dtype=np.float32)
    else:missing.append(text)
  for start in range(0,len(missing),8):
   check();page=missing[start:start+8];ids=[_tokenize(t,vocab) for t in page];length=max(map(len,ids));inputs=np.zeros((len(ids),length),dtype=np.int64);mask=inputs.copy()
   for n,row in enumerate(ids):inputs[n,:len(row)]=row;mask[n,:len(row)]=1
   available={'input_ids':inputs,'attention_mask':mask,'token_type_ids':np.zeros_like(inputs)}
   output=session.run(None,{v.name:available[v.name] for v in session.get_inputs()})[0]
   result=output[:,0,:] if output.ndim==3 else output;result=result/np.maximum(np.linalg.norm(result,axis=1,keepdims=True),1e-12)
   with db() as c:
    for t,v in zip(page,result):
     v=np.asarray(v,dtype=np.float32);vectors[t]=v;c.execute('INSERT OR REPLACE INTO material_vectors VALUES(?,?,?)',(MODEL_KEY,hashlib.sha256(t.encode()).hexdigest(),v.tobytes()))
  return np.stack([vectors[t] for t in texts])
