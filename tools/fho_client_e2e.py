#!/usr/bin/env python3
# 末日大逃殺模擬 client e2e：依 2026-12-26 反組譯實測獨立加解密
# （../封包表.md；未執行原版 exe、真 client 未實測）。
# Login11041/key ISFHO/marker 0xff -> cmd5 magic -> cmd5 HELLO
# (payload31) -> cmd6 chao -> cmd7 -> cmd16 列表 新宿區 ->
# Game2010【弱推斷】/key ISFHOSYS/marker 0x00 -> 角色 2x36B ->
# 創角 cmd32(slot+36B)/刪角 cmd34 -> 選角 cmd31(slot) -> 210(888)
# -> 211(784) -> 分頁 -> cmd44 AOI（NPCx4/怪x2）
# -> 聊天100/移動101/攻擊102/商店/勢力。
import socket, struct, sys, random
LOGIN_PORT=int(sys.argv[1]) if len(sys.argv)>1 else 11041
GAME_PORT=int(sys.argv[2]) if len(sys.argv)>2 else 2010
def enc(key, plain, marker):
    r=random.randrange(256)
    body=bytes(((~b)+key[i%len(key)]+r)&0xff for i,b in enumerate(plain))
    return struct.pack('<HBB', (~len(plain))&0xffff, (~r)&0xff, marker)+body
class Conn:
    def __init__(self,port,key,marker):
        self.s=socket.create_connection(('127.0.0.1',port),timeout=5)
        self.key=key; self.marker=marker; self.buf=b''
    def send(self,cmd,payload=b''):
        self.s.sendall(enc(self.key,struct.pack('<I',cmd)+payload,self.marker))
    def recv(self):
        while len(self.buf)<4:
            d=self.s.recv(65536)
            if not d: raise EOFError('closed')
            self.buf+=d
        ln=(~struct.unpack('<H',self.buf[:2])[0])&0xffff
        while len(self.buf)<4+ln:
            d=self.s.recv(65536)
            if not d: raise EOFError('closed')
            self.buf+=d
        frame,self.buf=self.buf[:4+ln],self.buf[4+ln:]
        r=(~frame[2])&0xff
        plain=bytes((~((b-self.key[i%len(self.key)]-r)&0xff))&0xff
                    for i,b in enumerate(frame[4:]))
        return struct.unpack('<I',plain[:4])[0],plain[4:]
    def expect(self,cmd):
        c,p=self.recv(); assert c==cmd,(c,cmd,p); return p
def fixed(s,n): b=s.encode(); return b[:n].ljust(n,b'\0')
# Login
c=Conn(LOGIN_PORT,b'ISFHO',0xff)
p=c.expect(5); assert p==b'Is Server For FHO Login',p  # payload 27
c.send(5,b'Is Player For FHO Online'+bytes([1,7,1]))  # payload 31
assert c.expect(6)==b'chao'  # payload 8
c.send(7,fixed('hero',20)+fixed('secret',20))
p=c.expect(16); assert p[0]==1 and len(p)==73,len(p)  # 1+72B/台
name=p[1:33].split(b'\0')[0]; ip=p[33:65].split(b'\0')[0]  # IP@筆+32
port=struct.unpack('<H',p[65:67])[0]  # port u16@筆+64
print('server list',name,ip,port); assert port==GAME_PORT
c.s.close()
# Game
g=Conn(GAME_PORT,b'ISFHOSYS',0x00)
assert g.expect(5)==b'Is Server For FHO Game'  # payload 26
g.send(5,b'Is Player For FHO Online'+bytes([1,7,1]))
assert g.expect(6)==b'chao'
g.send(7,fixed('hero',20)+fixed('secret',20))
g.send(33); p=g.expect(30); assert len(p)==72,len(p)  # payload 76=2x36B
slot0,slot1=p[:36],p[36:72]; print('char slot0',slot0[:12])
assert slot0[:4]==b'Hero' and slot0[16]!=0  # byte@16=0 為空槽判準
if slot1[0]==0 and slot1[16]==0:  # 空槽才測創角/刪角，測完刪掉
    entry=bytearray(36); entry[:7]=b'TcpTest'; entry[16]=1
    g.send(32,bytes([1])+bytes(entry))  # 創角 cmd32 payload 41
    p=g.expect(30); assert len(p)==72 and p[36:43]==b'TcpTest',p[36:48]
    print('create cmd32 TcpTest @slot1 ok')
    g.send(34,bytes([1]))  # 刪角 cmd34 payload 5
    assert g.expect(39)==b''  # 結果訊息 payload 4
    p=g.expect(30); assert p[36]==0 and p[36+16]==0,p[36:48]
    print('delete cmd34 slot1 ok')
else:
    print('skip create/delete: slot1 occupied')
# 選角 cmd31 payload 5: slot byte（AO 編號，與神劍相反）
g.send(31,bytes([0]))
p=g.expect(51); op=struct.unpack('<I',p[:4])[0]
assert op==210 and len(p)==4+888,(op,len(p))
char_num=struct.unpack('<H',p[4:6])[0]
assert p[12:16]==b'Hero',p[12:24]  # name12@payload+8
xy=struct.unpack('<HH',p[100:104])  # x/y u16@payload+96/+98
print('210 char_num',char_num,'pos',xy)
g.send(43); p=g.expect(51)
assert struct.unpack('<I',p[:4])[0]==211 and len(p)==4+784
for page,exp in [(2,246),(3,265),(4,266)]:
    g.send(42,bytes([page])); p=g.expect(51)
    assert struct.unpack('<I',p[:4])[0]==exp
g.send(44); p=g.expect(51)
ops=[]; off=0
sizes={212:84,213:24,214:52}
while off<len(p):
    op=struct.unpack('<I',p[off:off+4])[0]; ops.append(op)
    off+=4+sizes[op]
print('AOI ops',ops); assert ops.count(213)==4 and ops.count(214)==2
# 聊天 op100 / 移動101 / 攻擊102
text='hello'.encode()
inner=struct.pack('<IHH',100,char_num,len(text))+text
g.send(50,inner); p=g.expect(51)
assert struct.unpack('<I',p[:4])[0]==220 and text in p
g.send(50,struct.pack('<IHHHH',101,char_num,101,102,0))
p=g.expect(51); assert struct.unpack('<I',p[:4])[0]==221
# 內容骨架：技能導師->學技能裝格->打怪掉落拾取->販賣機商店買賣->勢力
import re
def chat_cmd(text):
    b=text.encode()
    g.send(50,struct.pack('<IHH',100,char_num,len(b))+b)
def expect_text(sub, tries=30):
    for _ in range(tries):
        c,p=g.recv()
        if sub.encode() in p: return p
    raise AssertionError('not found '+sub)
chat_cmd('/mentor'); expect_text('醫療販賣機'); print('mentor ok')
chat_cmd('/learn 1'); expect_text('劍道技巧')  # 首跑學會/重跑已學會皆含此名
chat_cmd('/equipskill 1'); expect_text('技能格 5/25'); print('skill slots ok')
gid=None
for i in range(10):
    g.send(50,struct.pack('<IHH',102,char_num,3001))
    for _ in range(10):
        c,p=g.recv()
        m=re.search(rb'gid=(\d+)',p)
        if m: gid=int(m.group(1)); break
        if 'HP'.encode() in p: break
    if gid: break
assert gid, 'no drop'
print('drop gid',gid)
chat_cmd(f'/pickup {gid}'); expect_text('拾取')
chat_cmd('/shop'); expect_text('本機專門販賣可以回復體力的物品')
chat_cmd('/buy 0'); expect_text('買下沙士')
chat_cmd('/sell 1'); expect_text('賣出沙士')
chat_cmd('/faction citizen'); expect_text('已加入陣營：市民陣營')
chat_cmd('/status'); p=expect_text('市民階級'); print('status ok')
# 內容深化：對話事件鏈/全商店/公會/市政
chat_cmd('/dialogue 356'); expect_text('環保概念'); print('dialogue guild ok')
chat_cmd('/dialogue 541'); expect_text('祕書長'); print('dialogue city ok')
chat_cmd('/shops'); expect_text('全商店'); print('shops ok')
chat_cmd('/buyitem 351'); expect_text('買下環保概念'); print('buyitem ok')
chat_cmd('/guild deposit'); expect_text('/50'); print('guild deposit ok')
chat_cmd('/guild create TestGuild'); expect_text('尚未收集滿50本'); print('guild gate ok')
chat_cmd('/city'); expect_text('市政：階級'); print('city ok')
chat_cmd('/city apply'); expect_text('申請秘書長需'); print('city apply gate ok')
g.send(0)
for _ in range(20):
    c,p=g.recv()
    if c==1: break
print('FHO CLIENT E2E PASSED')
