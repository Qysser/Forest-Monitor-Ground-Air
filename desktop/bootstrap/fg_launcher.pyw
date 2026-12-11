"""Forest Guard launcher: dependency consent, verified release updates, desktop start."""
import hashlib, io, json, os, re, shutil, subprocess, sys, time, urllib.request, zipfile
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
RAW='https://raw.githubusercontent.com/Qysser/Forest-Monitor-Ground-Air'
CHANNEL=RAW+'/integration/forest-guard-desktop/desktop/update-channel.json'
VERSION=ROOT/'desktop-version.json'
ALLOWED={'index.html','forestguard.py','smoke_app.py','weather_context.py','weather_collector.py','sensor_registry.py','camera_capture.py','requirements-desktop.txt','desktop-version.json','assets/forest_guard_color.svg','assets/forest_guard.ico'}
MAX_BYTES=25_000_000
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)
PYTHON=Path(sys.executable).with_name('python.exe') if os.name=='nt' else Path(sys.executable)

def version(s):
    if not re.fullmatch(r'\d+\.\d+\.\d+',s):raise ValueError('Invalid release version')
    return tuple(map(int,s.split('.')))

def local_version(root=ROOT):
    return json.loads((Path(root)/VERSION.name).read_text(encoding='utf-8'))['version']

def get_url(url,limit,timeout=8):
    req=urllib.request.Request(url,headers={'User-Agent':'ForestGuard-Desktop/1.0','Accept':'application/octet-stream'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        if not r.geturl().startswith('https://'):raise ValueError('Insecure download redirect')
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError('Response too large')
    return data

def apply_archive(root,blob,expected_hash,expected_version):
    root=Path(root)
    if hashlib.sha256(blob).hexdigest()!=expected_hash:raise ValueError('Update checksum mismatch')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries=z.infolist(); names=[e.filename for e in entries]
        if len(set(names))!=len(names) or not set(names)<=ALLOWED or VERSION.name not in names or sum(e.file_size for e in entries)>MAX_BYTES:
            raise ValueError('Unexpected update contents')
        files={e.filename:z.read(e) for e in entries}
    if json.loads(files[VERSION.name])['version']!=expected_version:raise ValueError('Wrong package version')
    for name,b in files.items():
        if name.endswith('.py'):compile(b,name,'exec')
    backup=root/'data'/'updates'/('backup-'+str(time.time_ns())); backup.mkdir(parents=True)
    written=[]
    try:
        for name,b in files.items():
            target=root/name
            if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():raise ValueError('Invalid destination')
            exists=target.exists()
            if exists:
                old=backup/name;old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old)
            target.parent.mkdir(parents=True,exist_ok=True)
            tmp=target.with_name(target.name+'.fg-update');tmp.write_bytes(b);os.replace(tmp,target);written.append((target,name,exists))
    except Exception:
        for target,name,exists in reversed(written):
            if exists:shutil.copy2(backup/name,target)
            else:target.unlink(missing_ok=True)
        raise
    return backup

def channel_update(manifest,current,download=get_url):
    v=manifest['version']
    if version(v)<=version(current):return None
    commit=manifest['commit']; entries=manifest['files']
    if not re.fullmatch(r'[0-9a-f]{40}',commit) or not isinstance(entries,dict) or not set(entries)<=ALLOWED or VERSION.name not in entries:
        raise ValueError('Invalid update manifest')
    total=0; package=io.BytesIO()
    with zipfile.ZipFile(package,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,meta in entries.items():
            size=meta['size'];digest=meta['sha256']
            if not isinstance(size,int) or not 0<size<=MAX_BYTES or not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('Invalid file metadata')
            total+=size
            if total>MAX_BYTES:raise ValueError('Update too large')
            blob=download(RAW+'/'+commit+'/desktop/distribution/'+name,size,15)
            if len(blob)!=size or hashlib.sha256(blob).hexdigest()!=digest:raise ValueError('Checksum mismatch: '+name)
            z.writestr(name,blob)
    return package.getvalue()

def check_update():
    try:
        manifest=json.loads(get_url(CHANNEL+'?check='+str(time.time_ns()),100_000,5))
        current=local_version();v=manifest['version']
        if version(v)<=version(current):return
    except Exception as e:
        log('Update check unavailable: '+str(e));return
    if not messagebox.askyesno('Forest Guard update',f'Version {v} is available on GitHub. Download and install now? Your model, settings and database are preserved.'):return
    try:
        blob=channel_update(manifest,current)
        apply_archive(ROOT,blob,hashlib.sha256(blob).hexdigest(),v)
        messagebox.showinfo('Forest Guard',f'Update {v} installed. Starting application.')
    except Exception as e:messagebox.showerror('Update failed',str(e));log(str(e))

def log(s):
    DATA.mkdir(exist_ok=True)
    with (DATA/'launcher.log').open('a',encoding='utf-8') as f:f.write(str(s)+'\n')

def run(cmd,**kwargs):
    return subprocess.run([str(PYTHON),*cmd],creationflags=FLAGS,**kwargs)

def usable(name):
    return run(['-c',f'import {name}'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0

def deps():
    required={'torch':'torch','torchvision':'torchvision','PIL':'Pillow','webview':'pywebview','serial':'pyserial','cv2':'opencv-python'}
    missing=[k for k in required if not usable(k)]
    if not missing:return True
    if not messagebox.askyesno('Forest Guard setup','Missing or non-working libraries:\n'+', '.join(missing)+'\n\nInstall the required libraries now?'):return False
    try:
        with (DATA/'dependency-install.log').open('a',encoding='utf-8') as f:
            if any(k in missing for k in ('torch','torchvision')):
                if sys.version_info[:2]!=(3,12):raise RuntimeError('For a new AI environment use Python 3.12. Existing working environments are supported.')
                run(['-m','pip','install','torch==2.15.0','torchvision==0.29.2','--index-url','https://download.pytorch.org/whl/cpu'],check=True,stdout=f,stderr=subprocess.STDOUT)
            others=[required[k] for k in missing if k not in ('torch','torchvision')]
            if others:run(['-m','pip','install',*others],check=True,stdout=f,stderr=subprocess.STDOUT)
        remaining=[k for k in required if not usable(k)]
        if remaining:raise RuntimeError('Imports still failing: '+', '.join(remaining))
        return True
    except Exception as e:messagebox.showerror('Dependency installation failed',str(e)+'\nSee data/dependency-install.log');return False

def main():
    root=tk.Tk();root.withdraw();DATA.mkdir(exist_ok=True)
    lock=(DATA/'desktop.lock').open('a+b');lock.seek(0,2)
    if lock.tell()==0:lock.write(b'0');lock.flush()
    lock.seek(0)
    if os.name=='nt':
        import msvcrt
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:messagebox.showinfo('Forest Guard','Application already running.');lock.close();return
    try:
        if not (ROOT/'forestguard_final.pt').is_file():messagebox.showerror('Forest Guard','Model checkpoint missing. Restore forestguard_final.pt.');return
        check_update()
        if not deps():return
        with (DATA/'runtime.log').open('a',encoding='utf-8') as out:
            p=subprocess.Popen([str(PYTHON),str(ROOT/'forestguard.py')],cwd=ROOT,creationflags=FLAGS,stdout=out,stderr=subprocess.STDOUT)
            time.sleep(3)
            if p.poll() is not None:messagebox.showerror('Forest Guard','Application closed during startup. See data/runtime.log.');return
            p.wait()
    except Exception as e:log(str(e));messagebox.showerror('Forest Guard',str(e))
    finally:lock.close();root.destroy()
if __name__=='__main__':main()
