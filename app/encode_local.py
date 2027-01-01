"""Isolated CPU encoder. JSON in, binary normalized float32 rows out."""
import sys,json
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

def main():
    directory=Path(sys.argv[1])
    tokenizer=Tokenizer.from_file(str(directory/'tokenizer.json'))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=1,pad_token='<pad>')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=2
    opts.inter_op_num_threads=1
    model=ort.InferenceSession(str(directory/'model.onnx'),opts,providers=['CPUExecutionProvider'])
    texts=json.load(sys.stdin)
    for i in range(0,len(texts),12):
        batch=tokenizer.encode_batch(texts[i:i+12])
        ids=np.asarray([x.ids for x in batch],dtype=np.int64)
        mask=np.asarray([x.attention_mask for x in batch],dtype=np.int64)
        hidden=model.run(None,dict(input_ids=ids,attention_mask=mask,token_type_ids=np.zeros_like(ids)))[0]
        vec=(hidden*mask[:,:,None].astype('f')).sum(axis=1)
        vec/=np.maximum(np.linalg.norm(vec,axis=1,keepdims=True),1e-10)
        if not np.isfinite(vec).all():raise ValueError()
        sys.stdout.buffer.write(vec.astype('<f4').tobytes())

if __name__=='__main__':main()
