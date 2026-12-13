"""Conservative NLI pilot. Scope inputs must be independently grounded upstream."""
from pathlib import Path
import time
import unicodedata


def normalize(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split()) if isinstance(value, str) else ''


def compare(premise, hypothesis, evidence_scope, claim_scope, required_fields, infer, threshold=0.90):
    """Exact normalized scope matching; no synonym or hierarchy inference."""
    if not required_fields:
        return {'decision':'unresolved','reason':'no_required_scope','nli_called':False}
    missing=[]; differences=[]
    for key in dict.fromkeys(required_fields):
        a,b=normalize(evidence_scope.get(key)),normalize(claim_scope.get(key))
        if not a or not b or a in ('unknown','unspecified') or b in ('unknown','unspecified'):
            missing.append(key)
        elif a!=b:
            differences.append(key)
    if differences or missing:
        return {'decision':'not_comparable' if differences else 'unresolved','reason':'scope_not_aligned','differences':differences,'missing':missing,'nli_called':False}
    if not premise.strip() or not hypothesis.strip():
        return {'decision':'unresolved','reason':'empty_text','nli_called':False}
    start=time.perf_counter()
    try:
        scores=infer(premise,hypothesis)
        label=max(scores,key=scores.get)
        score=float(scores[label])
        import math
        if set(scores)!={'entailment','contradiction','neutral'} or any(not math.isfinite(v) or not 0<=v<=1 for v in scores.values()) or abs(sum(scores.values())-1)>0.001:
            raise ValueError('invalid NLI scores')
        decision=label if score>=threshold else 'unresolved'
        return {'decision':decision,'nli_called':True,'raw_label':label,'score':score,'scores':scores,'seconds':round(time.perf_counter()-start,4)}
    except Exception as exc:
        return {'decision':'unresolved','reason':'inference_error','error':type(exc).__name__,'nli_called':True}


class LocalNLI:
    def __init__(self, folder='models/nli-deberta-v3-small'):
        import onnxruntime as ort
        from transformers import AutoTokenizer, AutoConfig
        folder=Path(folder)
        self.tokenizer=AutoTokenizer.from_pretrained(folder,local_files_only=True,trust_remote_code=False)
        self.labels=AutoConfig.from_pretrained(folder,local_files_only=True,trust_remote_code=False).id2label
        options=ort.SessionOptions(); options.intra_op_num_threads=4; options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(folder/'onnx/model_quint8_avx2.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        if set(self.labels.values())!={'entailment','contradiction','neutral'}:
            raise ValueError('Unexpected model labels')
    def __call__(self,premise,hypothesis):
        import numpy as np
        encoded=self.tokenizer(premise,hypothesis,return_tensors='np',truncation=False)
        if encoded['input_ids'].shape[-1]>512:
            raise ValueError('Evidence exceeds token limit; split upstream')
        inputs={i.name:encoded[i.name] for i in self.session.get_inputs()}
        logits=self.session.run(None,inputs)[0][0]
        scores=np.exp(logits-np.max(logits)); scores=scores/scores.sum()
        return {self.labels[i]:float(v) for i,v in enumerate(scores)}
