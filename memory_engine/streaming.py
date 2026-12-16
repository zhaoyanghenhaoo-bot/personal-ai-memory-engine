"""Bounded incremental JSON record reader; no third party dependency."""
import json

class Reader:
    def __init__(self, stream, chunk=65536, limit=256*1024*1024):
        self.f=stream; self.buf=''; self.eof=False; self.chunk=chunk; self.limit=limit
        self.decoder=json.JSONDecoder()
    def fill(self):
        s=self.f.read(self.chunk)
        if not s: self.eof=True
        self.buf+=s
        if len(self.buf)>self.limit: raise ValueError('single JSON value exceeds bounded record limit')
    def peek(self):
        while True:
            self.buf=self.buf.lstrip()
            if self.buf:return self.buf[0]
            if self.eof:return ''
            self.fill()
    def take(self,c):
        if self.peek()!=c:raise ValueError('invalid JSON delimiter')
        self.buf=self.buf[1:]
    def value(self):
        self.peek()
        while True:
            try:
                obj,end=self.decoder.raw_decode(self.buf)
                # Number tokens can continue across a chunk boundary.
                if not self.eof and (end==len(self.buf) or self.buf[end] not in ' \t\r\n,]}:'):self.fill();continue
                self.buf=self.buf[end:];return obj
            except json.JSONDecodeError:
                if self.eof:raise
                self.fill()
    def array(self,path):
        self.take('['); i=0
        if self.peek()==']':self.take(']');return
        while True:
            yield f'{path}/{i}',self.value();i+=1
            if self.peek()==']':self.take(']');return
            self.take(',')
    def records(self):
        if self.peek()=='[':yield from self.array('')
        elif self.peek()=='{':
            self.take('{'); fields={}
            if self.peek()!='}':
                while True:
                    k=self.value()
                    if not isinstance(k,str):raise ValueError('invalid object key')
                    self.take(':'); path='/'+k.replace('~','~0').replace('/','~1')
                    if self.peek()=='[':yield from self.array(path)
                    else:fields[k]=self.value()
                    if self.peek()=='}':break
                    self.take(',')
            self.take('}')
            yield '',fields
        else:yield '',self.value()
        if self.peek():raise ValueError('trailing JSON data')
