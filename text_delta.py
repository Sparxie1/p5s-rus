"""Rebuild translated tables using only changed text fields and a local clean archive."""
import json
import struct
import zipfile
from pack_all_aligned import BASE_BIN_SHA, BASE_IDX_SHA, ENTRY, crypt, h, require

HEADER = struct.Struct("<III")
U32 = struct.Struct("<I")
SIGNATURE = 0x16121900

def shape(data, numeric):
    signature,count,stride = HEADER.unpack_from(data)
    pool=64+count*stride
    require(signature==SIGNATURE and 1<=count<=10000 and 8<=stride<=512 and pool<len(data), "Invalid DAT shape.")
    ntext=1 if numeric else stride//4-1
    require((numeric and stride%2==0) or (not numeric and stride%4==0), "Invalid DAT stride.")
    return count,stride,pool,ntext

def split(data,numeric):
    count,stride,pool,ntext=shape(data,numeric)
    fields=[]
    metadata=[]
    for i in range(count):
        pos=64+i*stride
        for j in range(ntext):
            off=pool+U32.unpack_from(data,pos+j*4)[0]
            require(pool<=off<len(data), "Text offset out of bounds.")
            end=data.find(b"\0",off)
            require(end!=-1, "Unterminated text.")
            fields.append(data[off:end].decode("utf-8"))
        metadata.append(data[pos+ntext*4:pos+stride])
    return fields,metadata,(count,stride,pool,ntext)

def compose(base,numeric,changes):
    strings,meta,(n,stride,pool,ntext)=split(base,numeric)
    for k,v in changes:
        require(type(k) is int and 0<=k<len(strings) and isinstance(v,str) and "\0" not in v and strings[k]!=v, "Invalid or unchanged edit.")
        strings[k]=v
    header=bytearray(pool)
    HEADER.pack_into(header,0,SIGNATURE,n,stride)
    content=bytearray()
    for i,extra in enumerate(meta):
        start=64+i*stride
        for j in range(ntext):
            U32.pack_into(header,start+j*4,len(content))
            content+=strings[i*ntext+j].encode("utf-8")+b"\0"
        header[start+ntext*4:start+stride]=extra
    return bytes(header+content)

def from_delta(binary,index,patch,mapping):
    require(h(binary)==BASE_BIN_SHA and h(index)==BASE_IDX_SHA, "Need the supported clean LINKDATA pair.")
    require(len(patch)==334, "Invalid text patch count.")
    rows=list(ENTRY.iter_unpack(index))
    result={}; hashes={}
    for key,spec in patch.items():
        id=int(key)
        require(key==str(id) and 0<=id<len(rows), "Invalid DAT index.")
        offset,size,_,_=rows[id]
        base=crypt(binary[offset:offset+size],id)
        require(h(base)==spec["base"], f"Base DAT {id} differs.")
        edits=spec["edits"]
        require(type(spec["numeric"]) is bool and len({i for i,_ in edits})==len(edits), "Invalid table type or duplicate edit.")
        target=compose(base,spec["numeric"],[(pos,text.translate(mapping)) for pos,text in edits])
        require(h(target)==spec["result"], f"Rebuilt DAT {id} differs.")
        result[id]=target
        hashes[id]=spec["base"]
    return result, hashes

def read_patch(path):
    with zipfile.ZipFile(path) as archive:
        require(archive.namelist()==["changes.json"], "Unexpected files in text patch.")
        require(archive.getinfo("changes.json").file_size<12_000_000, "Text patch is too large.")
        return json.loads(archive.read("changes.json"))
