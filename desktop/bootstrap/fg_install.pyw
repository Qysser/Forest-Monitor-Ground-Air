"""One-time Windows shortcut and map installation. Run inside the V1 folder."""
import json, os, subprocess, sys, traceback
from pathlib import Path
import tkinter as tk
from tkinter import messagebox
from map_patch import patch
ROOT=Path(__file__).resolve().parent

def main():
    r=tk.Tk();r.withdraw()
    try:
        if os.name!='nt':raise RuntimeError('Windows only')
        if not all((ROOT/f).is_file() for f in ('forestguard.py','index.html','forestguard_final.pt','assets/forest_guard.ico','fg_launcher.pyw')):raise RuntimeError('Extract these files into the existing ForestGuard_Desktop folder, not a subfolder.')
        if not messagebox.askyesno('Forest Guard setup','Close any running Forest Guard window. Install geographic map and create the desktop shortcut?'):return
        env_dir=ROOT/'.venv'; pythonw=env_dir/'Scripts'/'pythonw.exe'
        if not pythonw.is_file():
            if sys.version_info[:2]!=(3,12):raise RuntimeError('Install Python 3.12 before creating a new environment.')
            if not messagebox.askyesno('Forest Guard setup','Create a local Python environment?'):return
            subprocess.run([str(Path(sys.executable).with_name('python.exe')),'-m','venv',str(env_dir)],check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if not pythonw.is_file():raise RuntimeError('Local environment could not be created')
        patch(ROOT)
        version=ROOT/'desktop-version.json'
        if not version.exists():version.write_text(json.dumps({'version':'1.0.1'},indent=2),encoding='utf-8')
        env=dict(os.environ,FG_ROOT=str(ROOT),FG_PYTHONW=str(pythonw))
        code="""$ws=New-Object -ComObject WScript.Shell; $p=Join-Path ([Environment]::GetFolderPath('Desktop')) 'FOREST GUARD.lnk'; $s=$ws.CreateShortcut($p); $s.TargetPath=$env:FG_PYTHONW; $s.Arguments='"'+(Join-Path $env:FG_ROOT 'fg_launcher.pyw')+'"'; $s.WorkingDirectory=$env:FG_ROOT; $s.IconLocation=(Join-Path $env:FG_ROOT 'assets\\forest_guard.ico')+',0'; $s.Description='Forest Guard Desktop'; $s.Save()"""
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],env=env,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        messagebox.showinfo('Forest Guard','Installed. Open FOREST GUARD from your desktop. Database and model were not replaced.')
    except Exception as e:
        (ROOT/'setup-error.log').write_text(traceback.format_exc(),encoding='utf-8');messagebox.showerror('Forest Guard setup',str(e))
    finally:r.destroy()
if __name__=='__main__':main()
