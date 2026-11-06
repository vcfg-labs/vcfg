"""Emit the table-pointer gfx700 kernels for the canvas schedule."""
import struct

from graph import H,W,HALF_H,HALF_W,FULL_H,FULL_W

TEXTURES={'a':0,'b':32,'mid':64,'history':96,'flow':128,'mask':160,'hud':192,
          'a4':256,'b4':288,'ga4':320,'gb4':352,'corrected':384,'edge_guide':416,'zero':448}
SAMPLER=224
FLAGS=240
BUFFER_BASE=480

DECLS="""target triple = "amdgcn--"
declare i16 @llvm.amdgcn.raw.buffer.load.i16(<4 x i32>,i32,i32,i32 immarg)
declare float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32>,i32,i32,i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.i16(i16,<4 x i32>,i32,i32,i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.f32(float,<4 x i32>,i32,i32,i32 immarg)
declare void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float>,<4 x i32>,i32,i32,i32 immarg)
declare i32 @llvm.amdgcn.s.buffer.load.i32(<4 x i32>,i32,i32 immarg)
declare float @llvm.amdgcn.fmad.ftz.f32(float,float,float)
declare float @llvm.amdgcn.rcp.f32(float)
declare float @llvm.exp2.f32(float)
declare float @llvm.floor.f32(float)
declare float @llvm.fabs.f32(float)
declare float @llvm.sqrt.f32(float)
declare void @llvm.amdgcn.s.barrier()
declare float @llvm.minnum.f32(float,float)
declare float @llvm.maxnum.f32(float,float)
declare i32 @llvm.smin.i32(i32,i32)
declare i32 @llvm.smax.i32(i32,i32)
declare <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 immarg,i32,i32,<8 x i32>,i32 immarg,i32 immarg)
declare void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float>,i32 immarg,i32,i32,<8 x i32>,i32 immarg,i32 immarg)
declare <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 immarg,float,float,<8 x i32>,<4 x i32>,i1 immarg,i32 immarg,i32 immarg)
"""

def f(value):
    v=struct.unpack('<f',struct.pack('<f',value))[0]
    return '0x'+struct.pack('>d',v).hex().upper()

class IR:
    def __init__(self,buffers,idx):
        self.buffers=buffers
        self.idx=idx
        self.entry=[]
        self.code=[]
        self.cached={}
        self.n=0
        self.gx=self.gy=1

    def e(self,line):
        self.code.append(line)

    def v(self,expr):
        self.n+=1
        name=f'%v{self.n}'
        self.e(f'  {name} = {expr}')
        return name

    def op(self,op,a,b,typ='i32'):return self.v(f'{op} {typ} {a},{b}')
    def fa(self,a,b):return self.op('fadd',a,b,'float')
    def fs(self,a,b):return self.op('fsub',a,b,'float')
    def fm(self,a,b):return self.op('fmul',a,b,'float')
    def fn(self,op,a):return self.v(f'call float @llvm.{op}.f32(float {a})')
    def cast(self,op,x,t1,t2):return self.v(f'{op} {t1} {x} to {t2}')
    def cf(self,x):return self.cast('sitofp',x,'i32','float')
    def compare(self,op,a,b,typ='i32'):return self.op(('f' if typ=='float' else 'i')+'cmp '+op,a,b,typ)
    def sel(self,p,a,b,t='float'):return self.v(f'select i1 {p},{t} {a},{t} {b}')
    def clip(self,x,lo,hi):
        y=self.v(f'call i32 @llvm.smax.i32(i32 {x},i32 {lo})')
        return self.v(f'call i32 @llvm.smin.i32(i32 {y},i32 {hi})')

    def desc(self,off,n=4):
        key=(off,n)
        if key not in self.cached:
            self.n+=1
            name=f'%d{self.n}'
            self.entry.extend([f'  {name}p = getelementptr i8,ptr addrspace(4) %tbl,i64 {off}',
                               f'  {name} = load <{n} x i32>,ptr addrspace(4) {name}p,align 16,!invariant.load !0'])
            self.cached[key]=name
        return self.cached[key]

    def flag(self,index):return self.v(f'extractelement <4 x i32> {self.desc(FLAGS)},i32 {index}')
    def vd(self,name):return self.desc(BUFFER_BASE+self.idx[name]*16)

    def read(self,name,index):
        half=self.buffers[name].itemsize==2
        d=self.vd(name)
        offset=self.op('shl',index,1 if half else 2)
        if not half:
            return self.v(f'call float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32> {d},i32 {offset},i32 0,i32 0)')
        bits=self.v(f'call i16 @llvm.amdgcn.raw.buffer.load.i16(<4 x i32> {d},i32 {offset},i32 0,i32 0)')
        return self.cast('fpext',self.cast('bitcast',bits,'i16','half'),'half','float')

    def store(self,name,index,value):
        half=self.buffers[name].itemsize==2
        d=self.vd(name)
        offset=self.op('shl',index,1 if half else 2)
        if half:
            bits=self.cast('bitcast',self.cast('fptrunc',value,'float','half'),'half','i16')
            self.e(f'  call void @llvm.amdgcn.raw.buffer.store.i16(i16 {bits},<4 x i32> {d},i32 {offset},i32 0,i32 0)')
        else:
            self.e(f'  call void @llvm.amdgcn.raw.buffer.store.f32(float {value},<4 x i32> {d},i32 {offset},i32 0,i32 0)')

    def tex(self,name,x,y,sample=False,mask=15):
        d=self.desc(TEXTURES[name],8)
        if sample:
            sam=self.desc(SAMPLER)
            return self.v(f'call <4 x float> @llvm.amdgcn.image.sample.lz.2d.v4f32.f32(i32 {mask},float {x},float {y},<8 x i32> {d},<4 x i32> {sam},i1 false,i32 0,i32 0)')
        return self.v(f'call <4 x float> @llvm.amdgcn.image.load.2d.v4f32.i32(i32 {mask},i32 {x},i32 {y},<8 x i32> {d},i32 0,i32 0)')

    def tstore(self,name,x,y,color):
        d=self.desc(TEXTURES[name],8)
        self.e(f'  call void @llvm.amdgcn.image.store.2d.v4f32.i32(<4 x float> {color},i32 15,i32 {x},i32 {y},<8 x i32> {d},i32 0,i32 0)')

    def channel(self,color,c):return self.v(f'extractelement <4 x float> {color},i32 {c}')
    def vec(self,values):
        x='poison'
        for j,y in enumerate(values):x=self.v(f'insertelement <4 x float> {x},float {y},i32 {j}')
        return x

    def clampf(self,v,lo,hi):
        lo=self.v(f'call float @llvm.maxnum.f32(float {v},float {f(lo)})')
        return self.v(f'call float @llvm.minnum.f32(float {lo},float {f(hi)})')

    def store_vector(self,name,id,values):
        if self.buffers[name].itemsize==2:
            for c,val in enumerate(values):
                self.store(name,self.op('add',self.op('shl',id,2),c),val)
            return
        d=self.vd(name)
        p=self.op('shl',id,4)
        value=self.vec(values)
        self.e(f'  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> {value},<4 x i32> {d},i32 {p},i32 0,i32 0)')

    def index(self,c,x,y,w,h):
        return self.op('add',self.op('add',self.op('mul',c,w*h),self.op('mul',y,w)),x)

    def lerp(self,a,b,t):return self.fa(a,self.fm(self.fs(b,a),t))
    def bilinear(self,name,c,x,y,w,h,raw=None):
        xx=self.fn('floor',x)
        yy=self.fn('floor',y)
        fx=self.fs(x,xx)
        fy=self.fs(y,yy)
        x0=self.cast('fptosi',xx,'float','i32')
        y0=self.cast('fptosi',yy,'float','i32')
        x1=self.clip(self.op('add',x0,1),0,w-1)
        y1=self.clip(self.op('add',y0,1),0,h-1)
        x0=self.clip(x0,0,w-1)
        y0=self.clip(y0,0,h-1)
        def tap(px,py):
            return raw(px,py) if raw else self.read(name,self.index(c,px,py,w,h))
        return self.lerp(self.lerp(tap(x0,y0),tap(x1,y0),fx),self.lerp(tap(x0,y1),tap(x1,y1),fx),fy)

    def gray(self,xyz):
        r,g,b=xyz
        return self.fa(self.fa(self.fm(r,f(.299)),self.fm(g,f(.587))),self.fm(b,f(.114)))

    def lds_store(self,off,value):
        self.lds=True
        p=self.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
        self.e(f'  store float {value},ptr addrspace(3) {p},align 4')

    def lds_load(self,off):
        self.lds=True
        p=self.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
        return self.v(f'load float,ptr addrspace(3) {p},align 4')

    def barrier(self):
        self.e('  call void @llvm.amdgcn.s.barrier()')

    def init(self,w,h,c=1,reset=None,reset_idx=0):
        self.gx=(w*h+63)//64
        self.gy=c
        id=self.op('add',self.op('shl','%gx',6),'%tid')
        good=self.compare('ult',id,w*h)
        if reset:
            flag=self.read(reset,reset_idx)
            good=self.op('and',good,self.compare('oeq',flag,f(0),'float'),'i1')
        self.e(f'  br i1 {good},label %work,label %exit')
        self.e('work:')
        return id,self.op('urem',id,w),self.op('udiv',id,w)

    def accumulate(self,tag,count,initial,body):
        """Run a bounded loop with float accumulators."""
        self.e(f'  br label %{tag}_pre')
        self.e(f'{tag}_pre:')
        self.e(f'  br label %{tag}')
        self.e(f'{tag}:')
        it=f'%{tag}_i'
        self.e(f'  {it} = phi i32 [0,%{tag}_pre],[%{tag}_next,%{tag}]')
        acc=[f'%{tag}_a{j}' for j in range(len(initial))]
        for j,(name,value) in enumerate(zip(acc,initial)):
            self.e(f'  {name} = phi float [{value},%{tag}_pre],[%{tag}_b{j},%{tag}]')
        new=body(it,acc)
        for j,val in enumerate(new):
            self.e(f'  %{tag}_b{j} = fadd float {val},0.0')
        self.e(f'  %{tag}_next = add i32 {it},1')
        more=self.compare('ult',f'%{tag}_next',count)
        self.e(f'  br i1 {more},label %{tag},label %{tag}_done')
        self.e(f'{tag}_done:')
        return [f'%{tag}_b{j}' for j in range(len(initial))]

    def finish(self):
        size=getattr(self,'lds_floats',720)
        lds=f'@norms = internal addrspace(3) global [{size} x float] undef, align 16\n' if getattr(self,'lds',False) else ''
        return ('; user_sgprs=2\n; tgid_y=1\n'+DECLS+lds+
            'define amdgpu_cs void @main(ptr addrspace(4) inreg %tbl, i32 inreg %gx, i32 inreg %gy, i32 %tid) #0 {\nentry:\n'+
            '\n'.join(self.entry+self.code)+
            '\n  br label %exit\nexit:\n  ret void\n}\n!0 = !{}\n'+
            'attributes #0 = { nounwind "amdgpu-flat-work-group-size"="64,64" "denormal-fp-math-f32"="preserve-sign,preserve-sign" }\n')

def convolution(k,s):
    inp=s['inputs'][0]
    ci,h,w=k.buffers[inp].shape
    ci=s.get('input_channels',ci)
    co,oh,ow=k.buffers[s['outputs'][0]].shape
    stride=s['stride']
    kw=4 if s['deconv'] else 3
    wd=k.vd('weights')
    def weight(index):
        if s['deconv']:
            return k.read('weights',index)
        off=k.op('shl',k.op('lshr',index,1),2)
        packed=k.v(f'call i32 @llvm.amdgcn.s.buffer.load.i32(<4 x i32> {wd},i32 {off},i32 0)')
        bits=k.op('lshr',packed,k.op('shl',k.op('and',index,1),4))
        return k.cast('fpext',k.cast('bitcast',k.cast('trunc',bits,'i32','i16'),'i16','half'),'half','float')
    def make_taps(x,y):
        taps=[]
        for dy in range(2 if s['deconv'] else 3):
            for dx in range(2 if s['deconv'] else 3):
                if s['deconv']:
                    xp=k.op('add',x,1)
                    yp=k.op('add',y,1)
                    tx=k.op('add',k.op('and',xp,1),2*dx)
                    ty=k.op('add',k.op('and',yp,1),2*dy)
                    ix=k.op('ashr',k.op('sub',xp,tx),1)
                    iy=k.op('ashr',k.op('sub',yp,ty),1)
                    q=k.op('add',k.op('mul',ty,4),tx)
                else:
                    ix=k.op('add',k.op('mul',x,stride),dx-1)
                    iy=k.op('add',k.op('mul',y,stride),dy-1)
                    q=dy*3+dx
                valid=k.op('and',k.compare('ult',ix,w),k.compare('ult',iy,h),'i1')
                safe=k.op('add',k.op('mul',k.clip(iy,0,h-1),w),k.clip(ix,0,w-1))
                taps.append((q,valid,safe))
        return taps
    r_idx=1 if s['name'].startswith('encode_0_') else 0
    if ow*oh<=128:
        if ow*oh==8:
            T,K,M,t_sh=8,8,4,3
        elif ci%4!=0:
            T,K,M,t_sh=32,2,2,5
        else:
            T,K,M,t_sh=16,4,4,4
        assert ow*oh%T==0 and co%M==0,(s['name'],ow,oh,co,T,M)
        assert T!=16 or (ow%4==0 and oh%4==0),(s['name'],ow,oh)
        s['split_k']=K
        k.gx=(ow*oh)//T
        k.gy=co//M
        flag=k.read('reset_flag',r_idx)
        good=k.compare('oeq',flag,f(0),'float')
        k.e(f'  br i1 {good},label %work,label %exit')
        k.e('work:')
        pix=k.op('and','%tid',T-1)
        k_id=k.op('lshr','%tid',t_sh)
        if T==16:
            tiles_x=ow//4
            tx=k.op('add',k.op('shl',k.op('urem','%gx',tiles_x),2),k.op('and',pix,3))
            ty=k.op('add',k.op('shl',k.op('udiv','%gx',tiles_x),2),k.op('lshr',pix,2))
            x,y=tx,ty
            id=k.op('add',k.op('mul',y,ow),x)
        else:
            id=pix if k.gx==1 else k.op('add',k.op('shl','%gx',t_sh),pix)
            x=k.op('urem',id,ow)
            y=k.op('udiv',id,ow)
        co_base=k.op('mul','%gy',M)
        co_ids=[co_base if m==0 else k.op('add',co_base,m) for m in range(M)]
        taps=make_taps(x,y)
        steps=(ci+K-1)//K
        def body(c_step,acc):
            c=k.op('add',k.op('mul',c_step,K),k_id)
            if ci%K!=0:
                c_valid=k.compare('ult',c,ci)
                c_safe=k.sel(c_valid,c,0,'i32')
            else:
                c_safe=c
            ii=k.op('mul',k.op('add',c_safe,s.get('input_start',0)),h*w)
            wis=[k.op('add',k.op('mul',k.op('add',k.op('mul',cid,ci),c_safe),kw*kw),s['weight']) for cid in co_ids]
            vals=list(acc)
            for q,valid,safe in taps:
                t_valid=k.op('and',valid,c_valid,'i1') if ci%K!=0 else valid
                p=k.sel(t_valid,k.read(inp,k.op('add',ii,safe)),f(0))
                for m in range(M):
                    v=weight(k.op('add',wis[m],q))
                    vals[m]=k.v(f'call float @llvm.amdgcn.fmad.ftz.f32(float {p},float {v},float {vals[m]})')
            return vals
        accs=k.accumulate('channels',steps,[f(0)]*M,body)
        tm=T*M
        k_base=k.op('mul',k_id,tm)
        for m in range(M):
            out_loc=pix if m==0 else k.op('add',pix,m*T)
            k.lds_store(k.op('add',k_base,out_loc),accs[m])
        k.barrier()
        if tm<64:
            ep=k.compare('ult','%tid',tm)
            k.e(f'  br i1 {ep},label %epilogue,label %exit')
            k.e('epilogue:')
        pix_out=k.op('and','%tid',T-1)
        m_out=k.op('lshr','%tid',t_sh)
        if T==16:
            tiles_x=ow//4
            ox=k.op('add',k.op('shl',k.op('urem','%gx',tiles_x),2),k.op('and',pix_out,3))
            oy=k.op('add',k.op('shl',k.op('udiv','%gx',tiles_x),2),k.op('lshr',pix_out,2))
            id_out=k.op('add',k.op('mul',oy,ow),ox)
        else:
            id_out=pix_out if k.gx==1 else k.op('add',k.op('shl','%gx',t_sh),pix_out)
        co_out=k.op('add',co_base,m_out)
        terms=[k.lds_load(k.op('add','%tid',ks*tm) if ks else '%tid') for ks in range(K)]
        while len(terms)>1:
            terms=[k.fa(terms[2*i],terms[2*i+1]) for i in range(len(terms)//2)]
        out=k.fa(terms[0],k.read('weights',k.op('add',co_out,s['bias'])))
        pos=k.op('add',k.op('mul',co_out,oh*ow),id_out)
        if s['skip']:
            out=k.fa(k.fm(out,k.read('weights',k.op('add',co_out,s['beta']))),k.read(s['skip'],pos))
        if s['relu']:
            out=k.sel(k.compare('olt',out,f(0),'float'),k.fm(out,f(.2)),out)
        for name in s['outputs']:k.store(name,pos,out)
        return
    M=4
    assert ow%8==0 and oh%8==0 and co%M==0,(s['name'],ow,oh,co)
    k.gx=(ow*oh)//64
    k.gy=co//M
    flag=k.read('reset_flag',r_idx)
    good=k.compare('oeq',flag,f(0),'float')
    k.e(f'  br i1 {good},label %work,label %exit')
    k.e('work:')
    tiles_x=ow//8
    x=k.op('add',k.op('shl',k.op('urem','%gx',tiles_x),3),k.op('and','%tid',7))
    y=k.op('add',k.op('shl',k.op('udiv','%gx',tiles_x),3),k.op('lshr','%tid',3))
    id=k.op('add',k.op('mul',y,ow),x)
    co_base=k.op('mul','%gy',M)
    co_ids=[co_base if m==0 else k.op('add',co_base,m) for m in range(M)]
    taps=make_taps(x,y)
    def body(c,acc):
        ii=k.op('mul',k.op('add',c,s.get('input_start',0)),h*w)
        wis=[k.op('add',k.op('mul',k.op('add',k.op('mul',cid,ci),c),kw*kw),s['weight']) for cid in co_ids]
        vals=list(acc)
        for q,valid,safe in taps:
            p=k.sel(valid,k.read(inp,k.op('add',ii,safe)),f(0))
            for m in range(M):
                v=weight(k.op('add',wis[m],q))
                vals[m]=k.v(f'call float @llvm.amdgcn.fmad.ftz.f32(float {p},float {v},float {vals[m]})')
        return vals
    accs=k.accumulate('channels',ci,[f(0)]*M,body)
    for m in range(M):
        co_id=co_ids[m]
        out=k.fa(accs[m],weight(k.op('add',co_id,s['bias'])))
        pos=k.op('add',k.op('mul',co_id,oh*ow),id)
        if s['skip']:
            out=k.fa(k.fm(out,weight(k.op('add',co_id,s['beta']))),k.read(s['skip'],pos))
        if s['relu']:
            out=k.sel(k.compare('olt',out,f(0),'float'),k.fm(out,f(.2)),out)
        for name in s['outputs']:k.store(name,pos,out)

def box(k,s):
    k.gx,k.gy=60,135
    pool,lum,static,changed,a4,b4=s['outputs']
    blk=k.op('lshr','%tid',4)
    q=k.op('and',k.op('lshr','%tid',2),3)
    iy=k.op('and','%tid',3)
    bx=k.op('add',k.op('add',k.op('shl','%gx',5),k.op('shl',blk,3)),k.op('shl',k.op('and',q,1),2))
    by=k.op('add',k.op('add',k.op('shl','%gy',3),k.op('shl',k.op('lshr',q,1),2)),iy)
    row=[f(0)]*6
    any_diff='false'
    native_diff=f(0)
    for ix in range(4):
        xx=bx if ix==0 else k.op('add',bx,ix)
        va=k.tex('a',xx,by)
        vb=k.tex('b',xx,by)
        aa=[k.channel(va,j) for j in range(3)]
        bb=[k.channel(vb,j) for j in range(3)]
        diff=k.compare('une',aa[0],bb[0],'float')
        for j in [1,2]:diff=k.op('or',diff,k.compare('une',aa[j],bb[j],'float'),'i1')
        row=[v if ix==0 else k.fa(z,v) for z,v in zip(row,aa+bb)]
        any_diff=diff if ix==0 else k.op('or',any_diff,diff,'i1')
        if s['steady']:
            delta=[k.fn('fabs',k.fs(x,y)) for x,y in zip(aa,bb)]
            native_diff=k.fa(native_diff,k.fa(k.fa(delta[0],delta[1]),delta[2]))
    for c,v in enumerate(row+[k.sel(any_diff,f(1),f(0))]):
        k.lds_store(k.op('add','%tid',64*c),v)
    if s['steady']:
        # Separate row sums avoid colour cancellation when a moving texture is
        # averaged over the box. This LDS segment does not overlap quad sums.
        k.lds_store(k.op('add','%tid',560),native_diff)
    k.barrier()
    is_quad=k.compare('ult','%tid',16)
    k.e(f'  br i1 {is_quad},label %quad_work,label %quad_done')
    k.e('quad_work:')
    r0=k.op('shl','%tid',2)
    z=[f(0)]*7
    for r in range(4):
        rt=r0 if r==0 else k.op('add',r0,r)
        vals=[k.lds_load(k.op('add',rt,64*c)) for c in range(7)]
        z=[vals[c] if r==0 else k.fa(z[c],vals[c]) for c in range(7)]
    native_cost=f(0)
    if s['steady']:
        for r in range(4):
            native_cost=k.fa(native_cost,k.lds_load(k.op('add',r0,560+r)))
        native_cost=k.fm(native_cost,f(1/48))
    z6=k.sel(k.compare('ogt',z[6],f(0),'float'),f(1),f(0))
    qblk=k.op('lshr','%tid',2)
    qq=k.op('and','%tid',3)
    qx=k.op('add',k.op('add',k.op('shl','%gx',3),k.op('shl',qblk,1)),k.op('and',qq,1))
    qy=k.op('add',k.op('shl','%gy',1),k.op('lshr',qq,1))
    p4=k.index(0,qx,qy,480,270)
    av=[k.fm(a,f(1/16)) for a in z[:6]]
    k.store(lum,p4,k.gray(av[:3]))
    d=[k.fn('fabs',k.fs(av[j],av[j+3])) for j in range(3)]
    dd=k.fm(k.fa(k.fa(d[0],d[1]),d[2]),f(1/3))
    # Alpha was spare. Storing endpoint agreement here needs no new surface.
    k.store_vector(a4,p4,av[:3]+[native_cost])
    k.store_vector(b4,p4,av[3:]+[k.gray(av[3:]) if s['steady'] else f(0)])
    k.store(static,p4,k.sel(k.compare('olt',dd,f(.006),'float'),f(1),f(0)))
    for c,v in enumerate(z[:6]+[z6]):
        k.lds_store(k.op('add',448+16*c,'%tid'),v)
    k.e('  br label %quad_done')
    k.e('quad_done:')
    k.barrier()
    is_blk=k.compare('ult','%tid',4)
    k.e(f'  br i1 {is_blk},label %blk_work,label %exit')
    k.e('blk_work:')
    q0=k.op('shl','%tid',2)
    totals=[f(0)]*6
    same=f(0)
    for q in range(4):
        qt=q0 if q==0 else k.op('add',q0,q)
        vals=[k.lds_load(k.op('add',448+16*c,qt)) for c in range(7)]
        totals=[vals[c] if q==0 else k.fa(totals[c],vals[c]) for c in range(6)]
        same=vals[6] if q==0 else k.fa(same,vals[6])
    bx8=k.op('add',k.op('shl','%gx',2),'%tid')
    for c,v in enumerate(totals):k.store(pool,k.index(c,bx8,'%gy',240,135),k.fm(v,f(1/64)))
    k.store(changed,k.index(0,bx8,'%gy',240,135),same)

def tiles(k,s):
    _,x,y=k.init(60,33)
    pool,changed=s['inputs']
    out=s['outputs'][0]
    def body(i,a):
        xx=k.op('add',k.op('shl',x,2),k.op('and',i,3))
        yy=k.op('add',k.op('shl',y,2),k.op('lshr',i,2))
        return [k.fa(z,k.read(pool,k.index(c,xx,yy,240,135))) for c,z in enumerate(a[:6])]+[k.fa(a[6],k.read(changed,k.index(0,xx,yy,240,135)))]
    z=k.accumulate('tile',16,[f(0)]*7,body)
    def extra(i,a):
        xx=k.op('add',k.op('shl',x,2),k.op('and',i,3))
        yy=k.op('add',132,k.op('lshr',i,2))
        return [k.fa(a[0],k.read(changed,k.index(0,xx,yy,240,135)))]
    extra_change,=k.accumulate('bottom',12,[f(0)],extra)
    changes=k.fa(z[6],k.sel(k.compare('eq',y,32),extra_change,f(0)))
    av=[k.fm(a,f(1/16)) for a in z[:6]]
    da=[k.fn('fabs',k.fs(av[j],av[j+3])) for j in range(3)]
    for channel,v in enumerate([k.gray(av[:3]),k.gray(av[3:]),k.fm(k.fa(k.fa(*da[:2]),da[2]),f(1/3)),changes]):
        k.store(out,k.index(channel,x,y,60,33),v)

def hist(k,s):
    k.gx,k.gy=32,1
    src=s['inputs'][0]
    out=s['outputs'][0]
    b='%gx'
    def body(step,a):
        i=k.op('add',k.op('shl',step,6),'%tid')
        valid=k.compare('ult',i,1980)
        safe=k.sel(valid,i,0,'i32')
        values=[k.read(src,k.op('add',safe,j*1980)) for j in range(4)]
        counts=[]
        for j in range(2):
            bin=k.clip(k.cast('fptosi',k.fm(values[j],f(32)),'float','i32'),0,31)
            hit=k.op('and',valid,k.compare('eq',bin,b),'i1')
            counts.append(k.fa(a[j],k.sel(hit,f(1),f(0))))
        return counts+[k.fa(a[2],k.sel(valid,values[2],f(0))),k.fa(a[3],k.sel(valid,values[3],f(0)))]
    part=k.accumulate('histogram',31,[f(0)]*4,body)
    for j,v in enumerate(part):
        k.lds_store(k.op('add','%tid',64*j),v)
    k.barrier()
    for stride in (32,16,8,4,2,1):
        active=k.compare('ult','%tid',stride)
        k.e(f'  br i1 {active},label %red{stride},label %red{stride}_done')
        k.e(f'red{stride}:')
        for j in range(4):
            idx0=k.op('add','%tid',64*j)
            idx1=k.op('add',idx0,stride)
            k.lds_store(idx0,k.fa(k.lds_load(idx0),k.lds_load(idx1)))
        k.e(f'  br label %red{stride}_done')
        k.e(f'red{stride}_done:')
        if stride>1:k.barrier()
    first=k.compare('eq','%tid',0)
    k.e(f'  br i1 {first},label %write_out,label %exit')
    k.e('write_out:')
    for j in range(4):
        k.store(out,k.op('add',b,32*j),k.lds_load(64*j))

def control(k,s):
    k.init(1,1)
    src=s['inputs'][0]
    out=s['outputs'][0]
    def body(i,a):
        v=k.fn('fabs',k.fs(k.read(src,i),k.read(src,k.op('add',i,32))))
        return [k.fa(a[0],v)]
    hd,=k.accumulate('distance',32,[f(0)],body)
    d=k.fm(k.read(src,64),f(1/1980))
    changed=k.read(src,96)
    pause=k.compare('oeq',changed,f(0),'float')
    cut=k.op('or',k.compare('ogt',d,f(.23),'float'),k.op('and',k.compare('ogt',d,f(.12),'float'),k.compare('ogt',hd,f(1980*.65),'float'),'i1'),'i1')
    host=k.compare('ne',k.flag(0),0)
    flag=k.sel(host,f(3),k.sel(pause,f(1),k.sel(cut,f(2),f(0))))
    prev_flag=k.read(out,0)
    cold=k.compare('ne',k.flag(1),0)
    need_enc0=k.op('or',cold,k.compare('une',prev_flag,f(0),'float'),'i1')
    enc0_flag=k.sel(need_enc0,flag,f(1))
    k.store(out,0,flag)
    k.store(out,1,enc0_flag)
    if s['edge_history']:
        k.store(out,2,d)

def hud(k,s):
    id,x,y=k.init(480,270)
    lum,static,prev,reset=s['inputs'][:4]
    steady=s['steady']
    if steady:
        a4,b4=s['inputs'][4:6]
        def agreement(p):
            off=k.op('add',k.op('shl',p,2),3)
            delta=k.read(a4,off)
            return k.clampf(k.fm(k.fs(f(.028),delta),f(1/.018)),0,1)
    out=s['outputs'][0]
    def body(i,a):
        xx=k.op('add',x,k.op('sub',k.op('urem',i,3),1))
        yy=k.op('add',y,k.op('sub',k.op('udiv',i,3),1))
        valid=k.op('and',k.compare('ult',xx,480),k.compare('ult',yy,270),'i1')
        p=k.index(0,k.clip(xx,0,479),k.clip(yy,0,269),480,270)
        la=k.sel(valid,k.read(lum,p),f(0))
        values=[k.fa(a[0],la),k.fa(a[1],k.sel(valid,f(1),f(0)))]
        if steady:
            off=k.op('add',k.op('shl',p,2),3)
            lb=k.sel(valid,k.read(b4,off),f(0))
            terms=[k.sel(valid,agreement(p),f(0)),lb,k.fm(la,la),k.fm(lb,lb),k.fm(la,lb)]
            values.extend(k.fa(t,v) for t,v in zip(a[2:],terms))
        return values
    sums=k.accumulate('hud_window',9,[f(0)]*(7 if steady else 2),body)
    inv=k.fn('amdgcn.rcp',sums[1])
    mean_a=k.fm(sums[0],inv)
    edge=k.fn('fabs',k.fs(k.read(lum,id),mean_a))
    good=k.compare('ogt',edge,f(.02),'float')
    cold=k.compare('ne',k.flag(1),0)
    running=k.compare('oeq',k.read(reset,0),f(0),'float')
    current=k.sel(running,k.read(static,id),f(0))
    protect=k.sel(k.op('and',good,k.op('xor',cold,'true','i1'),'i1'),k.fm(current,k.read(prev,id)),f(0))
    pos=k.index(0,x,y,512,270)
    if steady:
        neighbourhood=k.clampf(k.fm(k.fs(k.fm(sums[2],inv),f(.28)),f(1/.42)),0,1)
        trust=k.sel(running,k.fm(agreement(id),neighbourhood),f(0))
        # Pearson agreement on 3x3 quarter cells tolerates unequal blur.
        mean_b,aa,bb,ab=[k.fm(x,inv) for x in sums[3:]]
        def maximum(a,b):
            return k.v(f'call float @llvm.maxnum.f32(float {a},float {b})')
        def minimum(a,b):
            return k.v(f'call float @llvm.minnum.f32(float {a},float {b})')
        va=maximum(k.fs(aa,k.fm(mean_a,mean_a)),f(0))
        vb=maximum(k.fs(bb,k.fm(mean_b,mean_b)),f(0))
        std_a=k.fn('sqrt',va)
        std_b=k.fn('sqrt',vb)
        inv_var=k.fn('amdgcn.rcp',k.fn('sqrt',maximum(k.fm(va,vb),f(1e-9))))
        corr=k.fm(k.fs(ab,k.fm(mean_a,mean_b)),inv_var)
        match=k.clampf(k.fm(k.fs(corr,f(.70)),f(1/.30)),0,1)
        contrast=k.clampf(k.fm(k.fs(minimum(std_a,std_b),f(.012)),f(1/.026)),0,1)
        colour=k.clampf(k.fm(k.fs(f(.090),k.fn('fabs',k.fs(mean_a,mean_b))),f(1/.065)),0,1)
        confidence=k.sel(running,k.fm(k.fm(match,contrast),colour),f(0))
        if s['edge_history']:
            history=s['inputs'][-1]
            continuous=k.op('and',running,k.op('xor',cold,'true','i1'),'i1')
            old=k.sel(continuous,k.read(history,id),f(0))
            evidence=maximum(trust,k.fm(confidence,f(.95)))
            accumulated=k.clampf(k.fa(old,k.fs(k.fm(evidence,f(.85)),f(.35))),0,1)
            still=k.compare('oge',evidence,f(.15),'float')
            credit=k.sel(k.op('and',continuous,still,'i1'),accumulated,f(0))
            k.store(history,id,credit)
            prior=k.clampf(k.fm(k.fs(credit,f(.55)),f(1/.40)),0,1)
            agree=k.clampf(k.fm(k.fs(evidence,f(.14)),f(1/.45)),0,1)
            scene=k.clampf(k.fm(k.fs(k.read(reset,2),f(.008)),f(1/.018)),0,1)
            boost=k.fm(k.fm(prior,agree),scene)
            trust=maximum(trust,k.fm(boost,f(.75)))
            confidence=maximum(confidence,k.fm(boost,f(.92)))
        sharp_d=k.fm(k.fs(std_a,std_b),k.fn('amdgcn.rcp',k.fa(f(.035),k.fa(std_a,std_b))))
        sharper=k.clampf(k.fa(f(.5),k.fm(f(1.1),sharp_d)),.15,.85)
        k.store_vector(out,pos,[protect,trust,confidence,sharper])
    else:
        k.store(out,pos,protect)
    k.store(prev,id,current)

def resize(k,s):
    id,x,y=k.init(W,H,6,'reset_flag')
    sx=k.fs(k.fm(k.fa(k.cf(x),f(.5)),f(240/W)),f(.5))
    sy=k.fs(k.fm(k.fa(k.cf(y),f(.5)),f(135/H)),f(.5))
    value=k.bilinear(s['inputs'][0],'%gy',sx,sy,240,135)
    i=k.op('add',k.op('mul','%gy',H*W),id)
    for out in s['outputs']:k.store(out,i,value)

def lowwarp(k,s):
    scale=s['scale']
    w,h=W//scale,H//scale
    id,x,y=k.init(w,h,14,'reset_flag')
    rgb,ea,eb,flow,_=s['inputs']
    c='%gy'
    # Each workgroup processes one channel. Both values are in bounds.
    b=k.op('or',k.op('and',k.compare('uge',c,3),k.compare('ult',c,6),'i1'),k.compare('uge',c,10),'i1')
    j=k.sel(b,2,0,'i32')
    rgb_channel=k.compare('ult',c,6)
    channel=k.sel(rgb_channel,k.clip(c,0,5),k.op('and',k.op('sub',c,6),3),'i32')
    desc=k.sel(rgb_channel,k.vd(rgb),k.sel(b,k.vd(eb),k.vd(ea),'<4 x i32>'),'<4 x i32>')
    def tap(px,py):
        ii=k.index(channel,px,py,W,H)
        off=k.op('shl',ii,2)
        return k.v(f'call float @llvm.amdgcn.raw.buffer.load.f32(<4 x i32> {desc},i32 {off},i32 0,i32 0)')
    def warped(px,py):
        pos=k.index(j,px,py,W,H)
        xx=k.fa(k.cf(px),k.read(flow,pos))
        yy=k.fa(k.cf(py),k.read(flow,k.op('add',pos,H*W)))
        return k.bilinear(None,None,xx,yy,W,H,tap)
    # Downsampling by these even integer factors always uses the four central
    # samples with identical weights, matching bilinear align_corners=False.
    if scale==1:
        value=warped(x,y)
    else:
        xx=k.op('add',k.op('mul',x,scale),scale//2-1)
        yy=k.op('add',k.op('mul',y,scale),scale//2-1)
        xr=k.op('add',xx,1)
        yb=k.op('add',yy,1)
        v0=k.lerp(warped(xx,yy),warped(xr,yy),f(.5))
        v1=k.lerp(warped(xx,yb),warped(xr,yb),f(.5))
        value=k.lerp(v0,v1,f(.5))
    k.store(s['outputs'][0],k.op('add',k.op('mul',c,h*w),id),value)

def prepare(k,s):
    out=s['outputs'][0]
    c,h,w=k.buffers[out].shape
    id,x,y=k.init(w,h,c if s['first'] else c-14,'reset_flag')
    c='%gy' if s['first'] else k.op('add','%gy',14)
    scale=s['scale']
    xx=k.fa(k.fm(k.cf(x),f(scale)),f((scale-1)/2))
    yy=k.fa(k.fm(k.cf(y),f(scale)),f((scale-1)/2))
    if s['first']:
        rgb,ea,eb,_=s['inputs']
        def tap(px,py):
            value=k.read(rgb,k.index(k.clip(c,0,5),px,py,W,H))
            a=k.read(ea,k.index(k.op('and',k.op('sub',c,6),3),px,py,W,H))
            b=k.read(eb,k.index(k.op('and',k.op('sub',c,10),3),px,py,W,H))
            return k.sel(k.compare('ult',c,6),value,k.sel(k.compare('ult',c,10),a,b))
    else:
        old,_=s['inputs']
        def tap(px,py):
            c2=k.sel(k.compare('ult',c,24),k.clip(k.op('sub',c,11),0,12),k.op('sub',c,24),'i32')
            q=k.read(old,k.index(c2,px,py,W,H))
            return k.sel(k.compare('uge',c,24),k.fm(q,f(1/scale)),q)
    value=tap(x,y) if scale==1 else k.bilinear(None,None,xx,yy,W,H,tap)
    value=k.sel(k.compare('eq',c,14),f(.5),value)
    k.store(out,k.op('add',k.op('mul',c,h*w),id),value)

def field(k,s):
    id,x,y=k.init(W,H,s['channels'],'reset_flag')
    c='%gy'
    inp=s['inputs'][0]
    _,ph,pw=k.buffers[inp].shape
    scale=s['scale']
    xx=k.fs(k.fm(k.fa(k.cf(x),f(.5)),f(1/scale)),f(.5))
    yy=k.fs(k.fm(k.fa(k.cf(y),f(.5)),f(1/scale)),f(.5))
    def shuffled(px,py):
        q=k.op('add',k.op('mul',c,4),k.op('add',k.op('mul',k.op('and',py,1),2),k.op('and',px,1)))
        return k.read(inp,k.index(q,k.op('lshr',px,1),k.op('lshr',py,1),pw,ph))
    new=shuffled(x,y) if scale==1 else k.bilinear(None,None,xx,yy,pw*2,ph*2,shuffled)
    off=k.op('add',k.op('mul',c,H*W),id)
    flow=k.fm(new,f(scale))
    if not s['first']:flow=k.fa(flow,k.read(s['inputs'][1],off))
    k.store(s['outputs'][0],off,k.sel(k.compare('ult',c,4),flow,new))

def texture(k,s):
    i,_,_=k.init(W,H,1,'reset_flag')
    src,eb,_=s['inputs']
    flow,mask,ea=s['outputs']
    values=[k.read(src,k.op('add',i,c*H*W)) for c in range(5)]
    d=k.vd(flow)
    p=k.op('shl',i,4)
    fv=k.vec(values[:4])
    k.e(f'  call void @llvm.amdgcn.raw.buffer.store.v4f32(<4 x float> {fv},<4 x i32> {d},i32 {p},i32 0,i32 0)')
    # Computing sigmoid before the full-resolution sample is intentional.
    q=k.fn('exp2',k.fm(values[4],f(-1.4426950408889634)))
    k.store(mask,i,k.fn('amdgcn.rcp',k.fa(f(1),q)))
    for c in range(4):
        off=k.op('add',i,c*H*W)
        k.store(ea,off,k.read(eb,off))

QW,QH=480,270
QN=QW*QH

def q_sample(k,name,x,y,dx=f(0),dy=f(0),mask=15):
    u=k.fm(k.fa(k.fa(k.cf(x),f(.5)),dx),f(1/QW))
    v=k.fm(k.fa(k.fa(k.cf(y),f(.5)),dy),f(1/QH))
    return k.tex(name,u,v,True,mask)

def lk_features(k,s):
    i,x,y=k.init(QW,QH,1,'reset_flag')
    for name,out in zip(('a4','b4'),s['outputs']):
        def value(xx,yy):
            color=k.tex(name,k.clip(xx,0,QW-1),k.clip(yy,0,QH-1),mask=7)
            return k.gray([k.channel(color,c) for c in range(3)])
        y0=value(x,y)
        dx=k.fm(k.fs(value(k.op('add',x,1),y),value(k.op('sub',x,1),y)),f(.5))
        dy=k.fm(k.fs(value(x,k.op('add',y,1)),value(x,k.op('sub',y,1))),f(.5))
        k.store_vector(out,i,[y0,dx,dy,f(0)])

def q_flow(k,x,y):
    sample=q_sample(k,'flow',x,y)
    return [k.fm(k.channel(sample,c),f(QW/W if c%2==0 else QH/H)) for c in range(4)]

def lk_seed(k,s):
    i,x,y=k.init(QW,QH,1,'reset_flag')
    d=q_flow(k,x,y)
    for c in range(2):
        k.store(s['outputs'][0],k.op('add',i,c*QN),k.fm(k.fs(d[c+2],d[c]),f(.5)))

def lk_step(k,s):
    k.lds=True
    robust=s.get('robust',False)
    if robust:
        k.lds_floats=6*144
    k.gx,k.gy=60,34
    reset=k.read('reset_flag',0)
    good=k.compare('oeq',reset,f(0),'float')
    k.e(f'  br i1 {good},label %work,label %exit')
    k.e('work:')
    bx=k.op('shl','%gx',3)
    by=k.op('shl','%gy',3)
    half=s['inputs'][2]
    # Each group owns an 8x8 output tile and a radius-two halo in LDS.
    # All lanes reach the barrier even when the bottom of the tile is outside.
    for chunk in range(3):
        i=k.op('add','%tid',64*chunk)
        if chunk==2:
            valid=k.compare('ult',i,144)
            k.e(f'  br i1 {valid},label %halo,label %after_halo')
            k.e('halo:')
        rx=k.op('add',bx,k.op('sub',k.op('urem',i,12),2))
        ry=k.op('add',by,k.op('sub',k.op('udiv',i,12),2))
        x=k.clip(rx,0,QW-1)
        y=k.clip(ry,0,QH-1)
        pos=k.index(0,x,y,QW,QH)
        fx=k.read(half,pos)
        fy=k.read(half,k.op('add',pos,QN))
        a=q_sample(k,'ga4',x,y,k.fs(f(0),fx),k.fs(f(0),fy),7)
        b=q_sample(k,'gb4',x,y,fx,fy,7)
        ix=k.fa(k.channel(a,1),k.channel(b,1))
        iy=k.fa(k.channel(a,2),k.channel(b,2))
        e=k.fs(k.channel(b,0),k.channel(a,0))
        valid=k.op('and',k.compare('ult',rx,QW),k.compare('ult',ry,QH),'i1')
        terms=[k.fm(ix,ix),k.fm(ix,iy),k.fm(iy,iy),k.fm(ix,e),k.fm(iy,e)]
        if robust:
            # Cauchy weight of the brightness residual, floored so textured foliage keeps its window.
            q=k.fm(e,f(1/.03))
            w=k.fn('amdgcn.rcp',k.fa(f(1),k.fm(q,q)))
            w=k.v(f'call float @llvm.maxnum.f32(float {w},float {f(.2)})')
            terms=[k.fm(w,t) for t in terms]+[w]
        for c,term in enumerate(terms):
            off=k.op('add',i,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            value=k.sel(valid,term,f(0))
            k.e(f'  store float {value},ptr addrspace(3) {p},align 4')
        if chunk==2:
            k.e('  br label %after_halo')
            k.e('after_halo:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    lx=k.op('and','%tid',7)
    ly=k.op('lshr','%tid',3)
    x=k.op('add',bx,lx)
    y=k.op('add',by,ly)
    bound=k.compare('ult',y,QH)
    k.e(f'  br i1 {bound},label %solve,label %exit')
    k.e('solve:')
    def sums(i,a):
        loc=k.op('add',k.op('add',lx,k.op('urem',i,5)),k.op('mul',k.op('add',ly,k.op('udiv',i,5)),12))
        out=[]
        for c in range(len(a)):
            off=k.op('add',loc,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            value=k.v(f'load float,ptr addrspace(3) {p},align 4')
            out.append(k.fa(a[c],value))
        return out
    sums=k.accumulate('normal',25,[f(0)]*(6 if robust else 5),sums)
    xxs,xy,yys,ex,ey=sums[:5]
    if robust:
        norm=k.v(f'call float @llvm.maxnum.f32(float {sums[5]},float {f(1e-6)})')
        inv=k.fn('amdgcn.rcp',norm)
    else:
        n_x=k.op('add',1,k.op('add',k.clip(x,0,2),k.clip(k.op('sub',QW-1,x),0,2)))
        n_y=k.op('add',1,k.op('add',k.clip(y,0,2),k.clip(k.op('sub',QH-1,y),0,2)))
        inv=k.fn('amdgcn.rcp',k.cf(k.op('mul',n_x,n_y)))
    xx,xy,yy,ex,ey=[k.fm(v,inv) for v in (xxs,xy,yys,ex,ey)]
    xx=k.fa(xx,f(.00008))
    yy=k.fa(yy,f(.00008))
    det=k.v(f'call float @llvm.maxnum.f32(float {k.fs(k.fm(xx,yy),k.fm(xy,xy))},float {f(1e-8)})')
    r=k.fn('amdgcn.rcp',det)
    dx=k.clampf(k.fm(k.fs(k.fm(yy,ex),k.fm(xy,ey)),r),-.65,.65)
    dy=k.clampf(k.fm(k.fs(k.fm(xx,ey),k.fm(xy,ex)),r),-.65,.65)
    pos=k.index(0,x,y,QW,QH)
    for c,d in enumerate([dx,dy]):
        i=k.op('add',pos,c*QN)
        k.store(s['outputs'][0],i,k.fs(k.read(half,i),d))

def lk_cost(k,s):
    i,x,y=k.init(QW,QH,1,'reset_flag')
    half=s['inputs'][2]
    dx=k.read(half,i)
    dy=k.read(half,k.op('add',i,QN))
    old=q_flow(k,x,y)
    pairs=[[k.fs(f(0),dx),k.fs(f(0),dy),dx,dy],old]
    for c,(ax,ay,bx,by) in enumerate(pairs):
        a=q_sample(k,'a4',x,y,ax,ay,7)
        b=q_sample(k,'b4',x,y,bx,by,7)
        diff=[k.fn('fabs',k.fs(k.channel(a,j),k.channel(b,j))) for j in range(3)]
        cost=k.fm(k.fa(k.fa(diff[0],diff[1]),diff[2]),f(1/3))
        k.store(s['outputs'][0],k.op('add',i,c*QN),cost)

def lk_cost_h(k,s):
    i,x,y=k.init(QW,QH,2,'reset_flag')
    c='%gy'
    def body(j,a):
        p=k.op('add',x,k.op('sub',j,2))
        v=k.read(s['inputs'][0],k.index(c,k.clip(p,0,QW-1),y,QW,QH))
        return [k.fa(a[0],k.sel(k.compare('ult',p,QW),v,f(0)))]
    v,=k.accumulate('cost_row',5,[f(0)],body)
    k.store(s['outputs'][0],k.op('add',i,k.op('mul',c,QN)),v)

def lk_confidence(k,s):
    i,x,y=k.init(QW,QH,1,'reset_flag')
    def body(j,a):
        p=k.op('add',y,k.op('sub',j,2))
        q=k.index(0,x,k.clip(p,0,QH-1),QW,QH)
        valid=k.compare('ult',p,QH)
        return [k.fa(a[c],k.sel(valid,k.read(s['inputs'][0],k.op('add',q,c*QN)),f(0))) for c in range(2)]
    av,bv=k.accumulate('cost_col',5,[f(0),f(0)],body)
    nx=k.op('add',1,k.op('add',k.clip(x,0,2),k.clip(k.op('sub',QW-1,x),0,2)))
    ny=k.op('add',1,k.op('add',k.clip(y,0,2),k.clip(k.op('sub',QH-1,y),0,2)))
    norm=k.fn('amdgcn.rcp',k.cf(k.op('mul',nx,ny)))
    den=k.fa(f(.012),k.fm(k.fm(bv,norm),f(1.2)))
    t=k.clampf(k.fs(f(1),k.fm(k.fm(av,norm),k.fn('amdgcn.rcp',den))),0,1)
    k.store(s['outputs'][0],i,k.fn('sqrt',t))

def lk_mix(k,s):
    i,x,y=k.init(QW,QH,1,'reset_flag')
    def body(j,a):
        xx=k.op('add',x,k.op('sub',k.op('urem',j,3),1))
        yy=k.op('add',y,k.op('sub',k.op('udiv',j,3),1))
        good=k.op('and',k.compare('ult',xx,QW),k.compare('ult',yy,QH),'i1')
        p=k.index(0,k.clip(xx,0,QW-1),k.clip(yy,0,QH-1),QW,QH)
        return [k.fa(a[0],k.sel(good,k.read(s['inputs'][0],p),f(0))),k.fa(a[1],k.sel(good,f(1),f(0)))]
    sum,n=k.accumulate('trust',9,[f(0)]*2,body)
    t=k.fm(sum,k.fn('amdgcn.rcp',n))
    half=s['inputs'][1]
    dx=k.read(half,i)
    dy=k.read(half,k.op('add',i,QN))
    sym=[k.fs(f(0),dx),k.fs(f(0),dy),dx,dy]
    k.store_vector(s['outputs'][0],i,[k.lerp(a,b,t) for a,b in zip(q_flow(k,x,y),sym)])
    if s['edge_history']:
        aa=k.tex('a4',x,y,mask=7)
        bb=k.tex('b4',x,y)
        la=k.gray([k.channel(aa,c) for c in range(3)])
        mask=k.channel(q_sample(k,'mask',x,y,mask=1),0)
        k.store_vector(s['outputs'][1],i,[la,k.channel(bb,3),mask,f(0)])

def guided(k,x,y):
    # Quarter-grid centres share the same origin as the bilinear sampler.
    qx=k.fs(k.fm(k.cf(x),f(.25)),f(.375))
    qy=k.fs(k.fm(k.cf(y),f(.25)),f(.375))
    ox,oy=k.fn('floor',qx),k.fn('floor',qy)
    fx,fy=k.fs(qx,ox),k.fs(qy,oy)
    ix=k.cast('fptosi',ox,'float','i32')
    iy=k.cast('fptosi',oy,'float','i32')
    def native(name):
        rgb=k.tex(name,x,y,mask=7)
        return k.gray([k.channel(rgb,c) for c in range(3)])
    la,lb=native('a'),native('b')
    def tap(i,a):
        sx,sy=k.op('and',i,1),k.op('lshr',i,1)
        px=k.clip(k.op('add',ix,sx),0,QW-1)
        py=k.clip(k.op('add',iy,sy),0,QH-1)
        guide=k.tex('edge_guide',px,py,mask=7)
        d_a=k.fn('fabs',k.fs(la,k.channel(guide,0)))
        d_b=k.fn('fabs',k.fs(lb,k.channel(guide,1)))
        radial=k.fn('exp2',k.fm(k.fa(d_a,d_b),f(-13)))
        wx=k.sel(k.compare('eq',sx,0),k.fs(f(1),fx),fx)
        wy=k.sel(k.compare('eq',sy,0),k.fs(f(1),fy),fy)
        w=k.fm(k.fm(wx,wy),radial)
        field=k.tex('corrected',px,py)
        values=[k.channel(field,c) for c in range(4)]+[k.channel(guide,2)]
        return [k.fa(v,k.fm(w,t)) for v,t in zip(a,values)]+[k.fa(a[-1],w)]
    weights=k.accumulate('guided_mix',4,[f(0)]*6,tap)
    norm=k.v(f'call float @llvm.maxnum.f32(float {weights[-1]},float {f(1e-8)})')
    inv=k.fn('amdgcn.rcp',norm)
    return [k.fm(a,inv) for a in weights[:5]]

HW,HH=HALF_W,HALF_H
HN=HW*HH

def h_sample(k,name,x,y,dx=f(0),dy=f(0),mask=15):
    u=k.fm(k.fa(k.fa(k.cf(x),f(.5)),dx),f(1/HW))
    v=k.fm(k.fa(k.fa(k.cf(y),f(.5)),dy),f(1/HH))
    return k.tex(name,u,v,True,mask)

def zero_diff(k,s):
    k.lds=True
    k.gx,k.gy=120,68
    reset=k.read('reset_flag',0)
    good=k.compare('oeq',reset,f(0),'float')
    k.e(f'  br i1 {good},label %work,label %exit')
    k.e('work:')
    bx=k.op('shl','%gx',3)
    by=k.op('shl','%gy',3)
    for chunk in range(3):
        i=k.op('add','%tid',64*chunk)
        if chunk==2:
            valid=k.compare('ult',i,144)
            k.e(f'  br i1 {valid},label %halo,label %after_halo')
            k.e('halo:')
        rx=k.op('add',bx,k.op('sub',k.op('urem',i,12),2))
        ry=k.op('add',by,k.op('sub',k.op('udiv',i,12),2))
        x=k.clip(rx,0,HW-1)
        y=k.clip(ry,0,HH-1)
        a=h_sample(k,'a',x,y,mask=7)
        b=h_sample(k,'b',x,y,mask=7)
        ac=[k.channel(a,c) for c in range(3)]
        bc=[k.channel(b,c) for c in range(3)]
        g=[k.fm(k.fa(ac[c],bc[c]),f(.5)) for c in range(3)]
        d0=k.fm(k.fa(k.fa(k.fn('fabs',k.fs(ac[0],bc[0])),k.fn('fabs',k.fs(ac[1],bc[1]))),k.fn('fabs',k.fs(ac[2],bc[2]))),f(1/3))
        valid=k.op('and',k.compare('ult',rx,HW),k.compare('ult',ry,HH),'i1')
        for c,term in enumerate([*g,d0]):
            off=k.op('add',i,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            value=k.sel(valid,term,f(0))
            k.e(f'  store float {value},ptr addrspace(3) {p},align 4')
        if chunk==2:
            k.e('  br label %after_halo')
            k.e('after_halo:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    lx=k.op('and','%tid',7)
    ly=k.op('lshr','%tid',3)
    x=k.op('add',bx,lx)
    y=k.op('add',by,ly)
    bound=k.compare('ult',y,HH)
    k.e(f'  br i1 {bound},label %solve,label %exit')
    k.e('solve:')
    def sums(i,a):
        loc=k.op('add',k.op('add',lx,k.op('urem',i,5)),k.op('mul',k.op('add',ly,k.op('udiv',i,5)),12))
        out=[]
        for c in range(4):
            off=k.op('add',loc,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            value=k.v(f'load float,ptr addrspace(3) {p},align 4')
            out.append(k.fa(a[c],value))
        return out
    gr,gg,gb,s_e0=k.accumulate('box5',25,[f(0)]*4,sums)
    n_x=k.op('add',1,k.op('add',k.clip(x,0,2),k.clip(k.op('sub',HW-1,x),0,2)))
    n_y=k.op('add',1,k.op('add',k.clip(y,0,2),k.clip(k.op('sub',HH-1,y),0,2)))
    inv=k.fn('amdgcn.rcp',k.cf(k.op('mul',n_x,n_y)))
    blur=[k.fm(v,inv) for v in (gr,gg,gb)]
    e0=k.fm(s_e0,inv)
    center=k.op('add',k.op('add',lx,2),k.op('mul',k.op('add',ly,2),12))
    gc=[]
    for c in range(3):
        off=k.op('add',center,144*c)
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
        gc.append(k.v(f'load float,ptr addrspace(3) {p},align 4'))
    dg=k.fm(k.fa(k.fa(k.fn('fabs',k.fs(gc[0],blur[0])),k.fn('fabs',k.fs(gc[1],blur[1]))),k.fn('fabs',k.fs(gc[2],blur[2]))),f(1/3))
    u=k.fm(k.fa(k.cf(x),f(.5)),f(1/HW))
    v=k.fm(k.fa(k.cf(y),f(.5)),f(1/HH))
    field=k.tex('corrected',u,v,True)
    d=[k.channel(field,c) for c in range(4)]
    wa=k.tex('a',k.fa(u,k.fm(d[0],f(1/QW))),k.fa(v,k.fm(d[1],f(1/QH))),True,7)
    wb=k.tex('b',k.fa(u,k.fm(d[2],f(1/QW))),k.fa(v,k.fm(d[3],f(1/QH))),True,7)
    dn=k.fm(k.fa(k.fa(k.fn('fabs',k.fs(k.channel(wa,0),k.channel(wb,0))),k.fn('fabs',k.fs(k.channel(wa,1),k.channel(wb,1)))),k.fn('fabs',k.fs(k.channel(wa,2),k.channel(wb,2)))),f(1/3))
    pos=k.index(0,x,y,HW,HH)
    k.store(s['outputs'][0],pos,e0)
    costs=s['outputs'][1]
    k.store(costs,pos,dn)
    k.store(costs,k.op('add',pos,HN),dg)

def zero_raw(k,s):
    k.lds=True
    k.gx,k.gy=120,68
    reset=k.read('reset_flag',0)
    good=k.compare('oeq',reset,f(0),'float')
    k.e(f'  br i1 {good},label %work,label %exit')
    k.e('work:')
    bx=k.op('shl','%gx',3)
    by=k.op('shl','%gy',3)
    costs=s['inputs'][1]
    for chunk in range(3):
        i=k.op('add','%tid',64*chunk)
        if chunk==2:
            valid=k.compare('ult',i,144)
            k.e(f'  br i1 {valid},label %halo,label %after_halo')
            k.e('halo:')
        rx=k.op('add',bx,k.op('sub',k.op('urem',i,12),2))
        ry=k.op('add',by,k.op('sub',k.op('udiv',i,12),2))
        x=k.clip(rx,0,HW-1)
        y=k.clip(ry,0,HH-1)
        pos=k.index(0,x,y,HW,HH)
        valid=k.op('and',k.compare('ult',rx,HW),k.compare('ult',ry,HH),'i1')
        for c in range(2):
            val=k.read(costs,k.op('add',pos,c*HN))
            off=k.op('add',i,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            k.e(f'  store float {k.sel(valid,val,f(0))},ptr addrspace(3) {p},align 4')
        if chunk==2:
            k.e('  br label %after_halo')
            k.e('after_halo:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    lx=k.op('and','%tid',7)
    ly=k.op('lshr','%tid',3)
    x=k.op('add',bx,lx)
    y=k.op('add',by,ly)
    bound=k.compare('ult',y,HH)
    k.e(f'  br i1 {bound},label %solve,label %exit')
    k.e('solve:')
    def sums(i,a):
        loc=k.op('add',k.op('add',lx,k.op('urem',i,5)),k.op('mul',k.op('add',ly,k.op('udiv',i,5)),12))
        out=[]
        for c in range(2):
            off=k.op('add',loc,144*c)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {off}')
            value=k.v(f'load float,ptr addrspace(3) {p},align 4')
            out.append(k.fa(a[c],value))
        return out
    s_en,s_tex=k.accumulate('box5',25,[f(0)]*2,sums)
    n_x=k.op('add',1,k.op('add',k.clip(x,0,2),k.clip(k.op('sub',HW-1,x),0,2)))
    n_y=k.op('add',1,k.op('add',k.clip(y,0,2),k.clip(k.op('sub',HH-1,y),0,2)))
    inv=k.fn('amdgcn.rcp',k.cf(k.op('mul',n_x,n_y)))
    en=k.fm(s_en,inv)
    tex=k.fm(s_tex,inv)
    pos=k.index(0,x,y,HW,HH)
    e0=k.read(s['inputs'][0],pos)
    logit=k.fm(k.fs(k.fs(en,e0),f(.02)),f(100))
    q=k.fn('exp2',k.fm(logit,f(-1.4426950408889634)))
    sig=k.fn('amdgcn.rcp',k.fa(f(1),q))
    tgate=k.clampf(k.fm(k.fs(tex,f(.006)),f(1/.006)),0,1)
    k.store(s['outputs'][0],pos,k.fm(sig,tgate))

def zero_open(k,s):
    k.lds=True
    k.gx,k.gy=120,68
    bx=k.op('shl','%gx',3)
    by=k.op('shl','%gy',3)
    lx=k.op('and','%tid',7)
    ly=k.op('lshr','%tid',3)
    x=k.op('add',bx,lx)
    y=k.op('add',by,ly)
    pos=k.index(0,x,y,HW,HH)
    reset=k.read('reset_flag',0)
    good=k.compare('oeq',reset,f(0),'float')
    k.e(f'  br i1 {good},label %work,label %clear')
    k.e('clear:')
    cbound=k.compare('ult',y,HH)
    k.e(f'  br i1 {cbound},label %cstore,label %exit')
    k.e('cstore:')
    k.store(s['outputs'][0],pos,f(0))
    k.e('  br label %exit')
    k.e('work:')
    raw=s['inputs'][0]
    for chunk in range(7):
        i=k.op('add','%tid',64*chunk)
        if chunk==6:
            valid=k.compare('ult',i,400)
            k.e(f'  br i1 {valid},label %halo,label %after_halo')
            k.e('halo:')
        rx=k.op('add',bx,k.op('sub',k.op('urem',i,20),6))
        ry=k.op('add',by,k.op('sub',k.op('udiv',i,20),6))
        cx=k.clip(rx,0,HW-1)
        cy=k.clip(ry,0,HH-1)
        val=k.read(raw,k.index(0,cx,cy,HW,HH))
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {i}')
        k.e(f'  store float {val},ptr addrspace(3) {p},align 4')
        if chunk==6:
            k.e('  br label %after_halo')
            k.e('after_halo:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    for chunk in range(5):
        i=k.op('add','%tid',64*chunk)
        if chunk==4:
            valid=k.compare('ult',i,280)
            k.e(f'  br i1 {valid},label %erode_h,label %after_erode_h')
            k.e('erode_h:')
        ox=k.op('urem',i,14)
        hy=k.op('udiv',i,14)
        xc=k.op('add',k.op('sub',k.clip(k.op('add',bx,k.op('sub',ox,3)),0,HW-1),bx),3)
        base=k.op('add',k.op('mul',hy,20),xc)
        m=f(1)
        for dx in range(7):
            loc=k.op('add',base,dx)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {loc}')
            v=k.v(f'load float,ptr addrspace(3) {p},align 4')
            m=k.v(f'call float @llvm.minnum.f32(float {m},float {v})')
        dst=k.op('add',i,400)
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {dst}')
        k.e(f'  store float {m},ptr addrspace(3) {p},align 4')
        if chunk==4:
            k.e('  br label %after_erode_h')
            k.e('after_erode_h:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    for chunk in range(4):
        i=k.op('add','%tid',64*chunk)
        if chunk==3:
            valid=k.compare('ult',i,196)
            k.e(f'  br i1 {valid},label %erode_v,label %after_erode_v')
            k.e('erode_v:')
        ox=k.op('urem',i,14)
        oy=k.op('udiv',i,14)
        yc=k.op('add',k.op('sub',k.clip(k.op('add',by,k.op('sub',oy,3)),0,HH-1),by),3)
        m=f(1)
        for dy in range(7):
            loc=k.op('add',400,k.op('add',ox,k.op('mul',k.op('add',yc,dy),14)))
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {loc}')
            v=k.v(f'load float,ptr addrspace(3) {p},align 4')
            m=k.v(f'call float @llvm.minnum.f32(float {m},float {v})')
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {i}')
        k.e(f'  store float {m},ptr addrspace(3) {p},align 4')
        if chunk==3:
            k.e('  br label %after_erode_v')
            k.e('after_erode_v:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    for chunk in range(2):
        i=k.op('add','%tid',64*chunk)
        if chunk==1:
            valid=k.compare('ult',i,112)
            k.e(f'  br i1 {valid},label %dilate_h,label %after_dilate_h')
            k.e('dilate_h:')
        lx_d=k.op('and',i,7)
        oy=k.op('lshr',i,3)
        base=k.op('add',lx_d,k.op('mul',oy,14))
        m=f(0)
        for dx in range(7):
            loc=k.op('add',base,dx)
            p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {loc}')
            v=k.v(f'load float,ptr addrspace(3) {p},align 4')
            m=k.v(f'call float @llvm.maxnum.f32(float {m},float {v})')
        dst=k.op('add',i,400)
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {dst}')
        k.e(f'  store float {m},ptr addrspace(3) {p},align 4')
        if chunk==1:
            k.e('  br label %after_dilate_h')
            k.e('after_dilate_h:')
    k.e('  call void @llvm.amdgcn.s.barrier()')
    bound=k.compare('ult',y,HH)
    k.e(f'  br i1 {bound},label %dilate,label %exit')
    k.e('dilate:')
    m=f(0)
    for dy in range(7):
        loc=k.op('add',400,k.op('add',lx,k.op('mul',k.op('add',ly,dy),8)))
        p=k.v(f'getelementptr [720 x float],ptr addrspace(3) @norms,i32 0,i32 {loc}')
        v=k.v(f'load float,ptr addrspace(3) {p},align 4')
        m=k.v(f'call float @llvm.maxnum.f32(float {m},float {v})')
    k.store(s['outputs'][0],pos,m)

def gather(k,s):
    _,x,y=k.init(FULL_W,FULL_H)
    reset=k.read(s['inputs'][-1],0)
    paused=k.compare('une',reset,f(0),'float')
    k.e(f'  br i1 {paused},label %copy,label %infer')
    k.e('copy:')
    k.tstore('mid',x,y,k.tex('b',x,y))
    k.e('  br label %exit')
    k.e('infer:')
    u=k.fm(k.fa(k.cf(x),f(.5)),f(1/FULL_W))
    v=k.fm(k.fa(k.cf(y),f(.5)),f(1/FULL_H))
    field=k.tex('corrected',u,v,True)
    mask=k.channel(k.tex('mask',u,v,True,1),0)
    steady=s['steady']
    support=k.tex('hud',u,v,True,15 if steady else 1)
    protect=k.channel(support,0)
    zero=k.channel(k.tex('zero',u,v,True,1),0)
    d=[k.channel(field,c) for c in range(4)]
    infer_label='infer'
    if s['edge_history']:
        def maximum(a,b):
            return k.v(f'call float @llvm.maxnum.f32(float {a},float {b})')
        da,db,dc,dd=[k.fn('fabs',v) for v in d]
        extent=maximum(maximum(da,db),maximum(dc,dd))
        stationary=maximum(k.channel(support,1),k.channel(support,2))
        motion=k.clampf(k.fm(k.fs(extent,f(.80)),f(1/.65)),0,1)
        support_edge=k.clampf(k.fm(k.fs(stationary,f(.075)),f(1/.25)),0,1)
        strength=k.fm(motion,support_edge)
        active=k.compare('ogt',strength,f(0),'float')
        k.e(f'  br i1 {active},label %edge_guided,label %edge_done')
        k.e('edge_guided:')
        values=[k.lerp(a,b,strength) for a,b in zip([*d,mask],guided(k,x,y))]
        k.e('  br label %edge_done')
        k.e('edge_done:')
        res=[k.v(f'phi float [{a},%infer],[{b},%guided_mix_done]') for a,b in zip([*d,mask],values)]
        d,mask=res[:4],res[4]
        infer_label='edge_done'
    au=k.fa(u,k.fm(d[0],f(1/QW)))
    av=k.fa(v,k.fm(d[1],f(1/QH)))
    bu=k.fa(u,k.fm(d[2],f(1/QW)))
    bv=k.fa(v,k.fm(d[3],f(1/QH)))
    sample_label=infer_label
    if steady:
        def ramp(dx,dy):
            x=k.fn('fabs',dx)
            y=k.fn('fabs',dy)
            extent=k.v(f'call float @llvm.maxnum.f32(float {x},float {y})')
            return k.clampf(k.fm(k.fs(extent,f(.80)),f(1/.65)),0,1)
        sa=ramp(d[0],d[1])
        sb=ramp(d[2],d[3])
        motion=k.v(f'call float @llvm.maxnum.f32(float {sa},float {sb})')
        anchor=k.fm(k.channel(support,1),motion)
        structure=k.fm(k.channel(support,2),motion)
        inverse_mask=k.fs(f(1),mask)
        moving=k.compare('ogt',motion,f(0),'float')
        k.e(f'  br i1 {moving},label %owners,label %sample')
        k.e('owners:')
        def keep(su,sv,shift):
            src=k.channel(k.tex('hud',su,sv,True,3),1)
            trust=k.clampf(k.fm(k.fs(src,f(.60)),f(1/.40)),0,1)
            return k.fs(f(1),k.fm(trust,shift))
        wa=k.fm(mask,keep(au,av,sa))
        wb=k.fm(inverse_mask,keep(bu,bv,sb))
        total=k.fa(wa,wb)
        safe=k.v(f'call float @llvm.maxnum.f32(float {total},float {f(.0001)})')
        inv=k.fn('amdgcn.rcp',safe)
        na=k.fm(wa,inv)
        nb=k.fm(wb,inv)
        recheck=k.clampf(k.fm(k.fs(f(.18),total),f(1/.18)),0,1)
        k.e('  br label %sample')
        k.e('sample:')
        w_a=k.v(f'phi float [{mask},%{infer_label}],[{na},%owners]')
        w_b=k.v(f'phi float [{inverse_mask},%{infer_label}],[{nb},%owners]')
        fallback=k.v(f'phi float [{f(0)},%{infer_label}],[{recheck},%owners]')
        sample_label='sample'
    a=k.tex('a',au,av,True,7)
    b=k.tex('b',bu,bv,True,7)
    if steady:
        rgb=[k.fa(k.fm(k.channel(a,c),w_a),k.fm(k.channel(b,c),w_b)) for c in range(3)]
        protect=k.v(f'call float @llvm.maxnum.f32(float {protect},float {fallback})')
    else:
        rgb=[k.lerp(k.channel(b,c),k.channel(a,c),mask) for c in range(3)]
    ui=k.op('or',k.compare('ogt',protect,f(0),'float'),k.compare('ogt',zero,f(0),'float'),'i1')
    if steady:
        ui=k.op('or',ui,k.compare('ogt',k.fa(anchor,structure),f(0),'float'),'i1')
    k.e(f'  br i1 {ui},label %hud,label %render')
    k.e('hud:')
    a=k.tex('a',x,y)
    b=k.tex('b',x,y)
    still=[k.fm(k.fa(k.channel(a,c),k.channel(b,c)),f(.5)) for c in range(3)]
    if steady:
        delta=[k.fn('fabs',k.fs(k.channel(a,c),k.channel(b,c))) for c in range(3)]
        dd=k.fm(k.fa(k.fa(delta[0],delta[1]),delta[2]),f(1/3))
        local=k.clampf(k.fm(k.fs(f(.065),dd),f(1/.040)),0,1)
        weight=k.fm(anchor,local)
        protect=k.v(f'call float @llvm.maxnum.f32(float {protect},float {weight})')
    new=[k.lerp(rgb[c],still[c],protect) for c in range(3)]
    if steady:
        relaxed=k.clampf(k.fm(k.fs(f(.15),dd),f(1/.10)),0,1)
        blend=k.fm(structure,relaxed)
        sharper=k.channel(support,3)
        new=[k.lerp(new[c],k.lerp(k.channel(b,c),k.channel(a,c),sharper),blend) for c in range(3)]
    new=[k.lerp(new[c],still[c],zero) for c in range(3)]
    k.e('  br label %render')
    k.e('render:')
    o=[k.v(f'phi float [{a},%{sample_label}],[{b},%hud]') for a,b in zip(rgb,new)]
    k.tstore('mid',x,y,k.vec(o+[f(1)]))

def retain(k,s):
    _,x,y=k.init(FULL_W,FULL_H)
    k.tstore('history',x,y,k.tex('b',x,y))

EMITTERS={'conv':convolution,'box':box,'tiles':tiles,'hist':hist,'control':control,'hud':hud,
          'resize':resize,'lowwarp':lowwarp,'prepare':prepare,'field':field,'texture':texture,'gather':gather,'retain':retain,
          'lk_features':lk_features,'lk_seed':lk_seed,'lk_step':lk_step,'lk_cost':lk_cost,
          'lk_cost_h':lk_cost_h,'lk_confidence':lk_confidence,'lk_mix':lk_mix,
          'zero_diff':zero_diff,'zero_raw':zero_raw,'zero_open':zero_open}
