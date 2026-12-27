"""Loopback-only DYN2 virtual ESP32 for ArduPilot SITL. Never connect to hardware.
Requires Pillow, already used by ForestGuard. Generated test JPEGs, not real imagery.
"""
import argparse, io, socket, time, zlib
from PIL import Image, ImageDraw

RES=[(1600,1200),(1280,1024),(1280,720),(1024,768),(800,600),(640,480),(320,240)]
def serve(sock,fault):
    sequence=0; chunk=512; res=3; held=None
    def send(text,body=b''):sock.sendall((text+'\n').encode('ascii')+body)
    stream=sock.makefile('rb')
    for line in stream:
        words=line.decode('ascii').strip().split()
        if words[:1]!=['FG1'] or len(words)<2:continue
        command=words[1]
        if command=='INFO':send('FG1 INFO 230400 192 1 1 DYN2')
        elif command=='PING':send(f'FG1 PONG 1 {int(held is not None)}')
        elif command=='CFG' and len(words)==5:
            i,c,r=map(int,words[2:])
            if held is not None:send(f'FG1 ERR {i} BUSY');continue
            if c not in (192,256,384,512) or not 0<=r<=6:send(f'FG1 ERR {i} CONFIG');continue
            sequence,chunk,res=i,c,r;send(f'FG1 CFGOK {i} {c} {r}')
        elif command=='CAP' and len(words)==3:
            i=int(words[2])
            if i!=sequence or held is not None:send(f'FG1 ERR {i} BUSY');continue
            image=Image.new('RGB',RES[res],(36,70,42));ImageDraw.Draw(image).text((12,12),f'SITL ONLY | {i} | {RES[res]}',fill='white')
            out=io.BytesIO();image.save(out,'JPEG',quality=85);held=out.getvalue()
            send(f'FG1 READY {i} {len(held)} {RES[res][0]} {RES[res][1]} {int(time.monotonic()*1000)%1000000000} {zlib.adler32(held)&0xffffffff} {chunk} {res}')
            print(f'CAP {i} {RES[res]}',flush=True)
        elif command=='GET' and len(words)==5:
            i,offset,n=map(int,words[2:])
            if i!=sequence or held is None or not 0<n<=chunk or offset<0 or offset+n>len(held):
                send(f'FG1 ERR {i} RANGE');continue
            data=held[offset:offset+n];checksum=(sum(data)+(1 if fault=='bad-checksum' else 0))&65535
            send(f'FG1 DATA {i} {offset} {n} {checksum}',data)
        elif command=='DONE' and len(words)==3:
            i=int(words[2])
            if fault=='no-release':continue
            if i==sequence and held is not None:held=None;send(f'FG1 FREED {i}')
            else:send(f'FG1 ERR {i} NOFRAME')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=5804)
    p.add_argument('--fault',choices=['none','bad-checksum','no-release'],default='none')
    a=p.parse_args()
    with socket.create_connection(('127.0.0.1',a.port),timeout=10) as sock:
        sock.settimeout(None);print('SITL-only camera connected',flush=True);serve(sock,a.fault)
