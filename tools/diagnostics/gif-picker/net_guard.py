#!/usr/bin/env python3
"""Fail closed unless runtime namespace has loopback only; no network probes."""
import os,pathlib,sys
PREFIX=['unshare','--user','--map-root-user','--net','--']
def validate(interfaces,ipv4,ipv6):
    if set(interfaces)!={'lo'}: raise RuntimeError(f'NETWORK_BLOCKER non-loopback interfaces {interfaces}')
    v4=[line.split()[0] for line in ipv4.splitlines()[1:] if line.strip()]
    v6=[line.split()[-1] for line in ipv6.splitlines() if line.strip()]
    if any(dev!='lo' for dev in v4+v6): raise RuntimeError('NETWORK_BLOCKER non-loopback route')
def verify():
    # /proc/net/dev is namespace-local even when container/sandbox omits sysfs.
    dev=pathlib.Path('/proc/net/dev').read_text()
    interfaces=sorted(line.split(':',1)[0].strip() for line in dev.splitlines()[2:] if ':' in line)
    sysfs=pathlib.Path('/sys/class/net')
    if sysfs.is_dir() and sorted(p.name for p in sysfs.iterdir())!=interfaces: raise RuntimeError('NETWORK_BLOCKER interface listings disagree')
    ipv4=pathlib.Path('/proc/net/route').read_text()
    path=pathlib.Path('/proc/net/ipv6_route');ipv6=path.read_text() if path.exists() else ''
    validate(interfaces,ipv4,ipv6)
    print('NETWORK_ISOLATION_OK',os.readlink('/proc/self/ns/net'),'interfaces=lo',flush=True)
def command(prefix,runner,*args):
    if list(prefix) not in ([],PREFIX): raise ValueError('unexpected runtime isolation prefix')
    return [*prefix,sys.executable,str(pathlib.Path(__file__).resolve()),'--exec',str(runner),*map(str,args)]
if __name__=='__main__':
    try:verify()
    except Exception as e: print(str(e),file=sys.stderr);sys.exit(2)
    if len(sys.argv)>1:
        if len(sys.argv)<3 or sys.argv[1]!='--exec': raise SystemExit('usage: net_guard.py [--exec /absolute/program args...]')
        p=pathlib.Path(sys.argv[2])
        if not p.is_absolute() or not p.is_file(): raise SystemExit('absolute real runner required')
        os.execv(str(p),[str(p),*sys.argv[3:]])
