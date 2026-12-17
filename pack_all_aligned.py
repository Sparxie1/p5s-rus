"""Pack translated P5S text files into a verified clean LINKDATA pair.
Outputs a separate mod pair; never alters inputs. Python 3.8+.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zipfile

BASE_BIN_SHA='2c9255006d4889b29c94dcb4dc50392f94c1a37e2d02223d8828811a42d7e272'
BASE_IDX_SHA='e78e4eb02bfe669a513ab2ddd0e81b7409e590adf5735cbad0bb82e04c722943'
ENTRY=struct.Struct('<QQQQ')
MASK=(1<<32)-1


def h(b):
    return hashlib.sha256(b).hexdigest()


def align(n):
    return (n+255)&~255


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def crypt(data, id):
    seed=id+0x7f6ba458
    a=(0x6c078965*(seed^(seed>>30)))&MASK
    b=(0x6c078965*(a^(a>>30))+1)&MASK
    c=(0x6c078965*(b^(b>>30))+2)&MASK
    d=(0x6c078965*(c^(c>>30))+3)&MASK
    out=bytearray(data)
    j=0
    while j<len(out):
        shift=0
        if j+1<len(out):
            t=(a^(a<<11))&MASK
            a,b,c,d=b,c,d,d^t^((t^(d>>11))>>8)
            shift=d&1
        t=(a^(a<<11))&MASK
        a,b,c,d=b,c,d,d^t^((t^(d>>11))>>8)
        out[j]^=d&255
        out[j+shift]^=(d>>8)&255
        j+=shift+1
    return bytes(out)


def pack(binary,index,replacements,source_hashes):
    require(h(binary)==BASE_BIN_SHA and h(index)==BASE_IDX_SHA,'Expected clean P5S base BIN/IDX pair.')
    rows=list(ENTRY.iter_unpack(index))
    source=memoryview(binary)
    new_rows=[]
    parts=[]
    cursor=0
    delta=0
    max_prior_end=0
    for id,row in enumerate(rows):
        offset, size, size2, flags=row
        require(offset==align(offset) and offset+size<=len(binary),'Invalid original offset.')
        if id in replacements:
            new=replacements[id]
            require(id+1<len(rows) and size==size2 and flags==0,'Unsupported replacement record '+str(id))
            old_end=rows[id+1][0]
            require(cursor<=offset and max_prior_end<=offset and old_end==offset+align(size),'Replacement overlaps another entry '+str(id))
            require(not any(source[offset+size:old_end]),'Nonempty old alignment padding.')
            require(h(crypt(source[offset:offset+size],id))==source_hashes[id],'Base DAT mismatch: '+str(id))
            require(new[:4]==b'\0\x19\x12\x16' and len(new)<16*1024*1024,'Invalid translated DAT: '+str(id))
            parts.extend([source[cursor:offset],crypt(new,id),bytes(align(len(new))-len(new))])
            new_rows.append((offset+delta,len(new),len(new),flags))
            delta+=align(len(new))-(old_end-offset)
            cursor=old_end
        else:
            new_rows.append((offset+delta,size,size2,flags))
        max_prior_end=max(max_prior_end,offset+size)
    parts.append(source[cursor:])
    result=b''.join(parts)
    final=memoryview(result)
    require(len(result)==len(binary)+delta,'Unexpected packed length.')
    for id,(before,after) in enumerate(zip(rows,new_rows)):
        o,n,n2,f=before
        p,k,k2,g=after
        require(align(p)==p and p+k<=len(final) and f==g,'New index bounds failed.')
        if id in replacements:
            require(crypt(final[p:p+k],id)==replacements[id],'New DAT failed independent read-back.')
        else:
            require((n,n2)==(k,k2) and source[o:o+n]==final[p:p+k],'Unrelated entry changed: '+str(id))
    return result,b''.join(ENTRY.pack(*r) for r in new_rows)


def load(package):
    with zipfile.ZipFile(package) as z:
        if z.getinfo('manifest.json').file_size>512*1024:
            raise ValueError('Package manifest too large.')
        manifest=json.loads(z.read('manifest.json'))
        files=manifest['files']
        require(len(files)==334,'Expected 334 text files.')
        new={};source={}
        for k,v in files.items():
            id=int(k)
            require(str(id)==k and 0<=id<14468,'Invalid record number.')
            name='DAT/'+k+'.dat'
            require(z.getinfo(name).file_size<16*1024*1024,'DAT too large.')
            data=z.read(name)
            require(h(data)==v['dat_sha256'],'Incorrect archive input: '+name)
            new[id]=data
            source[id]=v['base_dat_sha256']
        return new,source


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clean_folder',type=Path)
    parser.add_argument('text_package',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    require(not args.output.exists(),'Output folder already exists.')
    base={p.name.lower():p for p in args.clean_folder.iterdir() if p.is_file()}
    new,source=load(args.text_package)
    result,index=pack(base['linkdata.bin'].read_bytes(),base['linkdata.idx'].read_bytes(),new,source)
    args.output.mkdir()
    (args.output/'LINKDATA.BIN').write_bytes(result)
    (args.output/'LINKDATA.IDX').write_bytes(index)
    print(f'OK: {len(new)} translated records verified; 14134 original entries byte-identical.')
    print('LINKDATA.BIN SHA-256:',h(result))
    print('LINKDATA.IDX SHA-256:',h(index))


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,zipfile.BadZipFile) as e:
        sys.exit(f'Error: {e}')
